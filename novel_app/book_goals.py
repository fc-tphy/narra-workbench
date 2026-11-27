"""Persisted full-book goals reuse the existing per-volume stop conditions."""
from .logic import require
from .volume_goals import configure_volume_goal, volume_progress


def configure_book_goal(state, config):
    require(not config.get('revise_existing'), 'INVALID_REVISION_SCOPE',
            '全书续写保留已保存章节；重构已有章节请单独发起。')
    volumes = sorted(state['volumes'], key=lambda v: v['seq'])
    require(bool(volumes), 'INVALID_VOLUME', '请先建立全书分卷规划。')
    goals = []
    for volume in volumes:
        goal = {'volume_id': volume['id'], 'volume_target_chars': volume['target_chars']}
        configure_volume_goal(state, volume, goal)
        goals.append(goal)
    config.update(book_volumes=goals, max_chapters=None)
    select_book_volume(state, config)
    pending = next((i for i, goal in enumerate(goals) if not volume_progress(state, goal)['complete']), None)
    if pending is not None:
        later = {g['volume_id'] for g in goals[pending + 1:]}
        require(not any(c.get('volume_id') in later for c in state['chapters']),
                'BOOK_ORDER_CONFLICT', '前卷尚未写完，后卷已有正文；请先明确补写顺序，再启动全书续写。', 409)


def select_book_volume(state, config):
    """Select the first unfinished frozen goal; never silently add a new volume."""
    goals = config['book_volumes']
    ids = {v['id'] for v in state['volumes']}
    goal = next((g for g in goals if g['volume_id'] not in ids or not volume_progress(state, g)['complete']), None)
    selected = goal or goals[-1]
    previous = config.get('volume_id')
    config.update(selected)
    if previous != selected['volume_id']:
        config.pop('plan_id', None)
        # A first-chapter plan must never leak into the next volume.
        config['plan_overrides'] = dict(config.get('plan_overrides', {}), volume_id=selected['volume_id'])
    return goal is not None


def book_progress(state, config):
    if config.get('writing_scope') != 'book':
        return None
    ids = {v['id'] for v in state['volumes']}
    goals = config.get('book_volumes', [])
    volumes = []
    for goal in goals:
        row = volume_progress(state, goal)
        if goal['volume_id'] not in ids:
            row.update(complete=False, missing=True)
        volumes.append(row)
    all_planned = bool(volumes) and all(v['target_chapters'] is not None for v in volumes)
    return {'volumes': volumes, 'total_volumes': len(volumes),
            'completed_volumes': sum(v['complete'] for v in volumes),
            'current_volume_number': next((i + 1 for i, v in enumerate(volumes) if v['volume_id'] == config.get('volume_id')), None),
            'is_final_volume': bool(goals) and config.get('volume_id') == goals[-1]['volume_id'],
            'chars': sum(v['chars'] for v in volumes),
            'target_chars': sum(v['target_chars'] for v in volumes),
            'chapters': sum(v['chapters'] for v in volumes),
            'target_chapters': sum(v['target_chapters'] for v in volumes) if all_planned else None,
            'complete': bool(volumes) and all(v['complete'] for v in volumes)}
