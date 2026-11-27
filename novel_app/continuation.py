"""Sequential continuation goals, task-local plans, record deletion and re-pricing."""
import copy,json,math
from .logic import require,uid,now,dump,digest
from .usage import aggregate_usage
from .chapters import draft_layout
from .planning import ordered_plans
from .planning_catalog import used_plan_ids
from .volume_goals import configure_volume_goal, volume_progress, is_volume_ending
from .book_goals import configure_book_goal, select_book_volume, book_progress

class ContinuationMixin:
    def prepare_continuation(self,db,state,body,project_id,branch_id):
        if body['operation']!='generate':return
        scope=body.get('writing_scope','chapters')
        require(scope in ('chapters','volume','book'),'INVALID_WRITING_SCOPE','请选择续写章节、写完一卷或写完整本。')
        if scope == 'book':
            configure_book_goal(state, body)
        selected=next((p for p in state['plans'] if p['id']==body.get('plan_id')),None)
        if body.get('plan_id'):require(selected,'INVALID_PLAN','所选章节计划已变更，请重新选择。',409)
        initial=None
        if body.get('initial_draft_id'):
            initial=self.store.one(db,"SELECT * FROM drafts WHERE id=? AND project_id=? AND branch_id=? AND status='draft'",(body['initial_draft_id'],project_id,branch_id))
            payload=json.loads(initial['payload'])
            require(not any(c['id']==payload['chapter_id'] for c in state['chapters']),'INITIAL_CHAPTER_SAVED','这一章已有正式正文，请直接续写新章节。',409)
            projected=self.store.project_draft(db,state,project_id,branch_id,payload)
            require(not projected.get('formal_chapter_id'),'INITIAL_CHAPTER_SAVED','本章已有正式正文，可以直接续写；备用稿可作为本章修订。',409)
            require(payload.get('text','').strip(),'EMPTY_DRAFT','请先写入当前章节，或取消先保存编辑稿。')
            require(body.get('initial_draft_version',initial['version'])==initial['version'],'STALE_DRAFT','当前章节已更新，请重新打开续写窗口。',409)
            require(initial['base_commit']==body['expected_head'],'STALE_HEAD','请先刷新当前编辑稿，再继续写作。',409)
            from .quality import draft_signature
            body['initial_draft_signature']=draft_signature(payload)
            initial=payload
        volume_id=body.get('volume_id') or (selected or {}).get('volume_id') or (initial or {}).get('volume_id') or body.get('plan_overrides',{}).get('volume_id') or (state['chapters'][-1].get('volume_id') if state['chapters'] else state['volumes'][0]['id'])
        volume=next((v for v in state['volumes'] if v['id']==volume_id),None)
        require(volume,'INVALID_VOLUME','请选择当前作品中的卷。')
        require(not selected or selected['volume_id']==volume_id,'INVALID_PLAN','章节计划与续写目标卷不一致。')
        require(not initial or initial['volume_id']==volume_id,'INVALID_VOLUME','待保存章节与续写目标卷不一致。')
        body.update({'writing_scope':scope,'volume_id':volume_id,'auto_plan':body.get('engine')=='api' or bool(body.get('auto_plan',scope=='volume'))})
        if body.get('revise_existing'):
            require(not initial and not selected, 'INVALID_REVISION_SCOPE', '整卷重构按已有章节顺序执行，请勿同时指定起始草稿或单章计划。')
            self.prepare_volume_revision(db,state,body,project_id,branch_id)
        else:
            self.assert_chapter_ready(db,state,body,project_id,branch_id)
        if scope=='volume':
            value=body.get('volume_target_chars')
            if value in (None,''):value=volume['target_chars']
            try:target=int(value)
            except (TypeError,ValueError,OverflowError):target=0
            require(target>0 and not isinstance(value,bool) and (not isinstance(value,float) or value==target),'INVALID_TARGET','请填写大于零的本卷目标整字数。')
            body.update({'volume_target_chars':target,'max_chapters':None})
            configure_volume_goal(state, volume, body)

    def assert_chapter_ready(self,db,state,config,project_id,branch_id,plan_id=None):
        drafts=self.store.active_drafts(db,project_id,branch_id);layout=draft_layout(state,drafts)
        initial_group=layout.get(config.get('initial_draft_id'),{}).get('chapter_group_id')
        next_seq=max([c['seq'] for c in state['chapters']]+[0])+1
        pending=[]
        for draft in drafts:
            slot=layout[draft['id']]
            if slot['formal_chapter_id'] or not draft.get('text','').strip():continue
            if initial_group and slot['chapter_group_id']==initial_group:continue
            if draft.get('volume_id')!=config.get('volume_id'):continue
            if slot['seq']<=next_seq or (draft.get('plan_id') and draft.get('plan_id')==(plan_id or config.get('plan_id'))):pending.append(draft)
        if pending:
            slot=layout[pending[0]['id']]
            require(False,'DRAFT_ALREADY_EXISTS','第 %s 章已有未存为正文的草稿，请先选择一份审核保存，或打开原稿重写。'%slot['seq'],409,details={'draft_id':slot['preferred_draft_id'],'draft_ids':[d['id'] for d in pending],'seq':slot['seq']})

    def enqueue_job(self,db,run_id,seq,payload=None):
        job_id=uid('job')
        db.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?)',(job_id,run_id,seq,'queued','queued',dump(payload or {}),None,now()))
        db.execute('INSERT INTO job_events(job_id,phase,message,created_at) VALUES(?,?,?,?)',(job_id,'queued','已加入顺序写作，完成前章后继续。',now()))
        return job_id

    @staticmethod
    def volume_progress(state,config):
        result = volume_progress(state, config)
        if config.get('writing_scope') == 'book':
            result['book'] = book_progress(state, config)
        return result

    def continue_queue(self,db,run,jobs):
        config=json.loads(run['payload'])
        if config.get('operation','generate')!='generate':return False
        items = config.get('revision_items', [])
        done = sum(bool(json.loads(j['payload']).get('volume_revision')) for j in jobs)
        if done < len(items):
            self.enqueue_job(db,run['id'],max([j['seq'] for j in jobs]+[0])+1,{'volume_revision':items[done], 'chapter':{'seq':items[done]['seq'],'volume_id':config['volume_id']}})
            return True
        if config.get('revision_only'):
            return False
        if config.get('writing_scope') == 'book':
            _,state=self.store.read_state(db,run['project_id'],run['branch_id'])
            more=select_book_volume(state,config)
            db.execute('UPDATE runs SET payload=? WHERE id=?',(dump(config),run['id']))
        elif config.get('writing_scope')=='volume':
            _,state=self.store.read_state(db,run['project_id'],run['branch_id'])
            more=not self.volume_progress(state,config)['complete']
        else:
            more=sum(j['seq']>0 for j in jobs)<int(config.get('max_chapters',1))
        if not more:return False
        seq=max([j['seq'] for j in jobs]+[0])+1
        self.enqueue_job(db,run['id'],seq)
        return True

    def delete_run(self,project_id,branch_id,run_id):
        with self.store.transaction() as db:
            row=self.store.one(db,'SELECT * FROM runs WHERE id=? AND project_id=? AND branch_id=?',(run_id,project_id,branch_id))
            payload=json.loads(row['payload'])
            payload.setdefault('deleted_at',now());payload.setdefault('status_before_deletion',row['status'])
            db.execute("UPDATE runs SET status='deleted',payload=? WHERE id=?",(dump(payload),run_id))
            db.execute("UPDATE jobs SET status='cancelled',updated_at=? WHERE run_id=? AND status!='completed'",(now(),run_id))
        return {'id':run_id,'status':'deleted','chapters_preserved':True,'drafts_preserved':True}

    def priced_payload(self,payload,run_config):
        data=copy.deepcopy(payload)
        changed=False
        for attempt in data.get('attempts',[]):
            if attempt['usage'].get('cost') is None:
                cfg=self.provider.pricing_config(attempt['usage'],run_config)
                if cfg is None:continue
                priced=self.provider.price_usage(attempt['usage'],cfg)
                if priced.get('cost') is not None:attempt['usage']=priced;changed=True
        if changed:data['usage']=aggregate_usage(data)
        elif not data.get('attempts') and data.get('usage',{}).get('cost') is None and data.get('usage'):
            cfg=self.provider.pricing_config(data['usage'],run_config)
            if cfg is not None:data['usage']=self.provider.price_usage(data['usage'],cfg)
        return data

    def reprice_run(self,run_id):
        with self.store.transaction() as db:
            run=self.store.one(db,'SELECT payload FROM runs WHERE id=?',(run_id,));config=json.loads(run['payload'])
            for row in db.execute('SELECT id,payload FROM jobs WHERE run_id=?',(run_id,)).fetchall():
                original=json.loads(row['payload']);priced=self.priced_payload(original,config)
                if priced!=original:db.execute('UPDATE jobs SET payload=?,updated_at=? WHERE id=?',(dump(priced),now(),row['id']))

    def usage_totals(self,project_id,branch_id):
        totals={'cost':0,'input_tokens':0,'output_tokens':0,'unknown_cost_jobs':0,'estimated_cost_jobs':0}
        with self.store.connect() as db:
            self.store.branch(db,project_id,branch_id)
            rows=db.execute('SELECT jobs.payload,runs.payload AS run_payload FROM jobs JOIN runs ON jobs.run_id=runs.id WHERE runs.project_id=? AND runs.branch_id=?',(project_id,branch_id)).fetchall()
        for row in rows:
            payload=self.priced_payload(json.loads(row['payload']),json.loads(row['run_payload']));usage=payload.get('usage') or {}
            if not usage:continue
            if usage.get('cost') is None:totals['unknown_cost_jobs']+=1
            else:totals['cost']+=usage['cost']
            totals['estimated_cost_jobs']+=bool(usage.get('cost_is_estimate'))
            totals['input_tokens']+=usage.get('input_tokens') or 0;totals['output_tokens']+=usage.get('output_tokens') or 0
        return totals

    def select_chapter_plan(self,job,run,config,snapshot,payload):
        if config.get('engine')=='api' and not payload.get('output'):
            return self.prepare_new_chapter(job,run,config,snapshot,payload)
        if payload.get('plan_committed_head'):
            return self.prepare_new_chapter(job,run,config,snapshot,payload)
        state=snapshot['state'];base=snapshot['branch']['head'];pid,bid=run['project_id'],run['branch_id'];jid=job['id']
        volume_id=config.get('volume_id') or config.get('plan_overrides',{}).get('volume_id') or state['volumes'][0]['id']
        require(any(v['id']==volume_id for v in state['volumes']),'INVALID_VOLUME','续写目标卷已变更，请重新选择。',409)
        overrides=copy.deepcopy(config.get('plan_overrides',{}));overrides['volume_id']=volume_id
        if job['seq']>1:overrides.pop('goal',None)
        selected_id=payload.get('selected_plan_id')
        used=used_plan_ids(state)
        if not selected_id:
            requested=config.get('plan_id') if job['seq']==1 else None
            requested_plan=next((p for p in state['plans'] if p['id']==requested and p['volume_id']==volume_id and p['id'] not in used),None)
            available=requested_plan or next((p for p in ordered_plans(state, volume_id) if p['id'] not in used),None)
            selected_id=available['id'] if available else None
        with self.store.connect() as db:self.assert_chapter_ready(db,state,dict(config,volume_id=volume_id),pid,bid,selected_id)
        with self.store.connect() as db:chapter_seq=(payload.get('chapter') or {}).get('seq') or self.store.generation_seq(db,state,pid,bid,selected_id,volume_id,jid)
        overrides['seq'] = chapter_seq
        target=int(overrides.get('target_chars') or state['contract']['chapter_target'])
        progress=self.volume_progress(state,dict(config,volume_id=volume_id))
        ending=is_volume_ending(config, progress, target)
        if payload.get('generated_plan'):
            require(payload.get('planned_base_commit')==base,'PLAN_REVISION_CHANGED','已保存细纲属于之前的作品版本，请刷新后重新开始。',409)
            generated=payload['generated_plan'];selected_id=generated['id']
            context=self.store.context(pid,bid,None,{**generated, 'seq': chapter_seq})
        elif selected_id:
            require(any(p['id']==selected_id and p['volume_id']==volume_id for p in state['plans']),'INVALID_PLAN','已保存的章节计划已变更，请重新创建续写任务。',409)
            context=self.store.context(pid,bid,selected_id,overrides)
        elif config.get('auto_plan') and config.get('engine')=='api':
            previous=[c for c in state['chapters'] if c.get('volume_id')==volume_id]
            start_day=float(previous[-1]['world_end']) if previous else float(state['world_day'])
            seed_overrides={**overrides,'world_start':start_day,'world_end':start_day,'target_chars':target}
            context=self.store.context(pid,bid,None,seed_overrides)
            instruction={'volume_id':volume_id,'chapter_seq':chapter_seq,'start_day':start_day,'target_chars':target,'volume_progress':progress,'volume_ending':ending,'run_instruction':config.get('plan_overrides',{}).get('goal','')}
            saved=payload.get('planned_output')
            if saved:
                require(payload.get('planned_base_commit')==base,'PLAN_REVISION_CHANGED','已保存细纲属于之前的作品版本，请查看后重新开始任务。',409)
            else:
                self.event(jid,'planning','根据最新正式正文构思下一章场景。')
                if not self.boundary(run['id'],jid):return None,None
                self._budget_check(run,config,{'context':context,'next_chapter':instruction},self.provider.system_prompt(context,'planning'),'planning')
                self.save_payload(jid,{'active_call':{'stage':'planning','started_at':now()},'engine':'api','planned_base_commit':base})
                saved,usage=self.provider.plan_next(context,instruction)
                self.record_attempt(jid,usage,'succeeded')
                self.save_payload(jid,{'planned_output':saved,'active_call':None,'auto_plan_id':uid('plan_auto')})
                if not self.boundary(run['id'],jid):return None,None
            require(self.store.snapshot(pid,bid)['branch']['head']==base,'STALE_HEAD','规划期间作品已更新，细纲已保存，请刷新后继续。',409)
            with self.store.connect() as db:
                fresh=json.loads(self.store.one(db,'SELECT payload FROM jobs WHERE id=?',(jid,))['payload'])
            selected_id=fresh.get('auto_plan_id') or uid('plan_auto')
            generated={**saved,'volume_id':volume_id,'target_chars':target,'unit_id':'','id':selected_id,'volume_ending':ending}
            context=self.store.context(pid,bid,None,{**generated, 'seq': chapter_seq})
            self.save_payload(jid,{'generated_plan':generated})
        else:
            if config.get('engine')=='api' and job['seq']>1:
                require(False,'MISSING_CHAPTER_PLAN','下一章尚无细纲，请启用自动规划或补充计划。',409)
            context=self.store.context(pid,bid,None,overrides)
        context['volume_progress']=progress;context['plan']['volume_ending']=ending
        context['batch_instruction']=config.get('plan_overrides',{}).get('goal','')
        context['next_chapter_seq']=chapter_seq
        return context,selected_id
