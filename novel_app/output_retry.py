"""Recover complete paid responses and retry generation at the same checkpoint."""
import copy
import json

from .logic import AppError, digest, dump, now, uid, require
from .quality import draft_signature
from .usage import aggregate_usage
from .model_connections import previous_task_routes


def legacy_writing_checkpoint(config, payload, error, phase):
    response = payload.get('failed_output')
    attempt = next(iter(reversed(payload.get('attempts', []))), {})
    usage = attempt.get('usage', {})
    if (config.get('operation', 'generate') != 'generate' or phase != 'writing'
            or payload.get('draft_id') or payload.get('output') or error.get('code') != 'INVALID_MODEL_OUTPUT'
            or not isinstance(response, dict) or not response.get('id')
            or response['id'] != (error.get('details') or {}).get('provider_response_id')
            or response['id'] != usage.get('provider_response_id')
            or attempt.get('status') != 'failed' or usage.get('task') != 'writing'
            or not payload.get('base_commit') or not payload.get('selected_plan_id')):
        return None
    route = (config.get('model_routes') or {}).get('writing') or {}
    if any(usage.get(k) != route[k] for k in ('profile_id', 'model', 'endpoint_hash') if k in route):
        return None
    return {'legacy': True, 'stage': 'writing', 'base_commit': payload['base_commit'],
            'plan_id': payload['selected_plan_id'], 'prompt_hash': payload.get('prompt_hash'),
            'manifest_hash': digest(payload.get('context_manifest')),
            'response_hash': digest(response), 'response_id': response['id'],
            'connection': {k:v for k,v in route.items() if k != 'profile_name'}}


class OutputRetryMixin:
    def output_request(self, job, run, config, stage, payload, call, retry_call=None, input_hash=None, previous_hashes=()):
        jid = job['id']
        draft = payload.get('draft')
        source = {'draft_id':draft['id'], 'signature':draft_signature(draft),
                  'base_commit':draft['base_commit']} if draft else None
        with self.provider.using_routes(config.get('model_routes'), config):
            cfg = self.provider.config(stage)
        identity = {k:v for k,v in self.provider.identity(cfg).items() if k != 'profile_name'}
        prompt_hash = digest(self.provider.system_prompt(payload['context'], stage))
        previous_routes = previous_task_routes(config, stage)
        if input_hash is None:
            hash_for = lambda route:digest({'stage':stage, 'payload':payload, 'prompt_hash':prompt_hash, 'connection':route})
            input_hash = hash_for(identity)
            previous_hashes = [hash_for(route) for route in previous_routes if route]
        limit = self.provider.valid_output_retry_limit(cfg.get('output_retry_limit', 3))
        with self.store.connect() as db:
            saved = json.loads(self.store.one(db, 'SELECT payload FROM jobs WHERE id=?', (jid,))['payload'])
        if self.stop.is_set() or not self.boundary(run['id'], jid):return None
        self.network_source_check(run, payload, source)
        history_key = 'output_history' if stage in ('planning','writing') else 'quality_history'
        match = next((h for h in reversed(saved.get(history_key, [])) if h.get('input_hash') == input_hash), None)
        if match:return match['output'], saved.get('usage', {})
        previous = saved.get('output_retry') or {}
        state = dict(previous) if previous.get('input_hash') == input_hash else {'input_hash':input_hash, 'count':0}
        state.update(stage=stage, limit=limit)
        checkpoint = saved.get('failed_generation')
        if checkpoint and checkpoint['stage'] == stage:
            require(checkpoint['base_commit'] == payload['context']['base_commit'],
                    'STALE_HEAD', '已返回结果对应的作品版本已变化，请基于最新资料重新发起。', 409)
            if checkpoint.get('legacy'):
                require(checkpoint['plan_id'] == payload['context']['plan']['id']
                        and checkpoint['prompt_hash'] == prompt_hash
                        and checkpoint['manifest_hash'] == digest(payload['context']['manifest'])
                        and (not checkpoint['connection'] or checkpoint['connection'] == identity or checkpoint['connection'] in previous_routes),
                        'OUTPUT_RESPONSE_MISMATCH', '已返回正文对应的规划、参考资料或模型已变化，原结果已保留。', 409)
            else:
                require(checkpoint['input_hash'] == input_hash or checkpoint['input_hash'] in previous_hashes, 'OUTPUT_RESPONSE_MISMATCH',
                        '生成依据已变化，旧结果已保留，请按当前资料重新发起。', 409)
            require(digest(saved.get('failed_output')) == checkpoint['response_hash'],
                    'OUTPUT_RESPONSE_MISMATCH', '保存的响应与本次生成记录不一致，原结果已保留。', 409)
            try:
                output, repairs = self.provider.saved_output(saved['failed_output'], stage, payload)
            except AppError:
                # Retry only after preserving and accounting for the paid response.
                state.setdefault('feedback', {'code':'INVALID_MODEL_OUTPUT', 'message':'上次输出未通过格式校验，请完整重试当前步骤。'})
                if state.get('status') not in ('retrying','exhausted'):state['status'] = 'invalid'
            else:
                self.network_source_check(run, payload, source)
                receipt = {'response_id':checkpoint['response_id'], 'recovered_at':now(), 'format_repairs':repairs}
                with self.store.transaction() as db:
                    data = json.loads(self.store.one(db, 'SELECT payload FROM jobs WHERE id=?', (jid,))['payload'])
                    data.setdefault(history_key, []).append({'stage':stage, 'input_hash':input_hash,
                        'output':output, 'created_at':now(), 'reused_response':receipt})
                    data.update(active_call=None, failed_generation=None, recovered_output=receipt,
                                output_retry=dict(state,status='recovered',updated_at=now()))
                    db.execute('UPDATE jobs SET payload=?,updated_at=? WHERE id=?', (dump(data),now(),jid))
                self.event(jid, stage, '已恢复本次任务保存的完整响应，保留正文与段落，没有再次调用模型。')
                return output, data.get('usage', {})
        while True:
            if self.stop.is_set() or not self.boundary(run['id'], jid):return None
            self.network_source_check(run, payload, source)
            if state.get('status') == 'exhausted' or state['count'] > limit:self.output_retry_exhausted(jid, state)
            if state.get('status') == 'invalid':
                if state['count'] >= limit:self.output_retry_exhausted(jid, state)
                state.update(count=state['count']+1, status='retrying', updated_at=now())
                self.save_payload(jid, {'output_retry':state})
                self.event(jid, stage, '生成结果格式未通过校验，已保留响应，正在第 %s / %s 次自动重试当前步骤。' % (state['count'],limit))
            feedback = state.get('feedback')
            request = copy.deepcopy(payload)
            if feedback:request['output_retry_feedback'] = feedback
            self.save_payload(jid, {'output_retry':dict(state,status='retrying' if feedback else 'requesting',updated_at=now())})
            try:
                response = self.network_call(job,run,config,stage,request,
                    lambda:retry_call(feedback) if feedback and retry_call else call(),source)
                if response is None:return None
                output,usage = response
            except AppError as error:
                details = error.details if isinstance(error.details, dict) else {}
                if not (error.retryable and error.code in ('INVALID_MODEL_OUTPUT','INCOMPLETE_CHAPTER_PLAN','INVALID_CHAPTER_PACING')
                        and isinstance(details.get('output_validation'),dict)
                        and isinstance(details.get('response'),dict) and isinstance(details.get('usage'),dict)):
                    raise
                state.update(feedback=details['output_validation'],status='invalid',updated_at=now())
                checkpoint = {'stage':stage, 'input_hash':input_hash, 'base_commit':payload['context']['base_commit'],
                              'response_hash':digest(details['response']), 'response_id':details['response'].get('id')}
                with self.store.transaction() as db:
                    data = json.loads(self.store.one(db, 'SELECT payload FROM jobs WHERE id=?', (jid,))['payload'])
                    data.setdefault('attempts', []).append({'id':uid('attempt'), 'created_at':now(), 'status':'failed', 'usage':details['usage']})
                    data['usage'] = aggregate_usage(data)
                    data.setdefault('output_failures', []).append({'stage':stage,'input_hash':input_hash,'created_at':now(),
                        'error':state['feedback'], 'response':details['response']})
                    data.update(failed_output=details['response'],failed_generation=checkpoint,output_retry=state,active_call=None)
                    db.execute('UPDATE jobs SET payload=?,updated_at=? WHERE id=?', (dump(data),now(),jid))
                continue
            return self.save_quality_result(jid,stage,input_hash,output,usage,state,retry_key='output_retry')

    def output_retry_exhausted(self, job_id, state):
        self.save_payload(job_id, {'output_retry':dict(state,status='exhausted',updated_at=now()), 'active_call':None})
        message = ('生成结果仍未通过格式校验，已自动重试 %s 次。' % state['count'] if state['limit']
                   else '生成结果格式有误，本连接的生成格式自动重试次数设为 0。')
        raise AppError('OUTPUT_RETRY_EXHAUSTED', message+'已保留响应和进度，可在模型管理调整次数后恢复当前步骤。',409,
                       details={'retry_count':state['count'],'retry_limit':state['limit'],'stage':state['stage']})
