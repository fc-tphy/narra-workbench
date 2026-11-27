"""Read-only writing activity summaries for the manuscript workspace."""
import json
from .logic import count_chars

ACTIVE_PHASES = ('preparing','planning','writing','rewriting','reviewing','committing')


class ActivityMixin:
    def activity_chapter(self, db, state, config, payload, job_seq, project_id, branch_id, pending_offset=0,job_id=None):
        info=dict(payload.get('chapter') or {})
        draft=None
        if payload.get('draft_id'):
            row=db.execute('SELECT payload,status FROM drafts WHERE id=? AND project_id=? AND branch_id=?',(payload['draft_id'],project_id,branch_id)).fetchone()
            if row:
                draft=json.loads(row['payload'])
                draft=self.store.project_draft(db,state,project_id,branch_id,draft)
                formal=next((c for c in state['chapters'] if c['id']==draft['chapter_id']),None)
                visible=row['status']=='draft' or (row['status']=='accepted' and formal)
                info.update({'seq':formal['seq'] if formal else draft.get('seq'),'title':draft.get('title'),'volume_id':draft.get('volume_id'),'target_chars':draft.get('target_chars') or state['contract']['chapter_target'],'chars':count_chars(draft.get('text','')),'draft_id':payload['draft_id'] if visible else None,'draft_status':row['status'],'chapter_id':draft['chapter_id']})
                info.update({k:draft.get(k) for k in ('chapter_group_id','draft_variant_count','draft_variant_index','formal_chapter_id')})
                if payload.get('proposal_id'):
                    candidate=db.execute('SELECT payload FROM drafts WHERE id=? AND project_id=? AND branch_id=?',(payload['proposal_id'],project_id,branch_id)).fetchone()
                    proposed=json.loads(candidate['payload']) if candidate else {}
                    if proposed.get('proposal_generated'):
                        info['source_chars']=info['chars']
                        info['chars']=count_chars(proposed.get('text',''))
        if not draft:
            plan=payload.get('generated_plan') or next((p for p in state['plans'] if p['id']==(payload.get('selected_plan_id') or (config.get('plan_id') if job_seq==1 else None))),{})
            overrides=config.get('plan_overrides') or {}
            next_seq=self.store.generation_seq(db,state,project_id,branch_id,payload.get('selected_plan_id') or config.get('plan_id'),config.get('volume_id') or plan.get('volume_id') or overrides.get('volume_id') or state['volumes'][0]['id'],job_id)
            info.setdefault('seq',max(next_seq,max([c['seq'] for c in state['chapters']]+[0])+1+pending_offset))
            info.setdefault('title',plan.get('title',''))
            info.setdefault('volume_id',config.get('volume_id') or plan.get('volume_id') or overrides.get('volume_id') or state['volumes'][0]['id'])
            info.setdefault('target_chars',overrides.get('target_chars') or plan.get('target_chars') or state['contract']['chapter_target'])
            output=payload.get('output') or {}
            if output.get('title'):info['title']=output['title']
            info['chars']=count_chars(output['text']) if isinstance(output.get('text'),str) else payload.get('final_chars')
            info.setdefault('draft_id',None)
        volume=next((v for v in state['volumes'] if v['id']==info.get('volume_id')),None)
        info['volume_title']=volume['title'] if volume else ''
        info['volume_seq']=volume['seq'] if volume else None
        return info

    def activity(self, project_id, branch_id):
        with self.store.connect() as db:
            branch,state=self.store.read_state(db,project_id,branch_id)
            pending=db.execute("SELECT * FROM runs WHERE project_id=? AND branch_id=? AND status IN ('running','paused') ORDER BY created_at DESC",(project_id,branch_id)).fetchall()
            recent=db.execute("SELECT * FROM runs WHERE project_id=? AND branch_id=? AND status IN ('completed','cancelled') ORDER BY created_at DESC LIMIT 1",(project_id,branch_id)).fetchone()
            summaries=[]
            for row in [*pending,*([recent] if recent else [])]:
                config=json.loads(row['payload'])
                job=db.execute("SELECT * FROM jobs WHERE run_id=? AND status NOT IN ('completed','cancelled') ORDER BY seq LIMIT 1",(row['id'],)).fetchone()
                if not job:job=db.execute('SELECT * FROM jobs WHERE run_id=? ORDER BY seq DESC LIMIT 1',(row['id'],)).fetchone()
                finished=[json.loads(j['payload']) for j in db.execute("SELECT payload FROM jobs WHERE run_id=? AND seq>0 AND status='completed'",(row['id'],))]
                revised=sum(bool(p.get('volume_revision')) for p in finished)
                complete=len(finished)-revised
                current=None
                if job:
                    payload=json.loads(job['payload'])
                    latest=db.execute('SELECT phase,message,created_at FROM job_events WHERE job_id=? ORDER BY seq DESC LIMIT 1',(job['id'],)).fetchone()
                    current={'id':job['id'],'seq':job['seq'],'status':job['status'],'phase':job['phase'],'updated_at':job['updated_at'],'chapter':self.activity_chapter(db,state,config,payload,job['seq'],project_id,branch_id,job_id=job['id']),'quality_round':payload.get('quality_round',0),'active_call_stage':(payload.get('active_call') or {}).get('stage'),'latest_event':dict(latest) if latest else None,'error':json.loads(job['error']) if job['error'] else None}
                    retry=payload.get('review_retry')
                    active_connection = (payload.get('active_call') or {}).get('connection')
                    if active_connection:
                        current['model_connection'] = active_connection
                    else:
                        task = 'model_review' if job['phase'] == 'reviewing' else job['phase']
                        current['model_connection'] = (config.get('model_routes') or {}).get(task)
                    if retry:current['review_retry']={**{k:retry.get(k) for k in ('count','limit','status')},'reason_kind':retry.get('feedback',{}).get('kind')}
                    repair=payload.get('repair_retry')
                    if repair:current['repair_retry']={k:repair.get(k) for k in ('count','limit','status')}
                    output=payload.get('output_retry')
                    if output:current['output_retry']={k:output.get(k) for k in ('stage','count','limit','status')}
                    network=payload.get('network_retry')
                    if network:current['network_retry']={k:network.get(k) for k in ('count','limit','status','stage','delay_seconds')}
                    if payload.get('proposal_id'):current['proposal_id']=payload['proposal_id']
                summaries.append({'id':row['id'],'status':row['status'],'created_at':row['created_at'],'operation':config.get('operation','generate'),'delivery':config.get('delivery'),'mode':config.get('mode','collaborative'),'engine':config.get('engine','demo'),'writing_scope':config.get('writing_scope','chapters'),'revision_only':bool(config.get('revision_only')),'current_job':current,'progress':{'completed_new_chapters':complete,'completed_revisions':revised,'requested_revisions':len(config.get('revision_items',[])),'requested_new_chapters':config.get('max_chapters'),'volume':self.volume_progress(state,config)}})
            return {'project_id':project_id,'branch_id':branch_id,'head':branch['head'],'pending_count':len(pending),'runs':summaries}
