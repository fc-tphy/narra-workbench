"""Retry interrupted model requests at the same checkpoint and within budget."""
import json,time
from .logic import AppError,require,digest,now


def transient_model_error(error):
    details = error.details if isinstance(error.details, dict) else {}
    transport = details.get('transport') or {}
    return (error.code == 'UPSTREAM_CONNECTION_FAILED' and transport.get('kind') == 'dns_resolution' and transport.get('request_sent') is False) or (error.code == 'UPSTREAM_RESULT_UNKNOWN' and transport.get('kind') in ('incomplete_read', 'connection_interrupted', 'timeout')) or (
        error.code == 'UPSTREAM_ERROR' and error.retryable and transport.get('kind') == 'http_status')


class NetworkRetryMixin:
    def network_source_check(self,run,payload,source):
        if source:
            self.ensure_review_source(run,source)
            return
        context=payload.get('context',payload)
        base=context.get('base_commit') if isinstance(context,dict) else None
        if base:
            with self.store.connect() as db:
                head=self.store.branch(db,run['project_id'],run['branch_id'])['head']
            require(head==base,'STALE_HEAD','作品资料在等待重连时已更新，已保留当前进度，请刷新后继续。',409)

    def network_wait(self,run_id,job_id,seconds):
        deadline=time.monotonic()+seconds
        while time.monotonic()<deadline:
            if self.stop.is_set() or not self.boundary(run_id,job_id):return False
            if self.stop.wait(min(.25,max(0,deadline-time.monotonic()))):return False
        return not self.stop.is_set() and self.boundary(run_id,job_id)

    def network_call(self,job,run,config,stage,payload,call,source=None):
        task='model_review' if stage=='reviewing' else stage
        with self.provider.using_routes(config.get('model_routes'), config):
            cfg = self.provider.config(task)
            return self._network_call(job,run,config,stage,payload,call,source,cfg,task)

    def _network_call(self,job,run,config,stage,payload,call,source,cfg,task):
        jid=job['id']
        limit=self.provider.valid_network_retry_limit(cfg.get('network_retry_limit',2))
        delay=self.provider.valid_network_retry_delay(cfg.get('network_retry_delay',3))
        context=payload.get('context',payload)
        system=self.provider.request_prompt(payload,task)
        review_contract = self.provider.review_contract(context) if task == 'model_review' else None
        request_hash=digest({'task':task,'payload':payload,'system':system,'connection':self.provider.identity(cfg), **({'review_contract':review_contract} if review_contract else {})})
        with self.store.connect() as db:
            data=json.loads(self.store.one(db,'SELECT payload FROM jobs WHERE id=?',(jid,))['payload'])
        saved=data.get('network_retry',{})
        state=dict(saved) if saved.get('request_hash')==request_hash else {'request_hash':request_hash,'count':0}
        state.update(stage=stage,limit=limit,delay_seconds=delay)
        if not limit:state.update(count=0,status='ready')
        while True:
            if self.stop.is_set() or not self.boundary(run['id'],jid):return None
            self.network_source_check(run,payload,source)
            if state.get('status')=='exhausted' or state.get('count',0)>limit:self.network_retry_exhausted(jid,state)
            # Recheck a saved task's connection after waiting; freeze only one attempt.
            cfg = self.provider.config(task)
            try:
                with self.provider.using_config(task, cfg):
                    reservation=self._budget_check(run,config,payload,system,task)
                    if not self.boundary(run['id'],jid):return None
                    self.network_source_check(run,payload,source)
                    self.save_payload(jid,{'active_call':{'stage':stage,'started_at':now(),'reserved_cost':reservation,'allow_estimated_retry':bool(limit),'connection':self.provider.identity(cfg),
                                           'requested_max_tokens':self.provider.output_limit(task,cfg),'request_timeout_seconds':cfg.get('request_timeout_seconds',600),
                                           'price_snapshot':{key:cfg.get(key) for key in ('input_price','cached_input_price','output_price')}},
                                           'network_retry':dict(state,status='requesting',updated_at=now())})
                    result=call()
            except AppError as error:
                details=error.details if isinstance(error.details,dict) else {}
                transport=details.get('transport') or {}
                transient = transient_model_error(error)
                if not transient:raise
                if not limit:
                    state.update(status='disabled',last_error=error.message,updated_at=now())
                    self.save_payload(jid,{'network_retry':state})
                    error.message += ' 本连接的网络自动重试设为 0 次，因此暂停；可在模型管理中调整。'
                    raise
                usage=details.get('usage') or {**self.provider.identity(cfg),'engine':'api','task':task,'input_tokens':None,'output_tokens':None,'cost':reservation,
                       'cost_is_estimate':True,'cost_basis':'网络中断未返回用量，暂按调用前预算预留估算，待实际账单核对',
                       'transport_error':transport,'reserved_cost':reservation}
                self.record_attempt(jid,usage,'failed' if details.get('usage') else 'unknown')
                state.update(last_error=error.message,last_transport=transport,last_connection=self.provider.identity(cfg),status='waiting',updated_at=now())
                self.save_payload(jid,{'active_call':None,'network_retry':state})
                if self.stop.is_set() or not self.boundary(run['id'],jid):return None
                if state['count']>=limit:self.network_retry_exhausted(jid,state)
                state.update(count=state['count']+1,status='reconnecting',updated_at=now())
                self.save_payload(jid,{'network_retry':state})
                self.event(jid,stage,'模型连接中断，已保留当前进度，%s 秒后第 %s / %s 次自动重连并重试当前步骤。'%(delay,state['count'],limit))
                if not self.network_wait(run['id'],jid,delay):return None
                continue
            self.save_payload(jid,{'network_retry':dict(state,status='succeeded',updated_at=now())})
            return result

    def network_retry_exhausted(self,job_id,state):
        self.save_payload(job_id,{'active_call':None,'network_retry':dict(state,status='exhausted',updated_at=now())})
        reason='模型地址或网络代理的域名仍无法解析' if (state.get('last_transport') or {}).get('kind')=='dns_resolution' else '模型连接仍未恢复'
        raise AppError('NETWORK_RETRY_EXHAUSTED',reason+'，已自动重试 %s 次。当前稿件和进度已保留，可恢复任务继续。'%state.get('count',0),409,retryable=True,
                       details={'retry_count':state.get('count',0),'retry_limit':state['limit'],'stage':state['stage'],
                                'transport':state.get('last_transport'),'connection':state.get('last_connection')})
