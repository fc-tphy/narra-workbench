"""Author's world bible and a rebuildable projection of published story changes."""
import copy
import math
import re

from .logic import digest, require

WORLD_FIELDS = {'overview': '世界观', 'era': '时代与背景', 'geography': '地理与疆域',
                'history': '历史脉络', 'society': '社会与制度', 'power_system': '力量体系与代价',
                'factions': '势力及其关系', 'daily_life': '生活、经济与风俗'}
CHARACTER_FIELDS = {'name': '姓名', 'role': '角色职责', 'goal': '当前目标', 'long_goal': '长期追求',
                    'belief': '信念', 'location': '初始位置', 'injury': '身体状况', 'boundary': '底线',
                    'voice': '说话方式', 'planned_arc': '人物成长与考验'}


def world_defaults(state):
    state.setdefault('world_bible', {})
    state.setdefault('world_map', {'summary': '', 'locations': [], 'routes': []})
    return state


def validate_world(bible, atlas):
    require(isinstance(bible, dict) and all(isinstance(bible.get(k, ''), str) for k in WORLD_FIELDS),
            'INVALID_WORLD', '世界观各项请填写文字。')
    require(isinstance(atlas, dict) and isinstance(atlas.get('summary', ''), str), 'INVALID_MAP', '请填写地图说明。')
    locations, routes = atlas.get('locations', []), atlas.get('routes', [])
    require(isinstance(locations, list) and isinstance(routes, list), 'INVALID_MAP', '地点与路线格式有误。')
    ids = set()
    for row in locations:
        require(isinstance(row, dict) and isinstance(row.get('id'), str) and re.fullmatch(r'[A-Za-z0-9_-]{1,160}', row['id'])
                and row['id'] not in ids and isinstance(row.get('name'), str) and row['name'].strip(), 'INVALID_MAP', '地点需要唯一标识和名称。')
        ids.add(row['id'])
        require(isinstance(row.get('description', ''), str), 'INVALID_MAP', '地点说明请填写文字。')
        for key in ('x', 'y'):
            value = row.get(key)
            require(isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and 0 <= value <= 100,
                    'INVALID_MAP', '地图位置请填写 0 至 100 的坐标。')
    route_ids = set()
    for row in routes:
        require(isinstance(row, dict) and isinstance(row.get('id'), str) and re.fullmatch(r'[A-Za-z0-9_-]{1,160}', row['id']) and row['id'] not in route_ids
                and row.get('from_id') in ids and row.get('to_id') in ids and row['from_id'] != row['to_id'],
                'INVALID_MAP', '路线两端需要是地图上不同的地点。')
        route_ids.add(row['id'])
        require(all(isinstance(row.get(k, ''), str) for k in ('label', 'travel')), 'INVALID_MAP', '路线名称与行程请填写文字。')


def world_projection(state, facts):
    """Only sourced, published events can update the current world, never plans."""
    entities = {}
    known = {x['id']: x.get('name', '') for x in state.get('characters', [])}
    known.update({x['id']: x.get('name', '') for x in state.get('world_map', {}).get('locations', [])})
    events = []
    for fact in sorted(facts, key=lambda f: (float(f.get('world_day') or 0), f.get('chapter_seq', 0))):
        if fact.get('kind') not in ('world', 'author') or float(fact.get('world_day') or 0) > state['world_day']:
            continue
        entity_id = fact.get('entity_id', '')
        name = fact.get('entity_name') or known.get(entity_id) or entity_id
        if not entity_id and name:
            entity_id = 'entity_' + digest([fact.get('entity_type', ''), name])[:20]
        if entity_id and fact.get('property'):
            entity = entities.setdefault(entity_id, {'id': entity_id, 'name': name, 'type': fact.get('entity_type', ''), 'fields': {}})
            entity['fields'][fact['property']] = {'value': copy.deepcopy(fact.get('value', '')), 'text': fact['text'],
                                                 'source': copy.deepcopy(fact['source']), 'chapter_seq': fact.get('chapter_seq')}
        if fact.get('automatic'):
            events.append(copy.deepcopy(fact))
    return {'entities': list(entities.values()), 'events': events, 'chapter_count': len(state['chapters']),
            'revision_ids': [c['revision_id'] for c in state['chapters']], 'world_day': state['world_day']}


def world_reference(state, facts):
    return {'world_bible': copy.deepcopy(state.get('world_bible', {})),
            'world_map': copy.deepcopy(state.get('world_map', {'summary': '', 'locations': [], 'routes': []})),
            'current_world': world_projection(state, facts),
            'world_reference_instruction': 'world_bible/world_map 是作者设定。current_world 来自当前分支已保存正文及作者确认事实，按来源与时间使用；规划中的未来变化尚未发生。新人物、地点或势力使用 entity_name 和 entity_type 标明，在 changes 中提供连续原文依据；已存在的实体沿用稳定 id。地图坐标用于总览，相邻节点不代表可通行，路程以 routes.travel 和正文为准。'}
