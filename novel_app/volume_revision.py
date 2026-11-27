"""Sequential, explicitly authorized volume reconstruction before continuation."""
import copy
import json
from .logic import require, uid, now, dump, digest
from .quality import draft_signature
from .character_planning import add_characters, remap_plan
from .chapter_preparation import validate_preparation


class VolumeRevisionMixin:
    def prepare_volume_revision(self, db, state, config, pid, bid):
        require(config.get('mode') == 'automatic' and config.get('writing_scope') == 'volume',
                'INVALID_REVISION_SCOPE', '整卷重构需要选择逐章审核保存并写完本卷。')
        note = config.get('rewrite_note', '')
        require(isinstance(note, str) and note.strip(), 'REPAIR_INSTRUCTION_REQUIRED', '请填写本卷重构要求。')
        require(config.get('engine') == 'api', 'INVALID_ENGINE', '整卷重构需要模型 API。')
        start = config.get('revision_start_seq', 1)
        require(isinstance(start, int) and not isinstance(start, bool) and start > 0,
                'INVALID_REVISION_SCOPE', '重构起始章号请填写大于零的整数。')
        end = config.get('revision_end_seq')
        require(end is None or (isinstance(end, int) and not isinstance(end, bool) and end >= start),
                'INVALID_REVISION_SCOPE', '重构结束章号须为不小于起始章号的整数。')
        target = config.get('plan_overrides', {}).get('target_chars')
        require(target is None or (isinstance(target, int) and not isinstance(target, bool) and target > 0),
                'INVALID_TARGET', '每章最低字数须为大于零的整数。')
        vid = config['volume_id']
        in_scope = lambda c: c.get('volume_id') == vid and c['seq'] >= start and (end is None or c['seq'] <= end)
        chapters = sorted((c for c in state['chapters'] if in_scope(c)), key=lambda c:c['seq'])
        items = [{'chapter_id':c['id'], 'revision_id':c['revision_id'], 'seq':c['seq']} for c in chapters]
        formal = {c['id'] for c in state['chapters']}
        drafts = [d for d in self.store.active_drafts(db,pid,bid) if in_scope(d) and d['chapter_id'] not in formal and d.get('text','').strip()]
        for d in drafts:
            require(not d.get('is_processing'), 'DRAFT_BUSY', '请先暂停当前章节任务。',409)
            require(not any(i['seq']==d['seq'] for i in items), 'DRAFT_CONFLICT', '同一章有多份草稿，请先选择要重构的版本。',409)
            items.append({'chapter_id':d['chapter_id'],'draft_id':d['id'],'signature':draft_signature(d),'seq':d['seq']})
        require(items, 'NO_CHAPTERS', '本卷还没有需要重构的正文。')
        config['revision_items'] = sorted(items,key=lambda x:x['seq'])

    def revision_chapter(self, job, run, config):
        pid,bid,jid=run['project_id'],run['branch_id'],job['id']
        with self.store.connect() as db:
            progress=json.loads(self.store.one(db,'SELECT payload FROM jobs WHERE id=?',(jid,))['payload'])
        item=progress['volume_revision']
        if progress.get('revision_plan_ready'):
            draft = self.store.draft(pid,bid,progress['draft_id'])
            if not progress.get('forced_rewrite_done'):
                require(draft_signature(draft)==progress.get('revision_planned_signature'),
                        'STALE_DRAFT','重构规划完成后编辑稿有变化，请按新稿重新安排任务。',409)
            return progress['draft_id']
        snap=self.store.snapshot(pid,bid);state=snap['state'];base=snap['branch']['head']
        draft_id=progress.get('draft_id')
        if not draft_id:
            if item.get('draft_id'):
                draft=self.store.draft(pid,bid,item['draft_id'])
                require(draft_signature(draft)==item['signature'],'STALE_DRAFT','待重构草稿已修改，请重新安排本卷任务。',409)
                if draft['base_commit']!=base:
                    self.store.rebase_draft(pid,bid,draft['id'],base)
                    draft=self.store.draft(pid,bid,draft['id'])
            else:
                current=next((c for c in state['chapters'] if c['id']==item['chapter_id']),None)
                require(current and current['revision_id']==item['revision_id'],'STALE_MANUSCRIPT','待重构章节已被另行修改，请重新安排本卷任务。',409)
                draft=self.store.create_draft(pid,bid,{'chapter_id':item['chapter_id'],'expected_head':base})
            draft_id=draft['id']
            self.save_payload(jid,{'draft_id':draft_id,'chapter':{'seq':item['seq'],'title':draft['title'],'volume_id':config['volume_id'],'target_chars':draft.get('target_chars')},'revision_source_signature':draft_signature(draft)})
        draft=self.store.draft(pid,bid,draft_id)
        if progress.get('revision_plan_base'):
            require(progress['revision_plan_base']==base and progress['revision_plan_signature']==draft_signature(draft),
                    'PLAN_REVISION_CHANGED','重构规划使用的资料或正文已变化，已保留模型结果，请重新安排该卷任务。',409)
        else:
            self.save_payload(jid,{'revision_plan_base':base,'revision_plan_signature':draft_signature(draft)})
        previous=[c for c in state['chapters'] if c['seq']<item['seq']]
        start=max((c.get('world_end',0) for c in previous),default=0)
        target = config.get('plan_overrides', {}).get('target_chars') or draft.get('target_chars') or state['contract']['chapter_target']
        overrides={'chapter_id':item['chapter_id'],'seq':item['seq'],'volume_id':config['volume_id'],
            'title':draft['title'],'goal':config['rewrite_note'],'unit_id':'','world_start':start,'world_end':start,'scenes':[]}
        context=self.store.context(pid,bid,draft.get('plan_id'),overrides)
        # context() links the old chapter plan. Its result, hook and pacing are
        # precisely what this operation is authorized to redesign.
        context['plan']={**overrides, 'pov':draft.get('pov') or state['contract'].get('protagonist_id'),
                         'target_chars':target}
        context['structural_revision']={'instruction':config['rewrite_note'],'chapter_seq':item['seq']}
        context['revision_task']={'chapter_id':item['chapter_id'],'chapter_seq':item['seq']}
        instruction={'chapter_seq':item['seq'],'volume_id':config['volume_id'],'start_day':start,
            'minimum_chars':target,
            'volume_progress':self.volume_progress(dict(state,chapters=previous),config),'volume_ending':False,'require_complete_plan':True,
            'run_instruction':config['rewrite_note'],'author_plan':{}, 'original_title':draft['title'],
            'operation':'restructure_existing_chapter', 'original_summary':draft.get('story_summary','')}
        saved=progress.get('revision_plan_output')
        if not saved:
            self.event(jid,'planning','按新的卷纲准备第 %s 章重构规划。'%item['seq'])
            result=self.output_request(job,run,config,'planning',{'context':context,'next_chapter':instruction},
                lambda:self.provider.plan_next(context,instruction),
                retry_call=lambda feedback:self.provider.plan_next(context,instruction,retry_feedback=feedback))
            if result is None:return None
            saved=result[0]
            self.save_payload(jid,{'revision_plan_output':saved})
        if not self.boundary(run['id'],jid):return None
        validate_preparation(saved)
        with self.store.transaction() as db:
            branch,current=self.store.read_state(db,pid,bid);self.store.assert_head(branch,base)
            row=self.store.one(db,'SELECT * FROM drafts WHERE id=? AND project_id=? AND branch_id=?',(draft_id,pid,bid))
            require(row['status']=='draft' and row['version']==draft['version'],'STALE_DRAFT','规划期间编辑稿已变化，模型结果已保留。',409)
            require(self.store.one(db,'SELECT status FROM runs WHERE id=?',(run['id'],))['status']=='running','RUN_NOT_ACTIVE','任务已暂停，重构规划已保留。',409)
            plan=copy.deepcopy(saved);plan.update(id=draft.get('plan_id') or uid('plan'),chapter_id=item['chapter_id'],seq=item['seq'],
                volume_id=config['volume_id'],target_chars=instruction['minimum_chars'])
            plan['unit_id']=plan.get('unit_id') or (context['story_planning'].get('current_unit') or {}).get('id','')
            current['_observed_characters'] = [c for c in context.get('author_characters', [])
                                              if c['id'] not in {p['id'] for p in current['characters']}]
            mapping=add_characters(current,plan.get('new_characters',[]),'第 %s 章重构'%item['seq']);remap_plan(plan,mapping)
            current.pop('_observed_characters', None)
            old_plan = next((p for p in current['plans'] if p['id'] == plan['id']), None)
            plan['preparation'] = {'job_id': jid, 'chapter_seq': item['seq'], 'source_head': base,
                'prepared_at': now(), 'operation': 'restructure_existing_chapter',
                'source_signature': draft_signature(draft), 'requirements_hash': digest(state['contract'])}
            if old_plan is not None:
                if 'order' in old_plan: plan['order'] = old_plan['order']
                plan['preparation_history'] = copy.deepcopy(old_plan.get('preparation_history', []))
                plan['preparation_history'].append(copy.deepcopy({k:v for k,v in old_plan.items() if k != 'preparation_history'}))
                # Replacing in place preserves neighbour relationships during the
                # batch; appending would expose an old later plan as the previous one.
                current['plans'][current['plans'].index(old_plan)] = plan
            else:
                current['plans'].append(plan)
            current['plan_version']+=1
            new_head=self.store._commit(db,pid,bid,current,'重构第 %s 章规划'%item['seq'],base)
            dp=json.loads(row['payload'])
            dp.update({k:plan[k] for k in ('title','unit_id','pov','world_start','world_end','scenes','goal','target_chars') if k in plan})
            dp.update(plan_id=plan['id'],review=None,model_review=None,job_id=jid)
            # An authorized structural rewrite replaces the old scene design.
            # Old quotation-based repairs belong to the source revision; the
            # new draft receives its own findings after it has been written.
            dp.pop('repair_targets', None)
            dp['volume_progress']=instruction['volume_progress']
            db.execute('UPDATE drafts SET payload=?,base_commit=?,version=version+1,updated_at=? WHERE id=?',(dump(dp),new_head,now(),draft_id))
            jp=json.loads(self.store.one(db,'SELECT payload FROM jobs WHERE id=?',(jid,))['payload'])
            jp.update(revision_plan_ready=True,base_commit=new_head,source_checked=True,revision_scope=None,
                      revision_planned_signature=draft_signature(dp), generated_plan=copy.deepcopy(plan),
                      selected_plan_id=plan['id'], chapter={'seq':item['seq'],'title':plan['title'],
                      'volume_id':config['volume_id'],'target_chars':target})
            db.execute('UPDATE jobs SET payload=?,updated_at=? WHERE id=?',(dump(jp),now(),jid))
        self.event(jid, 'planning', '第 %s 章的新规划已保存到「卷与剧情规划」，即将按新计划重写正文。' % item['seq'])
        return draft_id
