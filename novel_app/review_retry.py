"""Budgeted retries for editorial quotes, JSON, categories and conclusions."""
import copy,json
from .logic import AppError,require,uid,now,dump
from .quality import draft_signature
from .usage import aggregate_usage


class ReviewRetryMixin:
    def save_quality_result(self,job_id,stage,input_hash,output,usage,retry=None,retry_key='review_retry'):
        with self.store.transaction() as db:
            row=self.store.one(db,'SELECT payload FROM jobs WHERE id=?',(job_id,));data=json.loads(row['payload'])
            data.setdefault('attempts',[]).append({'id':uid('attempt'),'created_at':now(),'status':'succeeded','usage':usage})
            data['usage']=aggregate_usage(data)
            history_key='output_history' if stage in ('planning','writing') else 'quality_history'
            data.setdefault(history_key,[]).append({'stage':stage,'input_hash':input_hash,'output':output,'usage':usage,'created_at':now(),
                                                   **({'review_contract':copy.deepcopy(retry.get('review_contract')), 'source':copy.deepcopy(retry.get('source'))} if stage=='reviewing' and retry else {})})
            data['active_call']=None
            if retry:data[retry_key]=dict(retry,status='succeeded',updated_at=now())
            if retry_key=='repair_retry':data['failed_repair']=None
            if retry_key=='output_retry':data['failed_generation']=None
            db.execute('UPDATE jobs SET payload=?,updated_at=? WHERE id=?',(dump(data),now(),job_id))
            if stage=='reviewing' and output.get('consistency_adjustments'):
                db.execute('INSERT INTO job_events(job_id,phase,message,created_at) VALUES(?,?,?,?)',(job_id,'reviewing','审核列有必改意见，已校正误标的通过状态，继续按意见处理。',now()))
            if stage=='reviewing' and output.get('category_adjustments'):
                db.execute('INSERT INTO job_events(job_id,phase,message,created_at) VALUES(?,?,?,?)',(job_id,'reviewing','审核分类已统一，全部问题与原句已保留。',now()))
            if stage=='reviewing' and output.get('change_adjustments'):
                db.execute('INSERT INTO job_events(job_id,phase,message,created_at) VALUES(?,?,?,?)',(job_id,'reviewing','已修复审核报告中的状态记录类型，全部审核意见与原句已保留。',now()))
            return output,data['usage']

    def ensure_review_source(self,run,source):
        if not source:return
        draft=self.store.draft(run['project_id'],run['branch_id'],source['draft_id'])
        require(draft['status'] in ('draft','rewrite_proposal') and draft_signature(draft)==source['signature'],'STALE_DRAFT','正文在审核期间已修改，已保留本次结果，请重新审核最新稿件。',409)
        with self.store.connect() as db:
            head=self.store.branch(db,run['project_id'],run['branch_id'])['head']
            self.store.check_proposal_source(db,run['project_id'],run['branch_id'],draft)
        require(head==source['base_commit'] and draft['base_commit']==head,'STALE_HEAD','作品在审核期间已更新，请刷新稿件后继续。',409)

    def save_review_failure(self,job_id,input_hash,error,state):
        details=error.details;usage=details['usage']
        feedback={'message':error.message,**details['review_validation']}
        state=dict(state,feedback=feedback,status='invalid',updated_at=now())
        with self.store.transaction() as db:
            row=self.store.one(db,'SELECT payload FROM jobs WHERE id=?',(job_id,));data=json.loads(row['payload'])
            data.setdefault('attempts',[]).append({'id':uid('attempt'),'created_at':now(),'status':'failed','usage':usage})
            data['usage']=aggregate_usage(data)
            data.setdefault('review_failures',[]).append({'input_hash':input_hash,'created_at':now(),'error':feedback,'usage':usage,'response':details.get('response'),
                                                        'review_contract':copy.deepcopy(state.get('review_contract')), 'source':copy.deepcopy(state.get('source'))})
            data.update({'review_retry':state,'active_call':None,'failed_output':details.get('response')})
            db.execute('UPDATE jobs SET payload=?,updated_at=? WHERE id=?',(dump(data),now(),job_id))
        return state

    def review_request(self,job,run,config,payload,input_hash,call,retry_call,source):
        jid=job['id'];limit=self.provider.valid_review_retry_limit(self.provider.config('model_review').get('review_retry_limit',2))
        with self.store.connect() as db:
            saved=json.loads(self.store.one(db,'SELECT payload FROM jobs WHERE id=?',(jid,))['payload']).get('review_retry',{})
        state=dict(saved) if saved.get('input_hash')==input_hash else {'input_hash':input_hash,'count':0}
        state['limit']=limit
        state['review_contract'] = self.provider.review_contract(payload.get('context', {}))
        state['source'] = copy.deepcopy(source)
        while True:
            if not self.boundary(run['id'],jid):
                self.save_payload(jid,{'review_retry':dict(state,status='paused',updated_at=now())});return None
            self.ensure_review_source(run,source)
            if state.get('count',0)>limit or state.get('status')=='exhausted':self.review_retry_exhausted(jid,state)
            feedback=state.get('feedback')
            request_payload=copy.deepcopy(payload)
            if feedback:request_payload['review_retry_feedback']=feedback
            if not self.boundary(run['id'],jid):return None
            self.ensure_review_source(run,source)
            self.save_payload(jid,{'review_retry':dict(state,status='retrying' if feedback else 'reviewing',updated_at=now())})
            try:
                response=self.network_call(job,run,config,'reviewing',request_payload,lambda:retry_call(feedback) if feedback and retry_call else call(),source)
                if response is None:return None
                output,usage=response
            except AppError as error:
                details=error.details if isinstance(error.details,dict) else {}
                validation=details.get('review_validation') or {}
                known_review_failure=error.code in ('INVALID_MODEL_OUTPUT','REPAIR_CHECK_MISSING','REPAIR_CHECK_INVALID') and error.retryable and validation.get('kind') in ('issue_quote','change_quote','json_syntax','review_conclusion','issue_category','repair_check','rule_reference','review_schema') and isinstance(details.get('usage'),dict) and isinstance(details.get('response'),dict)
                if not known_review_failure:
                    self.save_payload(jid,{'review_retry':dict(state,status='paused',updated_at=now())});raise
                state=self.save_review_failure(jid,input_hash,error,state)
                if not self.boundary(run['id'],jid):
                    self.save_payload(jid,{'review_retry':dict(state,status='paused',updated_at=now())});return None
                self.ensure_review_source(run,source)
                if state['count']>=limit:self.review_retry_exhausted(jid,state)
                state.update(count=state['count']+1,status='retrying',updated_at=now())
                self.save_payload(jid,{'review_retry':state})
                reason={'json_syntax':'审核输出格式有误','review_conclusion':'审核结论与问题清单不一致','issue_category':'审核问题的分类不明确','repair_check':'审核未完整复核本轮修改清单','rule_reference':'审核引用的规则编号或等级有误','review_schema':'审核字段不完整或格式有误'}.get(validation.get('kind'),'审核引用未匹配')
                self.event(jid,'reviewing',reason+'，正文已保留，正在第 %s / %s 次自动重审。'%(state['count'],limit))
                continue
            return self.save_quality_result(jid,'reviewing',input_hash,output,usage,state)

    def review_retry_exhausted(self,job_id,state):
        state=dict(state,status='exhausted',updated_at=now());self.save_payload(job_id,{'review_retry':state,'active_call':None})
        reason={'json_syntax':'审核输出格式仍有误','review_conclusion':'审核结论与问题清单仍不一致','issue_category':'审核问题的分类仍不明确','repair_check':'审核仍未完整复核本轮修改清单','rule_reference':'审核引用的规则编号或等级仍有误','review_schema':'审核字段仍不完整或格式有误'}.get(state.get('feedback',{}).get('kind'),'审核引用仍未匹配')
        message=reason+'，已自动重审 %s 次。正文已保留，可调整重试次数后恢复任务。'%state.get('count',0) if state['limit'] else reason+'，自动重试次数设为 0，正文已保留。恢复任务可重新审核。'
        raise AppError('REVIEW_RETRY_EXHAUSTED',message,409,details={'retry_count':state.get('count',0),'retry_limit':state['limit'],'review_validation':state.get('feedback')})
