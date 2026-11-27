import copy
import json
import random
import secrets
import threading
from .task_budget import refresh_budget, valid_budget
from .logic import AppError, require, uid, now, dump, digest, timeline_validate, count_chars
from .provider import offline_demo, PROMPT_VERSION, REVIEW_VERSION
from .chapters import revision_scope
from .quality import chapter_quality, draft_signature
from .continuation import ContinuationMixin
from .activity import ActivityMixin
from .usage import aggregate_usage
from .review_retry import ReviewRetryMixin
from .repairs import repair_targets, remaining_targets
from .repair_recovery import RepairRecoveryMixin, legacy_repair_checkpoint, legacy_automatic_repair_checkpoint
from .chapter_preparation import ChapterPreparationMixin
from .network_retry import NetworkRetryMixin
from .output_retry import OutputRetryMixin, legacy_writing_checkpoint
from .auto_quality import quality_limits, automatic_rounds, mandatory_targets
from .model_connections import workflow_tasks, previous_task_routes
from .volume_revision import VolumeRevisionMixin

STAGES = ['queued','preparing','planning','writing','rewriting','reviewing','awaiting_accept','completed']
ACTIVE = ('preparing','planning','writing','rewriting','reviewing','committing')


class Worker(VolumeRevisionMixin, ContinuationMixin, ActivityMixin, ReviewRetryMixin, RepairRecoveryMixin, ChapterPreparationMixin, NetworkRetryMixin, OutputRetryMixin):
    def __init__(self, store, provider):
        self.store, self.provider = store, provider
        self.wake = threading.Event()
        self.stop = threading.Event()
        self.thread = None

    def start(self):
        self.recover()
        self.thread = threading.Thread(target=self.loop,name='narra-worker',daemon=True)
        self.thread.start()

    def recover(self):
        with self.store.transaction() as db:
            rows = db.execute("SELECT jobs.*,runs.status AS run_status FROM jobs JOIN runs ON jobs.run_id=runs.id WHERE runs.status!='deleted' AND jobs.status IN ('preparing','planning','writing','rewriting','reviewing','committing','failed')").fetchall()
            for row in rows:
                payload = json.loads(row['payload'])
                previous_error=json.loads(row['error']) if row['error'] else {}
                if row['status']=='failed' and (previous_error.get('code')!='INTERNAL_JOB_ERROR' or not payload.get('active_call')):
                    continue
                writing_recorded = ((payload.get('failed_generation') or {}).get('stage') == 'writing'
                                    or any(h.get('stage') == 'writing' for h in payload.get('output_history', [])))
                call=payload.get('active_call') or ({'stage':'writing'} if row['phase']=='writing' and payload.get('engine')=='api' and not payload.get('output') and not writing_recorded else None)
                uncertain=self.close_interrupted_call(payload,call) if call else False
                status='result_unknown' if uncertain else 'paused'
                error = {'code':'UPSTREAM_RESULT_UNKNOWN' if uncertain else 'INTERRUPTED', 'message':'上次模型调用的结果未完整保存。现有正文、审核意见与进度已保留，请核对该次调用后继续。' if uncertain else '服务中断，已保留检查点，可恢复。', 'retryable':not uncertain}
                if row['run_status']=='cancelled':status='cancelled'
                db.execute('UPDATE jobs SET status=?,error=?,payload=?,updated_at=? WHERE id=?',(status,dump(error),dump(payload),now(),row['id']))
                db.execute("UPDATE runs SET status='paused' WHERE id=? AND status NOT IN ('cancelled','deleted')",(row['run_id'],))
                db.execute('INSERT INTO job_events(job_id,phase,message,created_at) VALUES(?,?,?,?)',(row['id'],row['phase'],error['message'],now()))

    @staticmethod
    def close_interrupted_call(payload,call):
        """Account for an unrecorded call once without discarding paid checkpoints."""
        attempts=payload.setdefault('attempts',[])
        recorded=[a for a in attempts if call.get('started_at') and a.get('created_at','')>=call['started_at']]
        if not recorded:
            stage=call.get('stage')
            unknown={'engine':'api','model':(payload.get('usage') or {}).get('model'), **call.get('connection', {}),
                     'task':'model_review' if stage=='reviewing' else stage,'input_tokens':None,'output_tokens':None,'cost':None,
                     'cost_basis':'模型调用中断，未收到完整结果及用量回执'}
            unknown.update({key:call[key] for key in ('reserved_cost','price_snapshot','requested_max_tokens','request_timeout_seconds') if key in call})
            if call.get('allow_estimated_retry') and isinstance(call.get('reserved_cost'),(int,float)) and call['reserved_cost']>=0:
                unknown.update(cost=call['reserved_cost'],reserved_cost=call['reserved_cost'],cost_is_estimate=True,
                               cost_basis='网络中断未返回用量，暂按预算预留估算，待实际账单核对')
            attempts.append({'id':uid('attempt'),'created_at':now(),'status':'unknown','call_started_at':call.get('started_at'),'usage':unknown})
        payload['usage']=aggregate_usage(payload)
        payload['active_call']=None
        return any(a.get('status')=='unknown' and a.get('usage',{}).get('cost') is None for a in (recorded or [attempts[-1]]))

    def event(self, job_id, phase, message):
        with self.store.transaction() as db:
            owner=self.store.one(db,'SELECT runs.status FROM runs JOIN jobs ON jobs.run_id=runs.id WHERE jobs.id=?',(job_id,))
            if owner['status']=='deleted':return
            db.execute('UPDATE jobs SET status=?,phase=?,updated_at=? WHERE id=?',(phase,phase,now(),job_id))
            db.execute('INSERT INTO job_events(job_id,phase,message,created_at) VALUES(?,?,?,?)',(job_id,phase,message,now()))

    def create_run(self, project_id, branch_id, data):
        try:
            return self._create_run(project_id, branch_id, data)
        except AppError:
            # A concurrent duplicate can finish between the first lookup and
            # draft validation. Reuse that exact action even if its draft moved on.
            with self.store.connect() as db:
                existing = db.execute('SELECT * FROM runs WHERE project_id=? AND idempotency_key=?',
                    (project_id, str(data.get('idempotency_key', '')))).fetchone()
                if existing and existing['branch_id'] == branch_id:
                    original = json.loads(existing['payload']).get('client_request_hash')
                    if original and original == digest({k: v for k, v in data.items() if k != 'idempotency_key'}):
                        return {'run_id': existing['id'], 'status': existing['status'], 'reused': True}
            raise

    def _create_run(self, project_id, branch_id, data):
        body = {k:copy.deepcopy(v) for k,v in data.items() if k!='idempotency_key'}
        key = str(data.get('idempotency_key',''))
        require(0<len(key)<=160,'MISSING_IDEMPOTENCY_KEY','任务需要稳定的幂等键。')
        client_hash = digest(body)
        # Retry the same submitted action before rechecking mutable draft state.
        # A completed edit/review may already have advanced that draft's version.
        with self.store.connect() as db:
            existing = db.execute('SELECT * FROM runs WHERE project_id=? AND idempotency_key=?', (project_id, key)).fetchone()
            if existing:
                original = json.loads(existing['payload']).get('client_request_hash')
                if original:
                    require(existing['branch_id']==branch_id and original==client_hash,
                            'IDEMPOTENCY_CONFLICT','相同幂等键对应了不同请求或分支。',409)
                    return {'run_id':existing['id'],'status':existing['status'],'reused':True}
        require(body.get('engine','demo') in ('demo','api'),'INVALID_ENGINE','请选择 API 或离线演示。')
        require(body.get('mode','collaborative') in ('collaborative','automatic'),'INVALID_MODE','请选择协作或自动模式。')
        operation = body.get('operation', 'generate')
        require(operation in ('generate', 'review', 'rewrite'), 'INVALID_OPERATION', '请选择生成、审核或重写。')
        body['operation'] = operation
        require(isinstance(body.get('start_paused',False),bool) and isinstance(body.get('revise_existing',False),bool), 'INVALID_INPUT', '任务启动方式不正确。')
        require(isinstance(body.get('revision_only',False),bool) and (not body.get('revision_only') or body.get('revise_existing')), 'INVALID_REVISION_SCOPE', '仅修改已有章节需要同时选择重构已有章节。')
        require(not body.get('revise_existing') or operation=='generate', 'INVALID_REVISION_SCOPE', '整卷重构属于改写后续写任务。')
        if 'quality_limits' in body:
            body['quality_limits'] = quality_limits(body['quality_limits'])
        if operation == 'rewrite':
            require(body.get('delivery', 'candidate') in ('candidate', 'editor'), 'INVALID_OPERATION', '请选择修改编辑稿或生成候选。')
            require(isinstance(body.get('rewrite_note', ''), str), 'INVALID_INPUT', '修改要求请填写文字。')
        try:
            maximum = int(1 if body.get('max_chapters') is None else body['max_chapters'])
        except (TypeError, ValueError, OverflowError):
            raise AppError('INVALID_BATCH','请填写大于零的整章节数。')
        if operation != 'generate':
            maximum = 1
            require(body.get('draft_id'), 'MISSING_DRAFT', '请先打开要处理的章节。')
            source = self.store.draft(project_id, branch_id, body['draft_id'])
            require(source['status'] == 'draft', 'DRAFT_CLOSED', '请先打开当前章节的编辑稿。', 409)
            require(not source.get('formal_chapter_id') or source['formal_chapter_id']==source['chapter_id'],'CANDIDATE_IS_REVISION','本章已有正式正文，请先将这份候选稿作为本章修订，再审核保存。',409)
            require(body.get('draft_version', source['version']) == source['version'], 'STALE_DRAFT', '章节已更新，请重新提交本次审核。', 409)
            body['source_signature'] = draft_signature(source)
            if operation == 'rewrite' and body.get('rewrite_mode') == 'issues':
                review_source = source
                if body.get('proposal_id'):
                    view = self.store.rewrite_proposal(project_id, branch_id, body['proposal_id'])
                    require(view['source']['id'] == source['id'] and view['can_apply'], 'STALE_REWRITE_SOURCE', view['reason'] or '候选不属于当前稿件。', 409)
                    review_source = view['proposal']
                    require(body.get('proposal_version') == review_source['version'], 'STALE_DRAFT', '候选已更新，请重新打开问题清单。', 409)
                elif body.get('delivery') != 'editor':
                    available = next((p for p in source.get('rewrite_proposals', []) if not p['processing']), None)
                    if available:
                        view = self.store.rewrite_proposal(project_id, branch_id, available['id'])
                        require(not view['can_apply'], 'REPAIR_PROPOSAL_AVAILABLE', '本章已有候选，请在候选对照中继续修改。', 409, details={'proposal_id': available['id']})
                body['repair_targets'] = repair_targets(review_source, body.get('issue_ids'))
            if operation == 'rewrite' and body.get('delivery') == 'editor':
                require(body.get('engine') == 'api', 'INVALID_ENGINE', 'AI 修改需要连接模型。')
                require(not body.get('proposal_id'), 'INVALID_OPERATION', '直接修改使用当前编辑稿。')
                targets = body.get('repair_targets', []) if body.get('rewrite_mode') == 'issues' else []
                note = body.get('rewrite_note', '').strip()
                require(targets or note, 'REPAIR_INSTRUCTION_REQUIRED', '请选择审核问题，或填写本次修改要求。')
                if note:
                    targets.append({'issue_id': 'author_request', 'category': 'author', 'severity': 'review',
                                    'explanation': note, 'source_spans': []})
                body.update(rewrite_mode='issues', repair_targets=targets)
        require(maximum>=1 and not isinstance(body.get('max_chapters'),bool) and (not isinstance(body.get('max_chapters'),float) or body['max_chapters']==maximum),'INVALID_BATCH','请填写大于零的整章节数。')
        body['max_chapters']=maximum
        if body.get('engine')=='api':
            require(float(body.get('budget',0))>0,'INVALID_BUDGET','请填写大于零的本批预算。')
        request_hash = digest(body)
        with self.store.transaction() as db:
            existing = db.execute('SELECT * FROM runs WHERE project_id=? AND idempotency_key=?',(project_id,key)).fetchone()
            if existing:
                original = json.loads(existing['payload']).get('client_request_hash')
                matches = original==client_hash if original else existing['request_hash']==request_hash
                require(matches and existing['branch_id']==branch_id,'IDEMPOTENCY_CONFLICT','相同幂等键对应了不同请求或分支。',409)
                return {'run_id':existing['id'],'status':existing['status'],'reused':True}
            branch,state = self.store.read_state(db,project_id,branch_id)
            self.store.assert_head(branch,body.get('expected_head'))
            require(not db.execute("SELECT 1 FROM story_jobs WHERE project_id=? AND branch_id=? AND status='running'", (project_id,branch_id)).fetchone(), 'PLANNING_BUSY', '一键规划正在更新作品资料，请完成或取消后开始写作。', 409)
            if body.get('engine') == 'api':
                body['model_routes'] = self.provider.route_snapshot(workflow_tasks(body, state, include_optional=True))
                with self.provider.using_routes(body['model_routes']):
                    self.provider.require_tasks(workflow_tasks(body, state))
            self.prepare_continuation(db,state,body,project_id,branch_id)
            source_id=body.get('draft_id') if operation!='generate' else body.get('initial_draft_id')
            if source_id:
                pending = db.execute("SELECT jobs.* FROM jobs JOIN runs ON jobs.run_id=runs.id WHERE runs.project_id=? AND runs.branch_id=? AND jobs.status NOT IN ('completed','cancelled')", (project_id, branch_id)).fetchall()
                for task in pending:
                    if json.loads(task['payload']).get('draft_id') == source_id:
                        require(task['status'] in ('awaiting_accept', 'paused', 'blocked', 'failed', 'result_unknown'), 'DRAFT_BUSY', '这一章正在处理，请等待完成或取消旧任务。', 409)
                        require(task['status'] != 'result_unknown', 'UPSTREAM_RESULT_UNKNOWN', '请先核对上一项任务的调用结果并取消旧任务。', 409)
                        db.execute("UPDATE jobs SET status='cancelled',updated_at=? WHERE id=?", (now(), task['id']))
                        db.execute("UPDATE runs SET status='cancelled' WHERE id=?", (task['run_id'],))
                        db.execute("UPDATE jobs SET status='cancelled',updated_at=? WHERE run_id=? AND status='queued'", (now(), task['run_id']))
            if body.get('engine') == 'api':
                primary = 'model_review' if operation == 'review' else 'rewriting' if operation == 'rewrite' or body.get('revision_only') else 'writing'
                body['provider_model'] = body['model_routes'][primary]['model']
                body['provider_endpoint_hash'] = body['model_routes'][primary]['endpoint_hash']
            body.update({'engine':body.get('engine','demo'),'mode':body.get('mode','collaborative'),'client_request_hash':client_hash})
            run_id = uid('run')
            db.execute('INSERT INTO runs VALUES(?,?,?,?,?,?,?,?)',(run_id,project_id,branch_id,key,request_hash,dump(body),'paused' if body.get('start_paused') else 'running',now()))
            if body.get('revision_items'):
                item=body['revision_items'][0]
                self.enqueue_job(db,run_id,1,{'volume_revision':item,'chapter':{'seq':item['seq'],'volume_id':body['volume_id']}})
            elif body.get('initial_draft_id'):
                self.enqueue_job(db,run_id,0,{'draft_id':body['initial_draft_id'],'source_signature':body['initial_draft_signature'],'continuation_prelude':True})
            elif body.get('writing_scope') in ('volume','book') and self.volume_progress(state,body)['complete']:
                db.execute("UPDATE runs SET status='completed' WHERE id=?",(run_id,))
            else:
                self.enqueue_job(db,run_id,1,{'draft_id':body['draft_id']} if operation!='generate' else {})
            status=self.store.one(db,'SELECT status FROM runs WHERE id=?',(run_id,))['status']
        self.wake.set()
        return {'run_id':run_id,'status':status}

    def list_runs(self, project_id, branch_id, compact=False):
        with self.store.connect() as db:
            branch,state=self.store.read_state(db,project_id,branch_id)
            result = []
            for row in db.execute("SELECT * FROM runs WHERE project_id=? AND branch_id=? AND status!='deleted' ORDER BY created_at DESC",(project_id,branch_id)):
                r = dict(row)
                r['payload'] = json.loads(r['payload'])
                r['jobs'] = []
                for job in db.execute('SELECT * FROM jobs WHERE run_id=? ORDER BY seq',(r['id'],)):
                    j=dict(job)
                    j['payload']=self.priced_payload(json.loads(j['payload']),r['payload'])
                    offset=sum(x['status'] not in ('completed','cancelled') for x in r['jobs'])
                    j['chapter']=self.activity_chapter(db,state,r['payload'],j['payload'],j['seq'],project_id,branch_id,offset,j['id'])
                    j['error']=json.loads(j['error']) if j['error'] else None
                    j['events']=[dict(e) for e in db.execute('SELECT * FROM job_events WHERE job_id=? ORDER BY seq',(j['id'],))]
                    dice=db.execute('SELECT payload FROM dice WHERE job_id=?',(j['id'],)).fetchone()
                    j['dice']=json.loads(dice['payload']) if dice else None
                    if compact:
                        for key in ('output','failed_output','quality_history','output_history','review_failures','output_failures','model_review','context_manifest','planned_output'):
                            j['payload'].pop(key,None)
                        if j['payload'].get('review_retry'):
                            retry=j['payload']['review_retry']
                            j['payload']['review_retry']={**{k:retry.get(k) for k in ('count','limit','status')},'reason_kind':retry.get('feedback',{}).get('kind')}
                        if j['payload'].get('repair_retry'):
                            j['payload']['repair_retry']={k:j['payload']['repair_retry'].get(k) for k in ('count','limit','status')}
                        if j['payload'].get('output_retry'):
                            j['payload']['output_retry']={k:j['payload']['output_retry'].get(k) for k in ('stage','count','limit','status')}
                        if j['payload'].get('network_retry'):
                            j['payload']['network_retry']={k:j['payload']['network_retry'].get(k) for k in ('count','limit','status','stage','delay_seconds')}
                        j['event_count']=len(j['events']);j['events']=j['events'][-30:]
                    r['jobs'].append(j)
                result.append(r)
            for r in result:
                r['progress']={'head':branch['head'],'completed_new_chapters':sum(j['seq']>0 and j['status']=='completed' and not j['payload'].get('volume_revision') for j in r['jobs']),
                    'completed_revisions':sum(j['status']=='completed' and bool(j['payload'].get('volume_revision')) for j in r['jobs']),
                    'requested_revisions':len(r['payload'].get('revision_items',[])),
                    'requested_new_chapters':r['payload'].get('max_chapters'),'volume':self.volume_progress(state,r['payload'])}
            return result

    def control(self, project_id, branch_id, run_id, action, confirm_unknown=False, budget=None, options=None):
        require(action in ('pause','resume','cancel'),'INVALID_CONTROL','未知的任务控制命令。')
        with self.store.transaction() as db:
            run=self.store.one(db,'SELECT * FROM runs WHERE id=? AND project_id=? AND branch_id=?',(run_id,project_id,branch_id))
            self.store.branch(db, project_id, branch_id)
            if action == 'resume':
                require(not db.execute("SELECT 1 FROM story_jobs WHERE project_id=? AND branch_id=? AND status='running'", (project_id,branch_id)).fetchone(), 'PLANNING_BUSY', '一键规划正在更新作品资料，请完成或取消后继续写作。', 409)
            require(run['status'] not in ('completed','cancelled','deleted'),'RUN_FINISHED','任务已完成、取消或删除。',409)
            if action=='pause':
                db.execute("UPDATE runs SET status='paused' WHERE id=?",(run_id,))
            elif action=='cancel':
                db.execute("UPDATE runs SET status='cancelled' WHERE id=?",(run_id,))
                db.execute("UPDATE jobs SET status='cancelled' WHERE run_id=? AND status IN ('queued','paused','failed','blocked','result_unknown','awaiting_accept')",(run_id,))
            else:
                config=json.loads(run['payload'])
                if options:
                    if options.get('mode') in ('automatic','collaborative'):config['mode']=options['mode']
                    if 'auto_plan' in options:config['auto_plan']=bool(options['auto_plan'])
                    if 'quality_limits' in options:config['quality_limits']=quality_limits(options['quality_limits'])
                    if options.get('use_current_models') and config.get('engine') == 'api':
                        require(not db.execute("SELECT id FROM jobs WHERE run_id=? AND status IN ('preparing','planning','writing','rewriting','reviewing','committing')", (run_id,)).fetchone(),
                                'MODEL_CALL_ACTIVE', '当前步骤仍在返回结果，请稍后再切换本任务的模型分工。', 409)
                        _, state = self.store.read_state(db, project_id, branch_id)
                        routes = self.provider.route_snapshot(workflow_tasks(config, state, include_optional=True))
                        with self.provider.using_routes(routes): self.provider.require_tasks(workflow_tasks(config, state))
                        config.setdefault('model_route_history', []).append({'routes': config.get('model_routes'), 'changed_at': now()})
                        config['model_routes'] = routes
                unknown=db.execute("SELECT id FROM jobs WHERE run_id=? AND status='result_unknown'",(run_id,)).fetchone()
                require(not unknown or confirm_unknown,'UPSTREAM_RESULT_UNKNOWN','上次模型调用可能已生成或计费。请核查后明确允许再次调用。',409)
                if budget is not None:
                    config['budget'] = max(config.get('budget', 0), valid_budget(float(budget)))
                db.execute('UPDATE runs SET payload=? WHERE id=?',(dump(config),run_id))
                for task in db.execute("SELECT id,payload,error,phase,updated_at FROM jobs WHERE run_id=? AND status IN ('blocked','failed')", (run_id,)).fetchall():
                    error = json.loads(task['error']) if task['error'] else {}
                    payload = json.loads(task['payload'])
                    if not payload.get('failed_generation'):
                        checkpoint = legacy_writing_checkpoint(config,payload,error,task['phase'])
                        if checkpoint:
                            payload['failed_generation'] = checkpoint
                            db.execute('UPDATE jobs SET payload=? WHERE id=?', (dump(payload),task['id']))
                    if error.get('code') == 'OUTPUT_RETRY_EXHAUSTED':
                        payload['output_retry'] = dict(payload.get('output_retry',{}),count=0,status='ready')
                        db.execute('UPDATE jobs SET payload=? WHERE id=?', (dump(payload),task['id']))
                    checkpoint = legacy_repair_checkpoint(config, payload, error) if not payload.get('failed_repair') else None
                    if not checkpoint and not payload.get('failed_repair') and payload.get('draft_id'):
                        row = db.execute('SELECT * FROM drafts WHERE id=? AND project_id=? AND branch_id=?', (payload['draft_id'],project_id,branch_id)).fetchone()
                        if row:
                            draft = dict(json.loads(row['payload']),version=row['version'],base_commit=row['base_commit'],status=row['status'],updated_at=row['updated_at'])
                            checkpoint = legacy_automatic_repair_checkpoint(config,payload,error,draft,task['updated_at'])
                    if checkpoint:
                        payload['failed_repair'] = checkpoint
                        db.execute('UPDATE jobs SET payload=? WHERE id=?', (dump(payload), task['id']))
                    if error.get('code') in ('CHAPTER_TOO_SHORT', 'MODEL_REVIEW_FAILED'):
                        payload = json.loads(task['payload'])
                        payload['quality_round'] = 0
                        payload['automatic_quality_rounds'] = {'expansions': 0, 'repairs': 0}
                        db.execute('UPDATE jobs SET payload=? WHERE id=?', (dump(payload), task['id']))
                    if error.get('code')=='REVIEW_RETRY_EXHAUSTED':
                        payload=json.loads(task['payload'])
                        payload['review_retry']=dict(payload.get('review_retry',{}),count=0,status='ready')
                        db.execute('UPDATE jobs SET payload=? WHERE id=?',(dump(payload),task['id']))
                    if error.get('code')=='NETWORK_RETRY_EXHAUSTED':
                        payload=json.loads(task['payload'])
                        payload['network_retry']=dict(payload.get('network_retry',{}),count=0,status='ready')
                        db.execute('UPDATE jobs SET payload=? WHERE id=?',(dump(payload),task['id']))
                    if error.get('code')=='REPAIR_RETRY_EXHAUSTED':
                        payload['repair_retry']=dict(payload.get('repair_retry',{}),count=0,status='ready')
                        db.execute('UPDATE jobs SET payload=? WHERE id=?',(dump(payload),task['id']))
                db.execute("UPDATE runs SET status='running' WHERE id=?",(run_id,))
                db.execute("UPDATE jobs SET status='queued',error=NULL WHERE run_id=? AND status IN ('paused','failed','blocked','result_unknown','awaiting_accept')",(run_id,))
        self.wake.set()
        return {'status': 'running' if action=='resume' else 'paused' if action=='pause' else 'cancelled'}

    def reconcile_usage(self, project_id, branch_id, job_id, data):
        cost = float(data.get('confirmed_cost', -1))
        require(cost >= 0, 'INVALID_COST', '请填写核实后的非负计费金额。')
        reason = str(data.get('reason', '')).strip()
        require(bool(reason), 'MISSING_REASON', '请记录核查依据；不会直接查询供应商账单。')
        with self.store.transaction() as db:
            job = self.store.one(db, 'SELECT jobs.* FROM jobs JOIN runs ON jobs.run_id=runs.id WHERE jobs.id=? AND runs.project_id=? AND runs.branch_id=?', (job_id, project_id, branch_id))
            payload = json.loads(job['payload'])
            usage = payload.get('usage') or {'engine': 'api'}
            usage.update({'cost': cost, 'cost_basis': '作者核实的账单金额', 'reconciliation_reason': reason, 'reconciled_at': now()})
            for key in ('input_tokens', 'output_tokens'):
                if data.get(key) not in ('', None):
                    value = int(data[key])
                    require(value >= 0, 'INVALID_USAGE', 'Token 数不能为负数。')
                    usage[key] = value
            payload['usage'] = usage
            payload['reconciled_attempt_count'] = len(payload.get('attempts', []))
            payload['reconciled_usage'] = dict(usage)
            db.execute('UPDATE jobs SET payload=?,updated_at=? WHERE id=?', (dump(payload), now(), job_id))
        return {'usage': usage}

    def record_attempt(self, job_id, usage, status, output=None):
        with self.store.transaction() as db:
            row = self.store.one(db, 'SELECT payload FROM jobs WHERE id=?', (job_id,))
            payload = json.loads(row['payload'])
            attempts = payload.setdefault('attempts', [])
            attempts.append({'id': uid('attempt'), 'created_at': now(), 'status': status, 'usage': usage})
            aggregate = aggregate_usage(payload)
            payload['usage'] = aggregate
            if output is not None:
                payload['output'] = output
            db.execute('UPDATE jobs SET payload=?,updated_at=? WHERE id=?', (dump(payload), now(), job_id))
        return aggregate

    def draw(self, job_id, branch_id, base_commit):
        with self.store.transaction() as db:
            row=db.execute('SELECT payload FROM dice WHERE job_id=?',(job_id,)).fetchone()
            if row:
                saved = json.loads(row['payload'])
                require(saved['branch_id'] == branch_id and saved['base_commit'] == base_commit, 'PLAN_REVISION_CHANGED', '骰子对应的分支或基准已变化，请创建新任务；旧结果保持不变。', 409)
                return saved
            # All options preserve the fixed route/time/outcome; no time cost is invented.
            candidates=[{'id':'A','text':'按本章既定目标推进，让人物的行动获得具体结果','weight':5,'delay_days':0,'cost':'沿用本章已规划的后果'}, {'id':'B','text':'通过人物的自主选择呈现合作或分歧','weight':3,'delay_days':0,'cost':'依据既有关系安排后果'}, {'id':'C','text':'让本章行动结果带来新的机会或责任','weight':2,'delay_days':0,'cost':'从本章已发生的变化中产生，不额外增设障碍'}]
            seed=secrets.randbits(64)
            selected=random.Random(seed).choices(candidates,weights=[c['weight'] for c in candidates],k=1)[0]
            payload={'id':uid('draw'),'job_id':job_id,'branch_id':branch_id,'base_commit':base_commit,'candidate_version':1,'candidate_hash':digest(candidates),'candidates':candidates,'seed':str(seed),'algorithm':'python-random-weighted-v1','selected':selected,'created_at':now(),'note':'合法性仅覆盖本地预设的无行程变化候选；正式时间推进仍由最终正文与作者确认。'}
            db.execute('INSERT INTO dice VALUES(?,?,?)',(payload['id'],job_id,dump(payload)))
            return payload

    def save_payload(self, job_id, changes):
        with self.store.transaction() as db:
            row=self.store.one(db,'SELECT payload FROM jobs WHERE id=?',(job_id,))
            payload=json.loads(row['payload'])
            payload.update(changes)
            db.execute('UPDATE jobs SET payload=?,updated_at=? WHERE id=?',(dump(payload),now(),job_id))

    def boundary(self, run_id, job_id):
        with self.store.transaction() as db:
            run=self.store.one(db,'SELECT status FROM runs WHERE id=?',(run_id,))
            if run['status']!='running':
                status='cancelled' if run['status'] in ('cancelled','deleted') else 'paused'
                db.execute('UPDATE jobs SET status=?,updated_at=? WHERE id=?',(status,now(),job_id))
                return False
        return True

    def tick(self):
        self.store.process_outbox()
        with self.store.transaction() as db:
            for run in db.execute("SELECT * FROM runs WHERE status='running' ORDER BY created_at").fetchall():
                jobs=db.execute('SELECT * FROM jobs WHERE run_id=? ORDER BY seq',(run['id'],)).fetchall()
                if all(j['status']=='completed' for j in jobs):
                    if self.continue_queue(db,run,jobs):
                        jobs=db.execute('SELECT * FROM jobs WHERE run_id=? ORDER BY seq',(run['id'],)).fetchall()
                        # A full-book task may have advanced to the next volume.
                        run=self.store.one(db,'SELECT * FROM runs WHERE id=?',(run['id'],))
                    else:
                        db.execute("UPDATE runs SET status='completed' WHERE id=?",(run['id'],))
                        continue
                first=next((j for j in jobs if j['status']!='completed'),None)
                if first and first['status']=='queued':
                    changed=db.execute("UPDATE jobs SET status='preparing',phase='preparing',updated_at=? WHERE id=? AND status='queued'",(now(),first['id'])).rowcount
                    if changed:
                        selected=dict(first),dict(run)
                        break
            else:
                return False
        self.process(*selected)
        return True

    def process(self, job, run):
        config = json.loads(run['payload'])
        with self.provider.using_routes(config.get('model_routes'), config):
            self._process(job, run)

    def _process(self, job, run):
        jid,rid=job['id'],run['id']
        config=json.loads(run['payload'])
        pid,bid=run['project_id'],run['branch_id']
        try:
            payload=json.loads(job['payload'])
            if payload.get('volume_revision'):
                if not self.boundary(rid,jid):return
                if not self.revision_chapter(job,run,config):return
                with self.store.connect() as db:
                    payload=json.loads(self.store.one(db,'SELECT payload FROM jobs WHERE id=?',(jid,))['payload'])
            draft_id=payload.get('draft_id')
            if draft_id:
                draft=self.store.draft(pid,bid,draft_id)
                checkpoint=payload.get('failed_repair')
                if checkpoint:
                    repair_source = draft if checkpoint['draft_id']==draft['id'] else self.store.draft(pid,bid,checkpoint['draft_id'])
                    require(repair_source['version']==checkpoint['version'] and draft_signature(repair_source)==checkpoint['signature'],
                            'STALE_DRAFT','编辑稿在暂停期间已变化，旧修改结果已保留，请按当前稿件重新发起修改。',409)
                source_signature=config.get('source_signature') if config.get('operation')!='generate' else payload.get('source_signature')
                direct_edit_pending = config.get('operation') == 'rewrite' and config.get('delivery') == 'editor' and not payload.get('forced_rewrite_done')
                if source_signature and (not payload.get('source_checked') or direct_edit_pending):
                    require(draft_signature(draft) == source_signature, 'STALE_DRAFT', '章节已更新，请审核最新正文。', 409)
                    if direct_edit_pending and config.get('draft_version') is not None:
                        require(draft['version'] == config['draft_version'], 'STALE_DRAFT', '编辑稿已变化，请按当前稿件重新发起 AI 修改。', 409)
                    require(draft['base_commit'] == config['expected_head'], 'STALE_HEAD', '请刷新章节后继续。', 409)
                    self.save_payload(jid, {'source_checked': True, 'base_commit': draft['base_commit']})
                if config.get('operation')=='rewrite' and config.get('delivery') != 'editor':
                    proposal=self.store.create_rewrite_proposal(pid,bid,draft_id,jid)
                    draft_id=proposal['id']
                else:
                    with self.store.transaction() as db:
                        row = self.store.one(db, 'SELECT payload FROM drafts WHERE id=?', (draft_id,))
                        current = json.loads(row['payload'])
                        current['job_id'] = jid
                        db.execute('UPDATE drafts SET payload=? WHERE id=?', (dump(current), draft_id))
            else:
                self.event(jid,'preparing','冻结正式版本与人物认知视图。')
                if not self.boundary(rid,jid): return
                snap=self.store.snapshot(pid,bid)
                base=snap['branch']['head']
                if job['seq']==1 and not config.get('initial_draft_id'):
                    require((payload.get('plan_committed_head') or config['expected_head'])==base,'STALE_HEAD','任务开始前正式版本已经变化，请修复计划后创建新任务。',409)
                if not payload.get('chapter'):
                    with self.store.connect() as db:
                        chapter=self.activity_chapter(db,snap['state'],config,payload,job['seq'],pid,bid,job_id=jid)
                    self.save_payload(jid,{'chapter':chapter})
                    payload['chapter']=chapter
                context,selected_plan_id=self.select_chapter_plan(job,run,config,snap,payload)
                if context is None:return
                base=context['base_commit']
                snap=self.store.snapshot(pid,bid)
                require(snap['branch']['head']==base,'STALE_HEAD','规划后资料已有更新，规划已保留，请刷新后继续。',409)
                self.save_payload(jid,{'chapter':{'seq':context['next_chapter_seq'],'title':context['plan'].get('title',''),'volume_id':context['plan']['volume_id'],'target_chars':context['plan'].get('target_chars') or snap['state']['contract']['chapter_target']}})
                check=timeline_validate(snap['state'])
                volume_id=context['plan'].get('volume_id')
                blocked=[r for r in check['results'] if r['status']=='blocked' and next((m.get('volume_id') for m in snap['state']['milestones'] if m['id']==r['id']),None)==volume_id]
                require(not blocked,'LOCKED_CONSTRAINT_UNSATISFIABLE','当前卷存在不可满足的时间锁定条件。',409,details=blocked)
                self.event(jid,'planning','组装原文证据，保存候选表与稳定骰子结果。')
                draw=self.draw(jid,bid,base) if config.get('use_dice',True) else None
                self.save_payload(jid,{'context_manifest':context['manifest'],'planning_context':context['story_planning'],'memory_retrieval':context['memory_retrieval'],'base_commit':base,'engine':config['engine'],'prompt_version':PROMPT_VERSION,'prompt_hash':digest(self.provider.system_prompt(context,'writing')),'selected_plan_id':selected_plan_id})
                if not self.boundary(rid,jid): return
                if payload.get('output'):
                    require(payload.get('base_commit') == base, 'PLAN_REVISION_CHANGED', '已保存的模型响应属于旧基准，保留该响应并新建任务。', 409)
                    output, usage = payload['output'], payload['usage']
                    self.event(jid, 'writing', '复用已保存的生成响应，不重复调用模型。')
                else:
                    self.event(jid,'writing','正在写作本章。' if config['engine']=='api' else '载入离线示例。')
                    result=self.output_request(job,run,config,'writing',{'context':context,'locked_draw':draw},lambda:self.provider.generate(context,draw),
                        retry_call=lambda feedback:self.provider.generate(context,draw,retry_feedback=feedback)) if config['engine']=='api' else offline_demo(context,draw)
                    if result is None:return
                    output,usage=result
                    if config['engine'] != 'api':usage = self.record_attempt(jid, usage, 'succeeded', output)
                    # Save provider output before validation so a failed review never loses a paid response.
                    self.save_payload(jid,{'output':output,'usage':usage})
                self.save_payload(jid, {'active_call': None})
                draft=self.store.create_draft(pid,bid,{'plan_id':selected_plan_id,'expected_head':base,'generation':True,'reserved_seq':context['next_chapter_seq'],'job_id':jid,**{k:v for k,v in context['plan'].items() if k in ('title','volume_id','unit_id','pov','world_start','world_end','goal','scenes','target_chars')}})
                with self.store.transaction() as db:
                    row=self.store.one(db,'SELECT payload,version,status FROM drafts WHERE id=?',(draft['id'],))
                    dp=json.loads(row['payload'])
                    # A newly returned chapter remains available as an unpublished
                    # draft after cancellation; never overwrite an existing edit.
                    require(row['status']=='draft' and row['version']==draft['version'] and not dp.get('text','').strip(),'STALE_DRAFT','原草稿已更新，模型响应已保留，请打开原稿处理。',409)
                    if draft.get('reused'):
                        self.store._check_job_write(db,pid,bid,jid)
                        dp.update({k:v for k,v in context['plan'].items() if k in ('volume_id','unit_id','pov','world_start','world_end','goal','scenes','target_chars')})
                    dp.update({'title':output['title'],'text':output['text'],'changes':[dict(c,id=uid('change')) for c in output.get('changes',[])],'job_id':jid,'context_manifest':context['manifest'],'planning_context':context['story_planning'],'memory_retrieval':context['memory_retrieval'],'usage':usage,'demo_note':output.get('demo_note'),'engine':config['engine'],'plan_id':selected_plan_id,'volume_ending':context['plan'].get('volume_ending',False),'volume_progress':context.get('volume_progress')})
                    dp['story_summary'] = output.get('story_summary', '')
                    db.execute('UPDATE drafts SET payload=?,base_commit=?,version=version+1,updated_at=? WHERE id=?',(dump(dp),base,now(),draft['id']))
                    task=json.loads(self.store.one(db,'SELECT payload FROM jobs WHERE id=?',(jid,))['payload'])
                    task['draft_id']=draft['id']
                    db.execute('UPDATE jobs SET payload=?,updated_at=? WHERE id=?',(dump(task),now(),jid))
                draft_id=draft['id']
            if not self.boundary(rid,jid): return
            draft = self.finish_quality(job, run, config, draft_id)
            if draft is None:
                return
            if not self.boundary(rid,jid): return
            if config.get('operation')=='rewrite':
                if config.get('delivery') == 'editor':
                    self.event(jid, 'completed', '修改已写入当前编辑稿。可再次审核、继续修改或直接保存正文。')
                    return
                self.event(jid,'awaiting_accept','候选修订已完成审核，原稿保持不变，请对照后决定是否采用。')
                return
            if config.get('operation')=='review':
                self.event(jid,'completed','审核意见已保存，原文保持不变。')
                return
            hard=[i for i in draft['review']['issues'] if i['severity']=='must_fix']
            require(not hard,'HARD_ISSUES','草稿仍有明确硬约束问题，已保留供修改。',409,details=hard)
            if config['mode']=='automatic':
                self.event(jid,'committing','短事务提交正文；未核实的候选事实不自动确认。')
                self.store.accept_draft(pid,bid,draft_id,{'expected_head':draft['base_commit'],'version':draft['version'],'confirm_changes':[], 'automatic':True, 'confirm_impact': True})
                self.event(jid,'completed','正式采纳完成，候选事实仍待作者核验。')
            elif config.get('operation') == 'review':
                self.event(jid, 'completed', '本章审核完成。')
            else:
                self.event(jid,'awaiting_accept','章节已完成审核，等待保存正文。')
        except AppError as error:
            if isinstance(error.details, dict) and error.details.get('usage'):
                self.record_attempt(jid, error.details['usage'], 'failed')
                if isinstance(error.details.get('response'),dict):
                    self.save_payload(jid, {'failed_output': error.details['response'], 'failed_repair': error.details.get('repair_checkpoint')})
                error.details = {k:error.details[k] for k in ('transport','connection') if k in error.details} | {'provider_response_id': error.details['usage'].get('provider_response_id')}
            elif config['engine'] == 'api' and error.code in ('UPSTREAM_RESULT_UNKNOWN', 'UPSTREAM_ERROR', 'INVALID_MODEL_OUTPUT'):
                transport=error.details.get('transport') if isinstance(error.details,dict) else None
                with self.store.connect() as db:
                    checkpoint=json.loads(self.store.one(db,'SELECT payload FROM jobs WHERE id=?',(jid,))['payload']).get('active_call') or {}
                connection=(error.details.get('connection') or {}) if isinstance(error.details,dict) else {}
                unknown={**checkpoint.get('connection',{}),**connection,'engine': 'api', 'input_tokens': None, 'output_tokens': None, 'cost': None, 'cost_basis': '调用失败或结果未知，不能按零计费'}
                unknown.update({key:checkpoint[key] for key in ('reserved_cost','price_snapshot','requested_max_tokens','request_timeout_seconds') if key in checkpoint})
                if transport:unknown.update(task=transport.get('task'),transport_error=transport)
                self.record_attempt(jid, unknown, 'unknown')
            self.save_payload(jid, {'active_call': None})
            status='result_unknown' if error.code=='UPSTREAM_RESULT_UNKNOWN' else 'blocked' if error.status==409 else 'failed'
            with self.store.transaction() as db:
                current_run = self.store.one(db, 'SELECT status FROM runs WHERE id=?', (rid,))
                if current_run['status'] in ('cancelled','deleted'):
                    status = 'cancelled'
                db.execute('UPDATE jobs SET status=?,error=?,updated_at=? WHERE id=?',(status,dump(error.as_dict()),now(),jid))
                db.execute("UPDATE runs SET status='paused' WHERE id=? AND status NOT IN ('cancelled','deleted')",(rid,))
                db.execute('INSERT INTO job_events(job_id,phase,message,created_at) VALUES(?,?,?,?)',(jid,status,error.message,now()))
        except Exception:
            with self.store.transaction() as db:
                error={'code':'INTERNAL_JOB_ERROR','message':'任务内部错误。已保留检查点，请查看本地测试与日志。','retryable':True}
                row=self.store.one(db,'SELECT status FROM runs WHERE id=?',(rid,))
                db.execute('UPDATE jobs SET status=?,error=?,updated_at=? WHERE id=?',('cancelled' if row['status'] in ('deleted','cancelled') else 'failed',dump(error),now(),jid))
                db.execute("UPDATE runs SET status='paused' WHERE id=? AND status NOT IN ('cancelled','deleted')",(rid,))
            import traceback
            traceback.print_exc()

    def loop(self):
        while not self.stop.is_set():
            try:
                worked=self.tick()
            except Exception:
                import traceback
                traceback.print_exc()
                worked=False
            if not worked:
                self.wake.wait(1)
                self.wake.clear()

    def _budget_check(self, run, config, payload, system=None, task='writing'):
        self.reprice_run(run['id'])
        self.provider.config(task)
        reservation = self.provider.estimate(payload, system=system, task=task)
        require(reservation is not None, 'UNKNOWN_PRICING', '请补充模型单价后继续。', 409)
        with self.store.connect() as db:
            usage = [json.loads(j['payload']).get('usage', {}) for j in db.execute('SELECT payload FROM jobs WHERE run_id=?', (run['id'],))]
        unknown_message = '服务商未返回完整用量，请核对本次账单后继续。'
        require(not any(u and u.get('cost') is None for u in usage), 'UNKNOWN_COST', unknown_message, 409)
        spent = sum(float(u.get('cost') or 0) for u in usage)
        refresh_budget(self.store, 'run', run['id'], config)
        require(spent + reservation <= float(config.get('budget', 0)), 'BUDGET_LIMIT_REACHED', '本批预算不足，请增加预算后继续。', 409)
        return reservation

    def _quality_call(self, job, run, config, stage, payload, call,retry_call=None,review_source=None):
        if not self.boundary(run['id'], job['id']):
            return None
        # Reuse a paid response saved before an interruption, only for identical inputs.
        stable = copy.deepcopy(payload)
        if 'draft' in stable:
            stable['draft'] = {'signature': draft_signature(stable['draft'])}
        if isinstance(stable.get('feedback'), dict) and isinstance(stable['feedback'].get('issues'), list):
            stable['feedback']['issues'] = [
                {**{k: item.get(k) for k in ('category', 'severity', 'explanation')},
                 'quotes': [span.get('quote') for span in item.get('source_spans', [])],
                 'suggested_text': item.get('extensions', {}).get('suggested_text')}
                for item in stable['feedback']['issues']
            ]
        with self.store.connect() as db:
            saved = json.loads(self.store.one(db, 'SELECT payload FROM jobs WHERE id=?', (job['id'],))['payload'])
        task='model_review' if stage=='reviewing' else 'rewriting'
        identity = (config.get('model_routes') or {}).get(task)
        identity = {k:v for k,v in identity.items() if k != 'profile_name'} if identity else None
        review_contract = self.provider.review_contract(payload.get('context',{})) if stage == 'reviewing' else None
        hash_for = lambda route:digest({'stage': stage, 'round': saved.get('quality_round', 0), 'payload': stable,'prompt_hash':digest(self.provider.request_prompt(payload,task)), **({'review_contract':review_contract} if review_contract else {}), **({'model_connection':route} if route else {})})
        input_hash = hash_for(identity)
        previous_hashes = [hash_for(route) for route in previous_task_routes(config,task)]
        match = next((entry for entry in reversed(saved.get('quality_history', [])) if entry.get('input_hash') == input_hash), None)
        if match:
            return match['output'], saved.get('usage', {})
        if stage=='reviewing':return self.review_request(job,run,config,payload,input_hash,call,retry_call,review_source)
        if payload.get('feedback',{}).get('repair_targets'):
            return self.repair_request(job,run,config,payload,input_hash,call,retry_call,saved,previous_hashes)
        return self.output_request(job,run,config,stage,payload,call,retry_call,input_hash,previous_hashes)

    def finish_quality(self, job, run, config, draft_id):
        pid, bid, jid = run['project_id'], run['branch_id'], job['id']
        snapshot = self.store.snapshot(pid, bid)
        draft = self.store.draft(pid, bid, draft_id)
        require(draft['status'] in ('draft','rewrite_proposal'), 'DRAFT_CLOSED', '章节已移出编辑区。', 409)
        require(draft['base_commit'] == snapshot['branch']['head'], 'STALE_HEAD', '作品已更新，请刷新章节后继续审核。', 409)
        policy = chapter_quality(snapshot['state'], draft)
        targeted = config.get('rewrite_mode') == 'issues'
        auto_quality = config.get('operation', 'generate') == 'generate'
        direct_edit = config.get('operation') == 'rewrite' and config.get('delivery') == 'editor'
        if config.get('engine') != 'api' or (auto_quality and not config.get('revise_existing') and not policy['enforce_length'] and not policy['require_model_review']):
            self.event(jid, 'reviewing', '检查章节字数、语言规则和时间安排。')
            return self.store.review_draft(pid, bid, draft_id)
        overrides = {k: draft.get(k) for k in ('title', 'goal', 'volume_id', 'unit_id', 'pov', 'world_start', 'world_end', 'target_chars', 'scenes', 'volume_ending', 'chapter_id', 'seq')}
        context = self.store.context(pid, bid, draft.get('plan_id'), overrides)
        context['volume_progress']=draft.get('volume_progress')
        context['batch_instruction'] = config.get('plan_overrides', {}).get('goal', '')
        if config.get('operation') == 'rewrite' and config.get('rewrite_note'):
            context['author_revision_instruction'] = config['rewrite_note']
        with self.store.connect() as db:
            row = self.store.one(db, 'SELECT payload FROM jobs WHERE id=?', (jid,))
            progress = json.loads(row['payload'])
            dice_row = db.execute('SELECT payload FROM dice WHERE job_id=?', (jid,)).fetchone()
            draw = json.loads(dice_row['payload']) if dice_row else None
        context['revision_task']=progress.get('revision_scope') or revision_scope(draft)
        if progress.get('volume_revision'):
            context['structural_revision']={'instruction':config['rewrite_note'], 'chapter_seq':draft['seq']}
            context['author_revision_instruction']=config['rewrite_note']
        if targeted:
            context['repair_targets'] = config['repair_targets'] if direct_edit else draft.get('repair_targets', config['repair_targets'])
        if config.get('operation') == 'review' and config.get('rewrite_note'):
            context['author_review_instruction'] = config['rewrite_note']
        self.save_payload(jid, {'context_manifest': context['manifest'], 'planning_context': context.get('story_planning'), 'memory_retrieval': context.get('memory_retrieval')})
        if not progress.get('revision_scope'):self.save_payload(jid,{'revision_scope':context['revision_task']})
        rounds = int(progress.get('quality_round', 0))
        auto_rounds = automatic_rounds(progress, draft, policy['target_chars'])
        limits = config.get('quality_limits') or {'expansions': policy['max_rewrites'], 'repairs': policy['max_rewrites']}
        force_rewrite = (config.get('operation') == 'rewrite' or progress.get('volume_revision')) and not progress.get('forced_rewrite_done')
        while True:
            if not self.boundary(run['id'], jid):
                return None
            draft = self.store.draft(pid, bid, draft_id)
            require(draft['status'] in ('draft','rewrite_proposal'), 'DRAFT_CLOSED', '章节已移出编辑区。', 409)
            policy = chapter_quality(snapshot['state'], draft)
            if auto_quality or not targeted:
                if draft.get('repair_targets'):
                    context['repair_targets'] = draft['repair_targets']
                else:
                    context.pop('repair_targets', None)
            if force_rewrite:
                self.event(jid, 'rewriting', '按审核清单定点修改，保留其余正文。' if targeted else '按本章目标生成候选修订。')
                feedback={'instruction':config.get('rewrite_note') or '仅修订当前章的表达，保留原章标题、主要事件和场景起止，不续写下一章。','priority':'language_first'}
                report=draft.get('review')
                if report:
                    involved={key for item in report.get('issues',[]) for key in item.get('rule_ids',[])}
                    feedback.update({'summary':report.get('model_summary',''),'issues':report.get('issues',[]),'layers':report.get('layers',[]),'language_rules':[rule for rule in snapshot['state'].get('style_rules',[]) if rule['id'] in involved]})
                if targeted:
                    feedback['repair_targets'] = context['repair_targets']
                    if direct_edit:
                        feedback['issues'] = [i for i in feedback.get('issues', []) if i['issue_id'] in config.get('issue_ids', [])]
                call = lambda: (self.provider.repair if targeted else self.provider.rewrite)(context, draw, draft, feedback, policy['target_chars'])
                retry_call = (lambda failure:self.provider.repair(context,draw,draft,{**feedback,'repair_retry_feedback':failure},policy['target_chars'])) if targeted else (lambda failure:self.provider.rewrite(context,draw,draft,feedback,policy['target_chars'],retry_feedback=failure))
                result = self._quality_call(job, run, config, 'rewriting', {'context': context, 'draft': draft, 'feedback': feedback}, call, retry_call=retry_call)
                if result is None:
                    return None
                if not self.boundary(run['id'], jid):
                    return None
                draft = self.store.save_generated_output(pid, bid, draft_id, result[0], draft['version'], jid, {'forced_rewrite_done': True})
                force_rewrite = False
                policy = chapter_quality(snapshot['state'], draft)
            if direct_edit:
                self.save_payload(jid, {'edit_complete': True, 'final_chars': count_chars(draft['text']),
                                       'selected_issue_ids': config.get('issue_ids', []), 'rewrite_note': config.get('rewrite_note', '')})
                return draft
            self.event(jid, 'reviewing', '本章 %s / %s 字，正在分层审校：先语言表达，再人物场景、事实衔接。' % (policy['chars'], policy['target_chars']))
            previous = draft.get('model_review')
            valid_review = previous and previous.get('signature') == draft_signature(draft) and previous.get('base_commit') == draft['base_commit'] and previous.get('review_version') == REVIEW_VERSION and previous.get('requirements_current') is not False
            explicit_review = config.get('operation') == 'review' and not progress.get('review_only')
            if (targeted or policy['require_model_review'] or config.get('operation') in ('review', 'rewrite')) and (not valid_review or explicit_review):
                result = self._quality_call(job, run, config, 'reviewing', {'context': context, 'title': draft['title'], 'text': draft['text'], 'minimum_chars': policy['target_chars']}, lambda: self.provider.review(context, draft, policy['target_chars']),retry_call=lambda feedback:self.provider.review(context,draft,policy['target_chars'],retry_feedback=feedback),review_source={'draft_id':draft_id,'signature':draft_signature(draft),'base_commit':draft['base_commit']})
                if result is None:
                    return None
                if not self.boundary(run['id'], jid):
                    return None
                draft = self.store.save_model_review(pid, bid, draft_id, result[0], draft['version'], draft['base_commit'], result[1].get('model') or self.provider.config('model_review')['model'], REVIEW_VERSION)
            else:
                draft = self.store.review_draft(pid, bid, draft_id)
            report = draft['review']
            hard = [i for i in report['issues'] if i['severity'] == 'must_fix']
            needs_rewrite = bool(policy['enforce_length'] and policy['remaining_chars']) or bool(policy['require_model_review'] and not report.get('model_passed')) or bool(hard)
            if auto_quality and remaining_targets(draft):
                needs_rewrite = True
            if targeted:
                pending = remaining_targets(draft)
                # Verify the selected issues explicitly. An unrelated optional finding does not reopen them.
                needs_rewrite = bool(pending) or bool(hard) or bool(policy['enforce_length'] and policy['remaining_chars'])
                self.save_payload(jid, {'repair_checks': draft.get('model_review', {}).get('repair_checks', []), 'remaining_issues': len(pending)})
            if config.get('operation')=='review':
                self.save_payload(jid,{'review_only':True,'quality_complete':not needs_rewrite,'model_review':draft.get('model_review'),'final_chars':count_chars(draft['text']),'target_chars':policy['target_chars']})
                return draft
            if not needs_rewrite:
                self.save_payload(jid, {'quality_complete': True, 'final_chars': count_chars(draft['text']), 'target_chars': policy['target_chars'], 'model_review': draft.get('model_review')})
                return draft
            if auto_quality:
                expansion = bool(policy['enforce_length'] and policy['remaining_chars'])
                kind = 'expansions' if expansion else 'repairs'
                targets = mandatory_targets(draft)
                if auto_rounds[kind] >= limits[kind]:
                    message = ('本轮已补字数 %s / %s 次，仍差 %s 字。' % (auto_rounds[kind], limits[kind], policy['remaining_chars']) if expansion
                               else '本轮已按问题修改 %s / %s 次，仍有 %s 项必改问题。' % (auto_rounds[kind], limits[kind], len(targets)))
                    message += '正文和审核意见已保存；恢复任务可调整次数后继续。'
                    raise AppError('CHAPTER_TOO_SHORT' if expansion else 'MODEL_REVIEW_FAILED', message, 409,
                                   details={'draft_id': draft_id, 'chars': policy['chars'], 'target_chars': policy['target_chars'],
                                            'automatic_quality_rounds': auto_rounds, 'quality_limits': limits,
                                            'remaining_issues': len(targets), 'remaining_chars': policy['remaining_chars']})
                require(expansion or targets, 'MODEL_REVIEW_FAILED', '审核未通过但没有可定位的必改项，已保存正文，请重新审核。', 409)
                feedback = {'word_count': policy, 'summary': report.get('model_summary', ''), 'priority': 'language_first',
                            'issues': hard, 'layers': report.get('layers', [])}
                involved = {key for item in targets for key in item.get('rule_ids', [])}
                feedback['language_rules'] = [rule for rule in snapshot['state'].get('style_rules', []) if rule['id'] in involved]
                if expansion:
                    feedback['instruction'] = '仅补足本章缺少的必要行动与场景，保留已通过的内容；同时修正明确必改项。'
                else:
                    feedback['repair_targets'] = targets
                label = '补足字数' if expansion else '按问题定点修改'
                self.event(jid, 'rewriting', '第 %s / %s 次%s%s。' % (auto_rounds[kind] + 1, limits[kind], label,
                           '：处理 %s 项必改意见，保留其余正文' % len(targets) if not expansion else ''))
                call = lambda: (self.provider.rewrite if expansion else self.provider.repair)(context, draw, draft, feedback, policy['target_chars'])
                retry_call = (lambda failure:self.provider.repair(context,draw,draft,{**feedback,'repair_retry_feedback':failure},policy['target_chars'])) if not expansion else (lambda failure:self.provider.rewrite(context,draw,draft,feedback,policy['target_chars'],retry_feedback=failure))
                result = self._quality_call(job, run, config, 'rewriting', {'context': context, 'draft': draft, 'feedback': feedback, 'quality_kind': kind}, call, retry_call=retry_call)
                if result is None or not self.boundary(run['id'], jid):
                    return None
                auto_rounds[kind] += 1
                rounds += 1
                draft = self.store.save_generated_output(pid, bid, draft_id, result[0], draft['version'], jid,
                    {'quality_round': rounds, 'automatic_quality_rounds': auto_rounds, 'final_chars': count_chars(result[0]['text']), 'target_chars': policy['target_chars']},
                    verification_targets=[] if expansion else targets)
                continue
            if rounds >= policy['max_rewrites']:
                code = 'REPAIR_INCOMPLETE' if targeted else 'CHAPTER_TOO_SHORT' if policy['remaining_chars'] else 'MODEL_REVIEW_FAILED'
                message = '已重写 %s 次，本章还差 %s 字。可继续重写或调整目标。' % (rounds, policy['remaining_chars']) if policy['remaining_chars'] else '审核意见已保存，请查看问题或继续重写。'
                if targeted:
                    message = '候选已保留：仍有 %s 项原问题待解决。请在候选对照中继续修改。' % len(pending)
                raise AppError(code, message, 409, details={'draft_id': draft_id, 'chars': count_chars(draft['text']), 'target_chars': policy['target_chars']})
            feedback = {'word_count': policy, 'summary': report.get('model_summary', ''), 'priority':'language_first','layers':report.get('layers',[]), 'issues': report['issues']}
            involved={key for item in report['issues'] for key in item.get('rule_ids',[])}
            feedback['language_rules']=[rule for rule in snapshot['state'].get('style_rules',[]) if rule['id'] in involved]
            if targeted:
                feedback['repair_targets'] = pending
                # Newly introduced mandatory problems must also be repaired in the same candidate.
                known = {i['issue_id'] for i in pending}
                feedback['repair_targets'] += [i for i in hard if i['issue_id'] not in known]
                require(feedback['repair_targets'], 'REPAIR_INCOMPLETE', '原问题已解决；当前字数或其他问题请在候选对照中处理。', 409)
            self.event(jid, 'rewriting', '第 %s 次重写：补足场景并处理审核意见。' % (rounds + 1))
            call = lambda: (self.provider.repair if targeted else self.provider.rewrite)(context, draw, draft, feedback, policy['target_chars'])
            retry_call = (lambda failure:self.provider.repair(context,draw,draft,{**feedback,'repair_retry_feedback':failure},policy['target_chars'])) if targeted else (lambda failure:self.provider.rewrite(context,draw,draft,feedback,policy['target_chars'],retry_feedback=failure))
            result = self._quality_call(job, run, config, 'rewriting', {'context': context, 'draft': draft, 'feedback': feedback}, call, retry_call=retry_call)
            if result is None:
                return None
            if not self.boundary(run['id'], jid):
                return None
            rounds += 1
            draft = self.store.save_generated_output(pid, bid, draft_id, result[0], draft['version'], jid, {'quality_round': rounds, 'final_chars': count_chars(result[0]['text']), 'target_chars': policy['target_chars']})
