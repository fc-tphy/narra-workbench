"""The ordered planning package used by previews and actual model calls."""
import copy
from .planning_catalog import used_plan_ids
from .chapter_segments import chapter_number, range_of


def ordered_plans(state, volume_id):
    indexed = [(i, p) for i, p in enumerate(state['plans']) if p['volume_id'] == volume_id]
    return [p for _, p in sorted(indexed, key=lambda item: (item[1].get('order', item[0] + 1), item[0]))]


def planning_context(state, plan):
    volumes = sorted(state['volumes'], key=lambda v: v['seq'])
    volume = next((v for v in volumes if v['id'] == plan.get('volume_id')), volumes[0])
    index = volumes.index(volume)
    plans = ordered_plans(state, volume['id'])
    active_index = next((i for i, p in enumerate(plans) if p['id'] == plan.get('id')), None)
    used = used_plan_ids(state)
    units = sorted((u for u in state['units'] if u['volume_id'] == volume['id']), key=lambda u: u.get('seq', 0))
    number = chapter_number(state, plan)
    unit = next((u for u in units if u['id'] == plan.get('unit_id')), None)
    explicit_unit = unit is not None
    if not unit:
        unit = next((u for u in units if range_of(u) and u['chapter_start'] <= number <= u['chapter_end']), None)
    if not unit:
        previous = sorted((c for c in state['chapters'] if c.get('volume_id')==volume['id'] and (not plan.get('seq') or c['seq'] < plan['seq'])), key=lambda c:c['seq'])
        last_unit = previous[-1].get('unit_id') if previous else None
        unit = next((u for u in units if u['id']==last_unit and u.get('status')!='已结束'), None)
        unit = unit or next((u for u in units if u.get('status') == '进行中'), None) or next((u for u in units if u.get('status') != '已结束'), None)
    if not explicit_unit:
        # A segment can finish ahead of its estimated range. The next empty
        # chapter seed must not move back behind the last saved unit merely
        # because its chapter number still falls in an earlier range.
        past = sorted((c for c in state['chapters'] if c.get('volume_id') == volume['id']
                       and (not plan.get('seq') or c['seq'] < plan['seq'])), key=lambda c: c['seq'])
        last = next((u for u in units if past and u['id'] == past[-1].get('unit_id')), None)
        if last and (not unit or units.index(last) >= units.index(unit)):
            unit = last
            if last.get('status') == '已结束':
                unit = next((u for u in units[units.index(last)+1:] if u.get('status') != '已结束'), last)
    keys = ('id', 'title', 'unit_id', 'goal', 'bridge_from', 'turning_point', 'result', 'next_hook', 'world_start', 'world_end', 'order', 'pacing', 'tension_curve', 'release', 'payoff', 'next_rhythm')
    outline = [{**{k: p.get(k, '') for k in keys}, 'written': p['id'] in used} for p in plans]
    unit_index = units.index(unit) if unit else None
    bounds = range_of(unit or {})
    position = {'volume_chapter': number, 'numbering': 'volume',
                'chapter_start': bounds[0] if bounds else None, 'chapter_end': bounds[1] if bounds else None,
                'remaining_in_segment': max(0, bounds[1] - number + 1) if bounds else None,
                'range_exhausted': bool(bounds and number > bounds[1])}
    return copy.deepcopy({'plan_version': state['plan_version'],
        'book': {k: state['contract'].get(k, '') for k in ('title', 'genre', 'theme', 'conflict', 'story_outline', 'ending')},
        'volume_sequence': volumes, 'current_volume': volume,
        'previous_volume': volumes[index - 1] if index else None,
        'next_volume': volumes[index + 1] if index + 1 < len(volumes) else None,
        'volume_events': [m for m in state['milestones'] if m['volume_id'] == volume['id']],
        'volume_units': units, 'current_unit': unit, 'chapter_sequence': outline,
        'chapter_position': position,
        'previous_unit': units[unit_index - 1] if unit_index is not None and unit_index > 0 else None,
        'next_unit': units[unit_index + 1] if unit_index is not None and unit_index + 1 < len(units) else None,
        'all_volume_units': state['units'], 'all_chapter_plans': state['plans'],
        'execution_progress': {'world_day':state['world_day'],
            'volumes':[{'id':v['id'],'written_chapters':sum(c.get('volume_id')==v['id'] for c in state['chapters']),
                        'written_chars':sum(c['chars'] for c in state['chapters'] if c.get('volume_id')==v['id'])} for v in volumes],
            'units':[{'id':u['id'],'planned_chapters':sum(p.get('unit_id')==u['id'] for p in state['plans']),
                      'written_chapters':sum(c.get('unit_id')==u['id'] for c in state['chapters'])} for u in state['units']]},
        'previous_chapter_plan': outline[active_index - 1] if active_index is not None and active_index > 0 else None,
        'next_chapter_plan': outline[active_index + 1] if active_index is not None and active_index + 1 < len(outline) else None,
        'current_chapter_plan': plan})
