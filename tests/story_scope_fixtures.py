"""A paused legacy outline job with one paid plan and one pending placeholder."""
import copy
from novel_app.logic import dump, now, uid


def legacy_job(store, pid, bid, *, step=2, status='paused'):
    snap = store.snapshot(pid, bid)
    state = copy.deepcopy(snap['state'])
    volume = state['volumes'][0]['id']
    paid = {'id': uid('plan'), 'volume_id': volume, 'title': '已付费生成的细纲', 'order': 1,
            'scenes': [{'id': 'scene_paid', 'title': '进城', 'purpose': '寻找旧人', 'setting': '城门', 'participants': []}]}
    empty = {'id': uid('plan'), 'volume_id': volume, 'title': '', 'order': 2, 'scenes': []}
    state['plans'].extend([paid, empty])
    targets = [dict(key='book:book:story_outline', kind='book', target_id='book', field='story_outline'),
               dict(key=f'chapter:{paid["id"]}:goal', kind='chapter', target_id=paid['id'], field='goal'),
               dict(key=f'chapter:{empty["id"]}:goal', kind='chapter', target_id=empty['id'], field='goal')]
    stages = [{'label': label, 'targets': [target]} for label, target in zip(['全书方向', '第一章', '第二章'], targets)]
    payload = {'base_head': snap['branch']['head'], 'working_state': state, 'context': {},
               'stages': stages, 'step': step, 'summaries': ['付费结果'] * step,
               'config': {'all_chapters': True, 'chapters_per_volume': 100, 'location_count': 6},
               'counts': {k: len(state[k]) for k in ('plans', 'characters', 'volumes', 'units')},
               'budget': 50, 'auto_apply': True, 'progress': '第二章安排',
               'attempts': [{'stage': i, 'usage': {'cost': .1, 'input_tokens': 1000, 'output_tokens': 100}} for i in range(step)],
               'usage': {'cost': .1 * step, 'input_tokens': 1000 * step, 'output_tokens': 100 * step, 'attempt_count': step},
               'error': {'code': 'UPSTREAM_ERROR', 'message': '此前连接中断'}}
    task_id = uid('story')
    with store.transaction() as db:
        db.execute('INSERT INTO story_jobs VALUES(?,?,?,?,?,?,?,?,?)',
                   (task_id, pid, bid, uid('request'), 'test', status, dump(payload), now(), now()))
    return task_id, payload
