"""Validate and restore a paid review without another model call or a rewrite."""
import json
from .logic import require, digest, dump, now
from .chapters import revision_scope
from .quality import draft_signature


def recover_saved_review(worker, project_id, branch_id, job_id):
    store, provider = worker.store, worker.provider
    with store.connect() as db:
        row = store.one(db, 'SELECT jobs.*,runs.payload AS config,runs.status AS run_status FROM jobs JOIN runs ON jobs.run_id=runs.id WHERE jobs.id=? AND runs.project_id=? AND runs.branch_id=?', (job_id,project_id,branch_id))
    payload, config = json.loads(row['payload']), json.loads(row['config'])
    error = json.loads(row['error']) if row['error'] else {}
    legacy = error.get('code')=='INVALID_MODEL_OUTPUT' and any(marker in error.get('message','') for marker in ('明确类别','JSON','结论','语言规则','变化格式','状态变化'))
    exhausted = error.get('code')=='REVIEW_RETRY_EXHAUSTED'
    require(row['run_status']=='paused' and row['phase']=='reviewing' and not payload.get('active_call') and (legacy or exhausted),
            'REVIEW_NOT_RECOVERABLE', '这条任务没有已停止且可恢复的审核报告。',409)
    response = payload.get('failed_output') or {}
    receipt = None
    if exhausted:
        failures = payload.get('review_failures') or []
        receipt = failures[-1] if failures else {}
        require(receipt.get('input_hash') and receipt['input_hash']==payload.get('review_retry',{}).get('input_hash')
                and receipt.get('response')==response, 'REVIEW_NOT_RECOVERABLE', '审核重试记录与最后响应不匹配。',409)
    response_id = (receipt.get('usage') or {}).get('provider_response_id') if receipt is not None else (error.get('details') or {}).get('provider_response_id')
    require(response.get('id') and response.get('id')==response_id, 'REVIEW_NOT_RECOVERABLE','审核响应不匹配。',409)
    draft = store.draft(project_id,branch_id,payload['draft_id'])
    request = receipt if receipt is not None else (payload.get('review_retry') or {})
    checkpoint = request.get('source')
    if checkpoint:
        require(checkpoint.get('draft_id')==draft['id'] and checkpoint.get('signature')==draft_signature(draft),
                'STALE_DRAFT','章节正文、视角或审核目标已修改，旧报告保留，请审核当前稿件。',409)
        require(checkpoint.get('base_commit')==draft['base_commit'],'STALE_HEAD','审核对应的作品版本已变化。',409)
    source = next((h['output'] for h in reversed(payload.get('quality_history',[])) if h['stage']=='rewriting'), payload.get('output') or {})
    require(draft['text']==source.get('text') and draft['title']==source.get('title'), 'STALE_DRAFT','正文已修改，旧报告保留，请审核当前稿件。',409)
    scope, current_scope = payload.get('revision_scope'), revision_scope(draft)
    require(scope and all(current_scope[k]==scope.get(k) for k in ('chapter_id','chapter_seq','title','world_start','world_end','scenes')),
            'STALE_DRAFT','章节身份、时间或场景已修改，请审核当前稿件。',409)
    require(draft['base_commit']==payload.get('base_commit'), 'STALE_HEAD','审核对应的作品版本已变化。',409)
    context = store.context(project_id,branch_id,draft.get('plan_id'), {k:draft.get(k) for k in ('title','goal','seq','chapter_id','pov','volume_id','unit_id','world_start','world_end','scenes')})
    require(context['base_commit']==draft['base_commit'],'STALE_HEAD','作品已更新，请审核当前稿件。',409)
    if draft.get('repair_targets'):context['repair_targets']=draft['repair_targets']
    output,repairs = provider.response_object(response,'model_review',with_repairs=True)
    provider.validate_review(output,context,draft)
    model = ((receipt or {}).get('usage') or {}).get('model') or (config.get('model_routes',{}).get('model_review') or {}).get('model') or config.get('provider_model','')
    recorded_contract = request.get('review_contract') or {}
    current_contract = provider.review_contract(context)
    matches_current = recorded_contract == current_contract
    version = recorded_contract.get('version') or 'reviewer.legacy-unverified'
    if not matches_current and version == current_contract['version']:
        version += '-previous-prompt'
    updated = store.save_model_review(project_id,branch_id,draft['id'],output,draft['version'],draft['base_commit'],model,version,requirements_current=matches_current)
    with store.transaction() as db:
        current=store.one(db,'SELECT jobs.payload,runs.status FROM jobs JOIN runs ON jobs.run_id=runs.id WHERE jobs.id=?',(job_id,))
        require(current['status']=='paused','RUN_NOT_ACTIVE','任务状态已有变化，报告已保留。',409)
        saved=json.loads(current['payload']);saved['recovered_review']={'response_id':response.get('id'),'created_at':now(),'draft_hash':digest(draft['text']),'review_contract':recorded_contract,'matches_current_requirements':matches_current,'format_repairs':repairs,'consistency_adjustments':output.get('consistency_adjustments',[]),'category_adjustments':output.get('category_adjustments',[]),'rule_reference_adjustments':output.get('rule_reference_adjustments',[]),'change_adjustments':output.get('change_adjustments',[])}
        notice={'code':'MODEL_REVIEW_FAILED','message':'审核意见已恢复，可在审校中心查看并选择修改；正文保持原样。','retryable':True}
        db.execute("UPDATE jobs SET payload=?,status='blocked',error=?,updated_at=? WHERE id=?",(dump(saved),dump(notice),now(),job_id))
        db.execute('INSERT INTO job_events(job_id,phase,message,created_at) VALUES(?,?,?,?)',(job_id,'reviewing','已恢复原模型返回的审核意见，没有重新调用模型或改写正文。',now()))
    return updated


recover_category_report = recover_saved_review
