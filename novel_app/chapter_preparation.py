"""Prepare and publish each new chapter's plan before its prose request."""
import copy
import json
import re

from .logic import require, uid, now, dump, digest
from .planning import ordered_plans
from .planning_catalog import used_plan_ids
from .character_planning import add_characters, remap_plan
from .volume_goals import is_volume_ending

PLAN_TEXT_FIELDS = ('title','goal','bridge_from','turning_point','result','next_hook',
                    'pacing','tension_curve','release','payoff','next_rhythm')


def valid_tension_curve(curve):
    return (isinstance(curve,str) and bool(re.fullmatch(r'\s*[1-5](?:\s*[→,，-]\s*[1-5])+\s*',curve))
            and len(set(re.findall('[1-5]',curve)))>1)


def validate_preparation(plan):
    require(isinstance(plan, dict) and all(isinstance(plan.get(k), str) and plan[k].strip()
            and plan[k].strip() not in ('待补充','待定','待规划','未命名章节') for k in PLAN_TEXT_FIELDS),
            'INCOMPLETE_CHAPTER_PLAN', '本章规划还缺少目标、衔接或张弛安排，已保留结果，尚未开始写正文。', 502)
    curve = plan['tension_curve']
    require(valid_tension_curve(curve),
            'INVALID_CHAPTER_PACING', '本章需要明确紧张度变化和缓冲位置，请完善节奏规划。', 502)
    require(isinstance(plan.get('scenes'), list) and plan['scenes']
            and all(isinstance(s, dict) and all(isinstance(s.get(k), str) and s[k].strip()
                    for k in ('title','purpose','setting')) for s in plan['scenes']),
            'INCOMPLETE_CHAPTER_PLAN', '本章场景安排不完整，尚未开始写正文。', 502)


class ChapterPreparationMixin:
    def prepare_new_chapter(self, job, run, config, snapshot, payload):
        pid, bid, jid = run['project_id'], run['branch_id'], job['id']
        state, base = snapshot['state'], snapshot['branch']['head']
        volume_id = config['volume_id']
        require(any(v['id'] == volume_id for v in state['volumes']), 'INVALID_VOLUME',
                '续写目标卷已变更，请恢复分卷规划后继续。', 409)
        if payload.get('plan_committed_head'):
            require(base == payload['plan_committed_head'], 'PLAN_REVISION_CHANGED',
                    '本章规划保存后资料又有更新，原规划与返回结果已保留，请基于最新资料重新发起。', 409)
            selected_id = payload['selected_plan_id']
            context = self.store.context(pid, bid, selected_id, {'seq': payload['chapter']['seq']})
            context['volume_progress'] = self.volume_progress(state, config)
            context['next_chapter_seq'] = payload['chapter']['seq']
            context['batch_instruction'] = config.get('plan_overrides', {}).get('goal', '')
            return context, selected_id
        used = used_plan_ids(state)
        requested = config.get('plan_id') if job['seq'] == 1 else None
        existing = next((p for p in state['plans'] if p['id'] == requested and p['volume_id'] == volume_id and p['id'] not in used), None)
        existing = existing or next((p for p in ordered_plans(state, volume_id) if p['id'] not in used), {})
        selected_id = existing.get('id')
        with self.store.connect() as db:
            self.assert_chapter_ready(db, state, config, pid, bid, selected_id)
            seq = (payload.get('chapter') or {}).get('seq') or self.store.generation_seq(db, state, pid, bid, selected_id, volume_id, jid)
        overrides = copy.deepcopy(config.get('plan_overrides', {}))
        overrides.setdefault('pov', existing.get('pov') or state['contract'].get('protagonist_id',''))
        target = int(overrides.get('target_chars') or existing.get('target_chars') or state['contract']['chapter_target'])
        previous = sorted(state['chapters'], key=lambda c: c['seq'])
        start = max(float(state['world_day']), float(previous[-1]['world_end']) if previous else 0, float(existing.get('world_start') or 0))
        overrides.update(volume_id=volume_id, seq=seq, world_start=start, world_end=max(start,float(existing.get('world_end') or start)), target_chars=target)
        # The batch instruction supplements the author's chapter goal; it never replaces it.
        overrides.pop('goal', None)
        context = self.store.context(pid, bid, selected_id, overrides)
        progress = self.volume_progress(state, config)
        ending = is_volume_ending(config, progress, target)
        instruction = {'volume_id':volume_id,'chapter_seq':seq,'start_day':start,'target_chars':target,
                       'volume_progress':progress,'volume_ending':ending,'require_complete_plan':True,
                       'author_plan':copy.deepcopy(existing),'run_instruction':config.get('plan_overrides',{}).get('goal','')}
        saved = payload.get('planned_output')
        if saved:
            require(payload.get('planned_base_commit') == base, 'PLAN_REVISION_CHANGED', '已返回规划对应旧版本，结果已保留，请基于当前资料重新发起。', 409)
        else:
            self.event(jid, 'planning', '正在规划第 %s 章：读取最新正文、人物、记忆，安排推进、兑现与缓冲。' % seq)
            if not self.boundary(run['id'], jid): return None, None
            self.save_payload(jid, {'planned_base_commit':base,'engine':'api'})
            response=self.output_request(job,run,config,'planning',{'context':context,'next_chapter':instruction},lambda:self.provider.plan_next(context,instruction),
                retry_call=lambda feedback:self.provider.plan_next(context,instruction,retry_feedback=feedback))
            if response is None:return None,None
            saved,usage=response
            self.save_payload(jid, {'planned_output':saved,'active_call':None})
            if not self.boundary(run['id'], jid): return None, None
        validate_preparation(saved)
        # Keep explicit author text; fill its gaps and add the execution/rhythm plan.
        prepared = copy.deepcopy(existing)
        for key in PLAN_TEXT_FIELDS:
            if not isinstance(prepared.get(key), str) or prepared[key].strip() in ('','待补充','待定','待规划','未命名章节'):
                prepared[key] = saved[key]
        prepared.update({k:copy.deepcopy(saved[k]) for k in ('pov','world_start','world_end','scenes')})
        prepared.update({k:copy.deepcopy(saved[k]) for k in ('growth_progress','time_span') if isinstance(saved.get(k),str)})
        if existing.get('scenes'):
            prepared['author_scenes'] = copy.deepcopy(existing['scenes'])
        prepared.update(id=selected_id or payload.get('auto_plan_id') or uid('plan_auto'), volume_id=volume_id,
                        unit_id=saved.get('unit_id') or existing.get('unit_id') or (context['story_planning'].get('current_unit') or {}).get('id',''),
                        target_chars=target, volume_ending=ending)
        prepared['preparation'] = {'job_id':jid,'chapter_seq':seq,'source_head':base,'prepared_at':now(),
                                   'reference_status':context['reference_status'],'author_plan_hash':digest(existing)}
        validate_preparation(prepared)
        with self.store.transaction() as db:
            row = self.store.one(db, 'SELECT runs.status AS run_status,jobs.payload FROM jobs JOIN runs ON jobs.run_id=runs.id WHERE jobs.id=? AND runs.project_id=? AND runs.branch_id=?', (jid,pid,bid))
            require(row['run_status']=='running', 'RUN_NOT_ACTIVE', '任务已暂停或取消，已返回规划保留在任务记录中。', 409)
            branch, current = self.store.read_state(db,pid,bid); self.store.assert_head(branch,base)
            # Character additions and the chapter plan share the same commit and
            # stable identities. They remain planned until published text supports them.
            current['_observed_characters'] = [c for c in context.get('author_characters',[]) if c['id'] not in {p['id'] for p in current['characters']}]
            mapping = add_characters(current, saved.get('new_characters',[]), '第 %s 章'%seq)
            current.pop('_observed_characters',None)
            remap_plan(prepared,mapping)
            require(not any(c.get('plan_id')==prepared['id'] for c in current['chapters']), 'CHAPTER_ALREADY_SAVED', '本章已保存正文，请规划下一章。',409)
            match = next((p for p in current['plans'] if p['id']==prepared['id']), None)
            if match:
                prepared.setdefault('preparation_history', []).append(copy.deepcopy({k:v for k,v in match.items() if k!='preparation_history'}))
                match.clear(); match.update(prepared)
            else:
                prepared['order'] = len(ordered_plans(current,volume_id)) + 1
                current['plans'].append(prepared)
            current['plan_version'] += 1
            head = self.store._commit(db,pid,bid,current,'规划第 %s 章《%s》'%(seq,prepared['title']),base)
            data = json.loads(row['payload'])
            data.update(generated_plan=prepared, selected_plan_id=prepared['id'], plan_committed_head=head,
                        chapter={'seq':seq,'title':prepared['title'],'volume_id':volume_id,'target_chars':target})
            db.execute('UPDATE jobs SET payload=?,updated_at=? WHERE id=?',(dump(data),now(),jid))
        self.event(jid,'planning','第 %s 章规划已保存到「卷与剧情规划」，即将按计划写正文。'%seq)
        context = self.store.context(pid,bid,prepared['id'],{'seq':seq})
        context.update(volume_progress=progress,next_chapter_seq=seq,batch_instruction=instruction['run_instruction'])
        return context, prepared['id']
