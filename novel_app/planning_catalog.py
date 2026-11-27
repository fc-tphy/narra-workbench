"""Read chapter plans from current settings, manuscripts and legacy job records."""
import copy
import json
from .logic import digest

PLAN_FIELDS = ('title','goal','bridge_from','turning_point','result','next_hook','pacing','tension_curve',
               'release','payoff','next_rhythm','pov','world_start','world_end','scenes','volume_id',
               'unit_id','target_chars','order','preparation','volume_ending')


def linked_plan(state, chapter):
    cid = chapter.get('chapter_id') or chapter.get('id')
    return next((p for p in state['plans'] if p.get('chapter_id') == cid), None) or next(
        (p for p in state['plans'] if chapter.get('plan_id') and p['id'] == chapter['plan_id']), None)


def used_plan_ids(state):
    return {p['id'] for c in state['chapters'] if (p := linked_plan(state,c))} | {
        c['plan_id'] for c in state['chapters'] if c.get('plan_id')}


class PlanningCatalogMixin:
    def chapter_planning_entries(self, db, project_id, branch_id, state, drafts):
        formal = {c['id']:c for c in state['chapters']}
        current = {}
        for d in sorted(drafts,key=lambda d:d.get('updated_at','')):
            if d.get('preferred_draft_id') not in (None,d['id']): continue
            current[d['chapter_id']] = d
        missing = {c.get('plan_id') for c in [*state['chapters'],*drafts] if c.get('plan_id') and not linked_plan(state,c)}
        legacy = {}
        if missing and branch_id:
            # Only read historical tasks for this branch and match stable plan IDs.
            # Deleted task records remain usable evidence; no task is resumed.
            for row in db.execute("SELECT jobs.payload FROM jobs JOIN runs ON runs.id=jobs.run_id WHERE runs.project_id=? AND runs.branch_id=? AND jobs.payload LIKE '%\"generated_plan\"%' ORDER BY jobs.updated_at",(project_id,branch_id)):
                plan = json.loads(row['payload']).get('generated_plan') or {}
                if plan.get('id') in missing: legacy[plan['id']] = plan
        entries, seen = [], set()
        for cid in dict.fromkeys([*formal,*current]):
            c, d = formal.get(cid), current.get(cid)
            source = d if d and (not c or d.get('has_unpublished_changes') is not False) else self.revision_from_db(db,project_id,c['revision_id'])
            identity = c or d
            active = linked_plan(state,identity) or linked_plan(state,source)
            historical = legacy.get(source.get('plan_id')) or source.get('generated_plan') or {}
            recorded = (source.get('planning_context') or {}).get('current_chapter_plan') or {}
            plan = {k:copy.deepcopy(v) for record in (historical,recorded,source) for k,v in record.items()
                    if k in PLAN_FIELDS and v not in (None,'',[])}
            if active: plan.update(copy.deepcopy(active))
            plan.update(id=(active or {}).get('id') or identity.get('plan_id') or 'plan_chapter_'+digest(cid)[:20],
                        chapter_id=cid,volume_id=identity['volume_id'])
            plan.setdefault('title',source['title']);plan.setdefault('scenes',[])
            plan.setdefault('unit_id','');plan.setdefault('world_start',0);plan.setdefault('world_end',plan['world_start'])
            seen.add(plan['id'])
            entries.append({'key':'chapter:'+cid,'chapter_id':cid,'seq':identity['seq'],'title':source['title'],
                            'volume_id':identity['volume_id'],'plan_id':plan['id'],'plan':plan,
                            'status':'editing' if c and d and d.get('has_unpublished_changes') else 'saved' if c else 'draft',
                            'revision_id':c['revision_id'] if c else None,'draft_id':d['id'] if d else None,
                            'draft_version':d.get('version') if d else None,'stored':bool(active),
                            'source':'current' if active else 'history' if historical or recorded.get('goal') or recorded.get('scenes') else 'chapter'})
        volume_order={v['id']:v['seq'] for v in state['volumes']}
        planned=sorted(state['plans'],key=lambda p:(volume_order.get(p['volume_id'],0),p.get('order',0)))
        next_seq=max([e['seq'] for e in entries if e['seq']]+[(p.get('preparation') or {}).get('chapter_seq') or 0 for p in planned]+[0])+1
        for plan in planned:
            if plan['id'] in seen: continue
            prepared_seq=(plan.get('preparation') or {}).get('chapter_seq')
            entries.append({'key':'plan:'+plan['id'],'chapter_id':None,'seq':prepared_seq or next_seq,'estimated_seq':not bool(prepared_seq),
                            'title':plan['title'],'volume_id':plan['volume_id'],'plan_id':plan['id'],
                            'plan':copy.deepcopy(plan),'status':'planned','stored':True,'source':'current',
                            'revision_id':None,'draft_id':None})
            if not prepared_seq:next_seq+=1
        return sorted(entries,key=lambda e:(e['seq'] is None,e['seq'] or 0,e['plan'].get('order',0),e['key']))
