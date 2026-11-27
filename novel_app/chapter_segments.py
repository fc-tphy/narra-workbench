"""Coarse, editable chapter ranges stored in the existing plot-unit catalog."""
import copy
import math

from .logic import require, uid

TEXT_FIELDS = ('title', 'goal', 'causal_reason', 'start_state', 'turning_point',
               'end_state', 'handoff', 'pacing', 'growth_plan', 'time_span', 'completion_criteria')


def positive(value):
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def filled(value):
    return isinstance(value, str) and value.strip() not in ('', '待补充', '待定', '待规划', '未命名章节') and not value.endswith(('· 待规划', '· 待定'))


def range_of(unit):
    # Old free-form ranges sometimes use global chapter numbers. Do not silently
    # reinterpret them as volume-local coordinates.
    if unit.get('range_scope') != 'volume':
        return None
    a, b = unit.get('chapter_start'), unit.get('chapter_end')
    return (a, b) if positive(a) and positive(b) and a <= b else None


def normalize_range(unit):
    a, b = unit.get('chapter_start'), unit.get('chapter_end')
    if a in (None, '') and b in (None, ''):
        unit.pop('chapter_start', None); unit.pop('chapter_end', None)
        unit.pop('range_scope', None)
        return
    require(positive(a) and positive(b) and a <= b, 'INVALID_CHAPTER_RANGE',
            '章段起止章号需要是正整数，结束章不能早于起始章。')
    unit.update(range_scope='volume', chapter_range='%s—%s' % (a, b))


def chapter_number(state, plan):
    rows = sorted((c for c in state['chapters'] if c.get('volume_id') == plan.get('volume_id')), key=lambda c: c['seq'])
    for i, chapter in enumerate(rows, 1):
        if chapter['id'] == plan.get('chapter_id') or (plan.get('id') and chapter.get('plan_id') == plan['id']):
            return i
    if positive(plan.get('seq')):
        return 1 + sum(c['seq'] < plan['seq'] for c in rows)
    if positive(plan.get('order')):
        return plan['order']
    return len(rows) + 1


def estimate_chapters(state, volume, requested=None):
    written = sum(c.get('volume_id') == volume['id'] for c in state['chapters'])
    value = requested if requested is not None else volume.get('chapter_count_estimate')
    if value is None:
        value = max(1, math.ceil(volume['target_chars'] / max(1, state['contract'].get('chapter_target', 2600))), written)
    require(positive(value) and value >= written, 'INVALID_CHAPTER_COUNT', '预计章数需为正整数，并覆盖本卷已写章节。')
    return value


def covered(units, total):
    end = 0
    for unit in sorted(units, key=lambda u: (range_of(u) or (0, 0))[0]):
        bounds = range_of(unit)
        if not bounds or bounds[0] != end + 1 or not all(filled(unit.get(k)) for k in ('title', 'goal', 'turning_point', 'end_state', 'pacing')):
            return False
        end = bounds[1]
    return end == total


def segment_stage(volume, chapter_count=None, replace=False):
    return {'kind': 'chapter_segments', 'volume_id': volume['id'], 'targets': [],
            'label': '第 %s 卷的章段安排' % volume['seq'],
            'chapter_count': chapter_count, 'replace': replace}


def segment_request(state, stage):
    volume = next(v for v in state['volumes'] if v['id'] == stage['volume_id'])
    units = sorted((u for u in state['units'] if u['volume_id'] == volume['id']), key=lambda u: u.get('seq', 0))
    return {'volume_id': volume['id'], 'chapter_count': estimate_chapters(state, volume, stage.get('chapter_count')),
            'replace': bool(stage.get('replace')), 'numbering': 'volume',
            'existing_units': [{k: copy.deepcopy(u[k]) for k in ('id', 'seq', 'status', 'range_scope', 'chapter_start', 'chapter_end', 'chapter_range', *TEXT_FIELDS) if k in u} for u in units]}


def validate_segments(output, request):
    require(isinstance(output, dict) and isinstance(output.get('summary'), str)
            and output.get('fills', []) == [], 'INVALID_PLANNING_OUTPUT', '章段安排需要摘要和 chapter_segments 列表，不填写逐章细纲。', 502)
    rows = output.get('chapter_segments')
    require(isinstance(rows, list) and rows, 'INVALID_PLANNING_OUTPUT', '请按本卷故事提供有起止章号的章段安排。', 502)
    existing = {u['id']: u for u in request.get('existing_units', [])}
    seen, result, end = set(), [], 0
    for source in rows:
        require(isinstance(source, dict), 'INVALID_PLANNING_OUTPUT', '每个章段需要独立填写。', 502)
        ref = source.get('existing_unit_id') or ''
        require(isinstance(ref, str) and (not ref or ref in existing) and (not ref or ref not in seen),
                'INVALID_PLANNING_OUTPUT', '原有章段标识需属于本卷且只引用一次。', 502)
        if ref: seen.add(ref)
        old = existing.get(ref, {})
        row = {k: copy.deepcopy(source[k]) for k in TEXT_FIELDS if k in source}
        if not request.get('replace'):
            row.update({k: old[k] for k in TEXT_FIELDS if filled(old.get(k))})
        row.update(chapter_start=source.get('chapter_start'), chapter_end=source.get('chapter_end'))
        bounds = range_of(dict(row, range_scope='volume'))
        require(bounds and bounds[0] == end + 1 and bounds[1] <= request['chapter_count'],
                'INVALID_PLANNING_OUTPUT', '章段请按本卷第 1 章起连续排列，不重叠、不漏章，覆盖预计 %s 章。' % request['chapter_count'], 502)
        if not request.get('replace') and range_of(old):
            require(bounds == range_of(old), 'INVALID_PLANNING_OUTPUT', '已有章段范围保持不变；如需重排，请单独生成本卷章段预览。', 502)
        require(all(filled(row.get(k)) for k in ('title', 'goal', 'turning_point', 'end_state', 'pacing')),
                'INVALID_PLANNING_OUTPUT', '每个章段请写明名称、主要故事、转折、阶段结果和张弛安排。', 502)
        require(all(isinstance(row.get(k, ''), str) for k in TEXT_FIELDS), 'INVALID_PLANNING_OUTPUT', '章段内容请填写文字。', 502)
        normalize_range(row)
        row.update(existing_unit_id=ref, status=old.get('status', '候选'))
        result.append(row); end = bounds[1]
    require(end == request['chapter_count'] and seen == set(existing), 'INVALID_PLANNING_OUTPUT',
            '章段需覆盖本卷预计章数，并保留每个已有剧情单元的标识。', 502)
    return result


def apply_segments(state, stage, output):
    request = segment_request(state, stage)
    rows = validate_segments(output, request)
    previous = {u['id']: u for u in state['units'] if u['volume_id'] == stage['volume_id']}
    units = []
    for i, row in enumerate(rows, 1):
        ref = row.pop('existing_unit_id')
        units.append({**copy.deepcopy(previous.get(ref, {})), **row, 'id': ref or uid('unit'),
                      'volume_id': stage['volume_id'], 'seq': i})
    state['units'] = [u for u in state['units'] if u['volume_id'] != stage['volume_id']] + units
    volume = next(v for v in state['volumes'] if v['id'] == stage['volume_id'])
    volume['chapter_count_estimate'] = request['chapter_count']
