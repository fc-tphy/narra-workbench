"""Recover paid edits and retry invalid patches at the same manuscript checkpoint."""
import copy
import json

from .chapters import revision_scope
from .logic import AppError, digest, dump, now, require
from .quality import draft_signature
from .auto_quality import mandatory_targets


def repair_checkpoint(draft, targets, response, input_hash=None):
    return {'draft_id': draft['id'], 'version': draft['version'], 'signature': draft_signature(draft),
            'base_commit': draft['base_commit'], 'scope': revision_scope(draft),
            'targets_hash': digest(targets), 'response_hash': digest(response),
            'response_id': response.get('id'), 'input_hash': input_hash}


def legacy_automatic_repair_checkpoint(config, payload, error, draft, failed_at):
    response = payload.get('failed_output')
    if config.get('operation', 'generate') != 'generate' or error.get('code') != 'INVALID_REPAIR_EDIT' or not isinstance(response, dict):
        return None
    attempt = next(iter(reversed(payload.get('attempts', []))), {})
    model, report = draft.get('model_review') or {}, draft.get('review') or {}
    if (draft.get('status') != 'draft' or draft.get('updated_at', '') > failed_at
            or model.get('signature') != draft_signature(draft) or model.get('base_commit') != payload.get('base_commit')
            or report.get('draft_hash') != digest(draft['text']) or report.get('base_commit') != payload.get('base_commit')
            or draft['base_commit'] != payload.get('base_commit') or not response.get('id')
            or response['id'] != (error.get('details') or {}).get('provider_response_id')
            or response['id'] != attempt.get('usage', {}).get('provider_response_id')
            or attempt.get('status') != 'failed' or attempt.get('usage', {}).get('task') != 'rewriting'):
        return None
    targets = mandatory_targets(draft)
    if not targets:return None
    return dict(repair_checkpoint(draft, targets, response), legacy=True)


def legacy_repair_checkpoint(config, payload, error):
    """Older jobs saved the raw response but not its source checkpoint."""
    response = payload.get('failed_output')
    if (config.get('operation') != 'rewrite' or config.get('delivery') != 'editor'
            or error.get('code') != 'INVALID_REPAIR_EDIT' or payload.get('forced_rewrite_done')
            or not payload.get('source_checked') or not isinstance(response, dict)):
        return None
    response_id = response.get('id')
    attempt = next(iter(reversed(payload.get('attempts', []))), {})
    if (not response_id or response_id != (error.get('details') or {}).get('provider_response_id')
            or response_id != attempt.get('usage', {}).get('provider_response_id')
            or not config.get('source_signature') or config.get('draft_version') is None):
        return None
    return {'draft_id': config['draft_id'], 'version': config['draft_version'],
            'signature': config['source_signature'], 'base_commit': config['expected_head'],
            'scope': payload.get('revision_scope'), 'targets_hash': digest(config['repair_targets']),
            'response_hash': digest(response), 'response_id': response_id, 'legacy': True}


class RepairRecoveryMixin:
    def recover_repair_result(self, job, run, config, payload, input_hash, saved, previous_hashes=()):
        checkpoint = saved.get('failed_repair')
        if not checkpoint:
            return None
        draft, targets = payload['draft'], payload['feedback']['repair_targets']
        refreshes_report = not (config.get('operation') == 'rewrite' and config.get('delivery') == 'editor')
        require(draft['id'] == checkpoint['draft_id'] and (refreshes_report or draft['version'] == checkpoint['version'])
                and draft_signature(draft) == checkpoint['signature']
                and revision_scope(draft) == checkpoint['scope'],
                'STALE_DRAFT', '编辑稿已变化，旧修改结果已保留，请按当前稿件重新发起 AI 修改。', 409)
        require(draft['base_commit'] == checkpoint['base_commit'] == payload['context']['base_commit'],
                'STALE_HEAD', '作品已更新，请按当前稿件重新发起 AI 修改。', 409)
        require(digest(targets) == checkpoint['targets_hash']
                and digest(saved.get('failed_output')) == checkpoint['response_hash'],
                'REPAIR_RESPONSE_MISMATCH', '保存的修改结果与本次要求不一致，请重新发起 AI 修改。', 409)
        require(not checkpoint.get('input_hash') or checkpoint['input_hash'] == input_hash or checkpoint['input_hash'] in previous_hashes,
                'REPAIR_RESPONSE_MISMATCH', '修改依据或模型分工已有变化，旧结果已保留，请按当前稿件重新发起修改。', 409)
        self.ensure_review_source(run, {'draft_id': draft['id'], 'signature': checkpoint['signature'],
                                        'base_commit': checkpoint['base_commit']})
        if refreshes_report and checkpoint['version'] != draft['version']:
            # _process checked the old version before refreshing the local report.
            # Keep that refreshed checkpoint resumable if budget blocks a retry.
            checkpoint = dict(checkpoint, version=draft['version'])
            self.save_payload(job['id'], {'failed_repair':checkpoint})
        try:
            output = self.provider.saved_repair(saved['failed_output'], draft, targets)
        except AppError:
            # A response which still fails validation needs a new model attempt on this explicit resume.
            return None
        with self.store.transaction() as db:
            data = json.loads(self.store.one(db, 'SELECT payload FROM jobs WHERE id=?', (job['id'],))['payload'])
            receipt = {'response_id': checkpoint['response_id'], 'recovered_at': now()}
            data.setdefault('quality_history', []).append({'stage': 'rewriting', 'input_hash': input_hash,
                'output': output, 'usage': data.get('usage', {}), 'created_at': now(), 'reused_response': receipt})
            data.update(active_call=None, recovered_repair=receipt, failed_repair=None)
            if data.get('repair_retry'):data['repair_retry'].update(status='recovered',updated_at=now())
            # The failed attempt already contains this response's cost and tokens.
            db.execute('UPDATE jobs SET payload=?,updated_at=? WHERE id=?', (dump(data), now(), job['id']))
        self.event(job['id'], 'rewriting', '已复用本次任务保存的修改结果，没有再次调用模型。')
        return output, data.get('usage', {})

    def repair_request(self, job, run, config, payload, input_hash, call, retry_call, saved, previous_hashes=()):
        recovered = self.recover_repair_result(job, run, config, payload, input_hash, saved, previous_hashes)
        if recovered is not None:return recovered
        jid = job['id']; draft = payload['draft']
        source = {'draft_id': draft['id'], 'signature': draft_signature(draft), 'base_commit': draft['base_commit']}
        limit = self.provider.valid_repair_retry_limit(self.provider.config('rewriting').get('repair_retry_limit', 3))
        previous = saved.get('repair_retry') or {}
        state = dict(previous) if previous.get('input_hash') == input_hash else {'input_hash':input_hash, 'count':0}
        state['limit'] = limit
        while True:
            if self.stop.is_set() or not self.boundary(run['id'], jid):return None
            self.ensure_review_source(run, source)
            current = self.store.draft(run['project_id'], run['branch_id'], draft['id'])
            require(current['version'] == draft['version'], 'STALE_DRAFT', '编辑稿或审核意见已更新，请按当前版本重新修改。', 409)
            if state.get('status') == 'exhausted' or state['count'] > limit:self.repair_retry_exhausted(jid, state)
            feedback = state.get('feedback')
            request = copy.deepcopy(payload)
            if feedback:request['feedback']['repair_retry_feedback'] = feedback
            state.update(status='retrying' if feedback else 'rewriting', updated_at=now())
            self.save_payload(jid, {'repair_retry':state})
            try:
                response = self.network_call(job, run, config, 'rewriting', request,
                    lambda: retry_call(feedback) if feedback and retry_call else call(), source)
                if response is None:return None
                output, usage = response
            except AppError as error:
                details = error.details if isinstance(error.details, dict) else {}
                if isinstance(details.get('response'), dict):
                    details['repair_checkpoint'] = repair_checkpoint(draft, payload['feedback']['repair_targets'], details['response'], input_hash)
                if not (error.retryable and isinstance(details.get('repair_validation'), dict)
                        and isinstance(details.get('usage'), dict) and isinstance(details.get('response'), dict)):
                    raise
                # Record each rejected paid result once; retry within the same budget.
                self.record_attempt(jid, details['usage'], 'failed')
                state.update(feedback=details['repair_validation'], status='invalid', updated_at=now())
                self.save_payload(jid, {'failed_output':details['response'], 'failed_repair':details['repair_checkpoint'],
                                       'repair_retry':state, 'active_call':None})
                if self.stop.is_set() or not self.boundary(run['id'], jid):return None
                self.ensure_review_source(run, source)
                if state['count'] >= limit:self.repair_retry_exhausted(jid, state)
                state.update(count=state['count']+1, status='retrying', updated_at=now())
                self.save_payload(jid, {'repair_retry':state})
                self.event(jid, 'rewriting', '修改结果未通过校验，原稿已保留，正在第 %s / %s 次重新生成本轮修改。' % (state['count'], limit))
                continue
            return self.save_quality_result(jid, 'rewriting', input_hash, output, usage, state, retry_key='repair_retry')

    def repair_retry_exhausted(self, job_id, state):
        state = dict(state, status='exhausted', updated_at=now())
        self.save_payload(job_id, {'repair_retry':state, 'active_call':None})
        message = ('修改结果仍未通过校验，已自动重试 %s 次。' % state['count'] if state['limit']
                   else '修改结果未通过校验，本连接的修改自动重试次数设为 0。')
        raise AppError('REPAIR_RETRY_EXHAUSTED', message+'原稿和问题清单已保留，可在模型管理调整次数后恢复当前任务。', 409,
                       details={'retry_count':state['count'], 'retry_limit':state['limit'], 'repair_validation':state.get('feedback')})
