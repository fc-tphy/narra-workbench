"""Bounded references to the plans actually produced by preceding stages."""
import re

from .logic import dump
from .memory import memory_settings
from .story_memory import compact_record


def planning_references(context, targets):
    state = context.get('workspace') or {}
    volumes = sorted(state.get('volumes', []), key=lambda v: v['seq'])
    units = state.get('units', [])
    limit = memory_settings(context.get('contract', {}))['context_chars']
    result = {'volumes': [], 'character_mentions': [], 'character_coverage': [], 'omitted_records': 0,
              'instruction': '这里是前面阶段实际生成的未来方案，不是已发生事实。具体卷纲和章段优先于人物旧发展计划。character_coverage 说明每位人物的引用是否完整；complete=false 时，未列出的事件可能只是容量裁剪，不能据此否定或删除已有经历，也不能自行补造细节。只按明确的新安排修正冲突，未覆盖处留待核对。'}

    def add(kind, row, cap=None):
        result[kind].append(row)
        if len(dump(result)) > (limit if cap is None else cap):
            result[kind].pop()
            result['omitted_records'] += 1
            return False
        return True

    # A shared comparison of narrative causes/results helps later volumes
    # avoid repeating a preceding volume with new names and higher levels.
    alignment = context.get('planning_stage_kind') == 'character_alignment'
    if alignment:
        wanted = {t['target_id'] for t in targets}
        people = [c for c in state.get('characters', []) if c['id'] in wanted]
        names = {c['name'] for c in state.get('characters', []) if c.get('name')}
        groups = []
        for person in people:
            longer_names = sorted((name for name in names if name != person['name']
                                   and person['name'] in name), key=len, reverse=True)

            def mentions_person(value):
                # Chinese names have no word boundary. A known longer name
                # must not lend its events to a different shorter-name actor.
                for name in longer_names:
                    value = value.replace(name, '\0' * len(name))
                return person['name'] in value

            rows = []
            volume_groups = []
            for volume in volumes:
                records = [volume] + sorted((u for u in units if u['volume_id'] == volume['id']), key=lambda u: u.get('seq', 0))
                mentioned = []
                for record in records:
                    excerpts = []
                    # Final outcomes and handoffs establish actual planned
                    # departures; do not let a long opening description hide them.
                    keys = ('end_state', 'growth_plan', 'handoff', 'ending', 'character_arc', 'turning_point',
                            'goal', 'start_state', 'summary', 'time_span')
                    for key in keys:
                        value = record.get(key)
                        if isinstance(value, str) and mentions_person(value):
                            matches = [s for s in re.split(r'(?<=[。；\n])', value) if mentions_person(s)]
                            excerpts.append({'field': key, 'text': compact_record(''.join(matches), 180)})
                            if len(excerpts) == 3:
                                break
                    if excerpts:
                        mentioned.append({'character_id': person['id'], 'name': person['name'],
                                     'volume_seq': volume['seq'], 'record_id': record['id'],
                                     'chapter_range': record.get('chapter_range', ''),
                                     'time_span': compact_record(record.get('time_span', ''), 120), 'excerpts': excerpts})
                if mentioned:
                    # Prefer the last actual range (exit/result), then the
                    # volume overview, then earlier ranges (entrance/actions).
                    volume_groups.append([mentioned[-1], *mentioned[:-1]])
            # A long first volume must not hide all later-volume outcomes.
            for i in range(max(map(len, volume_groups), default=0)):
                rows.extend(group[i] for group in volume_groups if i < len(group))
            groups.append(rows)
            result['character_coverage'].append({'character_id': person['id'], 'name': person['name'],
                                                 'available_records': len(rows), 'included_records': 0,
                                                 'complete': not rows})
        fields = ('id', 'seq', 'title', 'summary', 'ending', 'time_span')
        overviews = [{k: compact_record(volume.get(k, ''), 80) for k in fields} for volume in volumes]
        # Reserve the actual compact overview size, rather than wasting a
        # quarter of the packet when the overview needs much less space.
        character_limit = max(int(limit * .75), limit - len(dump(overviews)) - 32)
        # A protagonist mentioned everywhere must not crowd out a later cast.
        for i in range(max(map(len, groups), default=0)):
            for j, group in enumerate(groups):
                if i < len(group) and add('character_mentions', group[i], character_limit):
                    result['character_coverage'][j]['included_records'] += 1
        for coverage in result['character_coverage']:
            coverage['complete'] = coverage['included_records'] == coverage['available_records']
        for overview in overviews:
            add('volumes', overview)
    else:
        fields = ('id', 'seq', 'title', 'summary', 'turning_point', 'ending', 'growth_plan', 'time_span')
        for volume in volumes:
            add('volumes', {k: compact_record(volume.get(k, ''), 240) for k in fields})
    return result
