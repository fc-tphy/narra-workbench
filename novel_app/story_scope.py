"""Reduce legacy whole-book jobs to outlines without discarding paid results."""
import copy
from .logic import now, require

PLACEHOLDER_KEYS = {'id', 'volume_id', 'unit_id', 'title', 'order', 'pov',
                    'world_start', 'world_end', 'scenes', 'target_chars'}


def has_chapter_stages(payload):
    return any(t.get('kind') == 'chapter' for s in payload.get('stages', []) for t in s.get('targets', []))


def use_outline_scope(payload, original_plans=()):
    """Archive the old schedule; attempt offsets keep old stage references exact."""
    if payload.get('config', {}).get('planning_depth') == 'outline' and not has_chapter_stages(payload):
        return False
    require(not payload.get('active_call'), 'TASK_BUSY', '请等当前规划调用结束后再调整范围。', 409)
    stages, step = payload['stages'], payload['step']
    kept = [(i, dict(s, targets=[t for t in s['targets'] if t.get('kind') != 'chapter']))
            for i, s in enumerate(stages) if not s['targets'] or any(t.get('kind') != 'chapter' for t in s['targets'])]
    protected = {p['id'] for p in original_plans}
    protected.update(p['id'] for p in payload.get('context', {}).get('planning_catalog', {}).get('plans', []))
    protected.update(p['id'] for p in payload.get('context', {}).get('story_planning', {}).get('all_chapter_plans', []))
    chapter_ids = {t['target_id'] for s in stages for t in s['targets'] if t.get('kind') == 'chapter'}
    removed = [p for p in payload['working_state']['plans']
               if p['id'] in chapter_ids and p['id'] not in protected and set(p) <= PLACEHOLDER_KEYS
               and not str(p.get('title', '')).strip() and not p.get('scenes')]
    removed_ids = {p['id'] for p in removed}
    previous = {k: copy.deepcopy(payload[k]) for k in ('config', 'stages', 'step', 'summaries', 'progress',
                  'last_output', 'last_output_stage', 'last_output_error', 'error') if k in payload}
    previous.update(at=now(), attempt_offset=len(payload.get('attempts', [])), empty_placeholders=copy.deepcopy(removed))
    payload.setdefault('scope_history', []).append(previous)
    payload['working_state']['plans'] = [p for p in payload['working_state']['plans'] if p['id'] not in removed_ids]
    payload['stages'] = [s for _, s in kept]
    payload['step'] = sum(i < step for i, _ in kept)
    summaries = payload.get('summaries', [])
    payload['summaries'] = [summaries[i] if i < len(summaries) else '' for i, _ in kept if i < step]
    payload['config'] = {k: v for k, v in payload.get('config', {}).items() if k not in ('all_chapters', 'chapters_per_volume')}
    payload['config']['planning_depth'] = 'outline'
    payload.setdefault('counts', {})['plans'] = len(payload['working_state']['plans'])
    index_map = {old: new for new, (old, _) in enumerate(kept)}
    marker = payload.get('last_output_stage', step)
    if marker in index_map and stages[marker]['targets'] == payload['stages'][index_map[marker]]['targets']:
        if 'last_output' in payload: payload['last_output_stage'] = index_map[marker]
    else:
        for key in ('last_output', 'last_output_stage', 'last_output_error'): payload.pop(key, None)
    if step not in index_map or payload['step'] == len(payload['stages']): payload.pop('error', None)
    payload['scope_change'] = {'removed_chapter_stages': len(stages) - len(kept),
                             'skipped_pending_stages': sum(i >= step and i not in index_map for i in range(len(stages))),
                             'removed_empty_placeholders': len(removed), 'retained_chapter_plans': payload['counts']['plans'],
                             'at': previous['at']}
    payload['progress'] = ('全书与分卷大纲已完成' if payload['step'] == len(payload['stages'])
                           else '已调整为总纲规划，继续时补全：' + payload['stages'][payload['step']]['label'])
    return True
