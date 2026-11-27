"""Persistent, staged planning of one coherent book, using stable author-owned records."""
import copy
import json
import math
import threading
import time

from .logic import AppError, digest, dump, now, require, uid
from .plan_completion import FIELDS, validate_completion
from .task_budget import merge_budget, refresh_budget, budget_summary, valid_budget
from .usage import aggregate_usage
from .network_retry import transient_model_error
from .world import CHARACTER_FIELDS, WORLD_FIELDS, validate_world, world_defaults
from .character_planning import add_characters, link_text_characters
from .story_scope import has_chapter_stages, use_outline_scope
from .chapter_segments import covered, estimate_chapters, segment_stage, segment_request, apply_segments

TABLES = {'book': 'contract', 'world': 'world_bible', 'map': 'world_map', 'character': 'characters',
          'location': 'locations', 'route': 'routes', 'volume': 'volumes', 'unit': 'units',
          'chapter': 'plans', 'milestone': 'milestones'}


def blank(value):
    return value is None or isinstance(value, str) and (not value.strip() or value in ('待补充', '待定', '待规划', '未命名章节') or value.endswith('· 待规划') or value.endswith('· 待定'))


def record_for(state, kind, record_id):
    if kind in ('book', 'world', 'map'):
        return state[TABLES[kind]]
    rows = state['world_map'][TABLES[kind]] if kind in ('location', 'route') else state[TABLES[kind]]
    return next(r for r in rows if r['id'] == record_id)


def planning_counts(state, config):
    vid = config.get('volume_id') if config.get('scope') == 'volume_segments' else None
    return {'volumes': 1 if vid else len(state['volumes']),
            'units': sum(not vid or u['volume_id'] == vid for u in state['units']),
            'plans': sum(not vid or p['volume_id'] == vid for p in state['plans']),
            'characters': len(state['characters']) + len(state.get('_observed_characters', []))}


def planning_view(state, config):
    """Exclude superseded fine outlines only for an explicit from-start replan."""
    if not config.get('restart_from_beginning'):
        return state
    view = copy.deepcopy(state)
    view['plans'] = []
    view['chapters'] = []
    view['world_day'] = 0
    return view


def planning_observations(state, people):
    """Ignore legacy temporary aliases of a unique author-owned character.

    The saved manuscript and its evidence keep their original IDs. Only this
    planning projection resolves a derived alias to the existing profile.
    Ambiguous names and independent stable IDs remain visible for validation.
    """
    ids = {p['id'] for p in state['characters']}
    names = {}
    for person in state['characters']:
        names.setdefault(person['name'], []).append(person['id'])
    return [copy.deepcopy(p) for p in people if p['id'] not in ids
            and not (p.get('derived_from_text') and p['id'].startswith(('new_', 'entity_'))
                     and len(names.get(p['name'], [])) == 1)]


def scaffold(state, config, chapter_entries=(), current_characters=()):
    state = world_defaults(copy.deepcopy(state))
    observed = planning_observations(state, current_characters)
    state['_observed_characters'] = observed
    existing_lead = state['contract']['protagonist_id'] or (observed[0]['id'] if observed else None)
    # Fold previously recorded automatic plans back into the same visible catalog.
    for entry in chapter_entries:
        plan = entry.get('plan')
        if plan and entry.get('chapter_id') and not any(p.get('chapter_id') == entry['chapter_id'] or p['id'] == plan.get('id') for p in state['plans']):
            state['plans'].append(dict(copy.deepcopy(plan), id=uid('plan'), chapter_id=entry['chapter_id']))
    if not state['contract']['protagonist_id']:
        state['contract']['protagonist_id'] = existing_lead or (state['characters'][0]['id'] if state['characters'] else '')
    atlas = state['world_map']
    columns = max(2, math.ceil(math.sqrt(config['location_count'])))
    for i in range(len(atlas['locations']), config['location_count']):
        atlas['locations'].append({'id': uid('place'), 'name': '', 'description': '', 'x': 10 + (i % columns) * 80 / (columns - 1), 'y': 10 + (i // columns) * 80 / (columns - 1)})
    # Routes are explicit proposed connections; they never silently alter existing geography.
    if not atlas['routes'] and len(atlas['locations']) > 1:
        for a, b in zip(atlas['locations'], atlas['locations'][1:]):
            atlas['routes'].append({'id': uid('route'), 'from_id': a['id'], 'to_id': b['id'], 'label': '', 'travel': ''})
    stages = []

    def stage(label, rows, force=False):
        targets = []
        for kind, row, fields in rows:
            for key, caption in fields.items():
                replace = force or config.get('replace_planning') and kind in ('book', 'world', 'map', 'volume', 'milestone')
                if config.get('restart_from_beginning') and kind in ('location', 'route') and key != 'name':
                    replace = True
                if not replace and not blank(row.get(key)):
                    continue
                lock = {'day': 'time', 'core_event': 'core_event', 'participation': 'participation', 'outcome': 'outcome'}.get(key)
                if kind == 'milestone' and lock and row.get('locks', {}).get(lock):
                    continue
                rid = row.get('id', kind)
                targets.append({'key': f'{kind}:{rid}:{key}', 'kind': kind, 'target_id': rid, 'field': key,
                                'label': caption, 'owner_title': row.get('title') or row.get('name') or kind, 'before': row.get(key)})
        for start in range(0, len(targets), 80):
            suffix = f'（第 {start//80+1} 组）' if len(targets) > 80 else ''
            stages.append({'label': label + suffix, 'targets': targets[start:start+80]})

    stage('世界观、地图与人物', [('world', state['world_bible'], WORLD_FIELDS), ('map', atlas, {'summary': '总地图说明'})]
          + [('location', r, {'name': '地点名称', 'description': '位置、环境、势力与剧情作用'}) for r in atlas['locations']]
          + [('route', r, {'label': '通行方式与地理联系', 'travel': '距离、路程及限制'}) for r in atlas['routes']]
          + [('character', r, CHARACTER_FIELDS) for r in state['characters']])
    if not stages and not state['characters'] and not observed:
        stages.append({'label':'当前剧情需要的人物','targets':[]})
    stage('全书方向', [('book', state['contract'], FIELDS['book'])])
    for volume in sorted(state['volumes'], key=lambda v: v['seq']):
        vid = volume['id']
        units = [u for u in state['units'] if u['volume_id'] == vid]
        if not units:
            units = [{'id': uid('unit'), 'volume_id': vid, 'title': '', 'seq': 1, 'status': '候选', 'chapter_range': ''}]
            state['units'].extend(units)
        milestones = [m for m in state['milestones'] if m['volume_id'] == vid]
        volume_fields = dict(FIELDS['volume'], title='卷名')
        if config.get('replace_planning'):
            volume_fields.update(target_chars='本卷目标字数（按全书分配，正整数）',chapter_count_estimate='本卷预计章数（正整数，与篇幅分配相符）')
        stage(f'第 {volume["seq"]} 卷的因果与衔接', [('volume', volume, volume_fields)]
              + [('milestone', m, {'title': '主要事件', 'core_event': '核心事件', 'cause': '世界侧原因', 'world_requirements': '世界前提',
                                  'participation': '人物如何介入', 'outcome': '结果', 'aftermath': '持续后果',
                                  **({'day':'事件时间（内部起点后的天数，填写纯数字；按本卷年/月跨度换算）'} if config.get('replace_planning') else {})}) for m in milestones])
        if config.get('replace_planning') or not covered(units, estimate_chapters(state, volume)):
            stages.append(segment_stage(volume, replace=bool(config.get('replace_planning'))))
    if stages:
        # Resolve the cast only after the actual volume/range results exist.
        # Expand at execution time so characters created by later stages are
        # included; an ordinary fill preserves authored, non-empty arcs.
        stages.append({'kind': 'character_alignment', 'label': '按最终卷纲核对人物经历', 'targets': [],
                       'initial_ids': [c['id'] for c in state['characters']],
                       'eligible_ids': [c['id'] for c in state['characters'] if blank(c.get('planned_arc'))]})
    return state, stages


def character_alignment_stages(state, people, replace=False):
    """Split cast groups when sharing the bounded packet would lose events."""
    from .planning_references import planning_references
    stages = []

    def append_group(group):
        targets = []
        for c in group:
            fields = [('planned_arc', '最终卷纲中的人物经历与登场阶段')]
            if replace or blank(c.get('first_appearance')):
                fields.append(('first_appearance', '最终方案中的首次登场阶段或候选登场条件'))
            targets.extend({'key': f'character:{c["id"]}:{field}', 'kind': 'character', 'target_id': c['id'],
                            'field': field, 'label': label, 'owner_title': c['name'], 'before': c.get(field, '')}
                           for field, label in fields)
        refs = planning_references({'workspace':state, 'contract':state.get('contract', {}),
                                    'planning_stage_kind':'character_alignment'}, targets)
        if len(group) > 1 and any(not c['complete'] for c in refs['character_coverage']):
            middle = len(group) // 2
            append_group(group[:middle])
            append_group(group[middle:])
            return
        stages.append({'kind': 'character_alignment', 'expanded': True, 'targets': targets,
                       'label': '按最终卷纲核对人物经历（第 %s 组）' % (len(stages) + 1)})

    for start in range(0, len(people), 8):
        append_group(people[start:start+8])
    return stages


def expand_character_alignment(payload):
    step = payload['step']
    if step >= len(payload['stages']): return False
    stage = payload['stages'][step]
    if stage.get('kind') != 'character_alignment' or stage.get('expanded'): return False
    eligible, initial = set(stage.get('eligible_ids', [])), set(stage.get('initial_ids', []))
    people = [c for c in payload['working_state']['characters']
              if payload['config'].get('replace_planning') or c['id'] in eligible or c['id'] not in initial]
    stages = character_alignment_stages(payload['working_state'], people, bool(payload['config'].get('replace_planning')))
    payload['stages'][step:step+1] = stages
    return True


def scene_names(value):
    return [n.strip() for n in value.replace('、', ',').replace('，', ',').split(',') if n.strip()]


def apply_fills(state, targets, output, context=None):
    validate_completion(output, targets)
    # Also repair a persisted planning projection before replaying an already
    # paid response. The model did not create these legacy duplicate aliases.
    state['_observed_characters'] = planning_observations(state, state.get('_observed_characters', []))
    values = {v['key']: v['value'] for v in output['fills']}
    references = []
    for target in targets:
        if target['field'] == 'scene_lines':
            for line in values[target['key']].splitlines():
                fields = [part.strip() for part in line.split('|')]
                if len(fields) == 4: references.extend(scene_names(fields[3]))
    if context: link_text_characters(state, context, references)
    aliases = add_characters(state, output.get('new_characters', []), '随对应卷章剧情登场',
                             update_plan_pov=any(t['kind'] == 'chapter' for t in targets))
    people = state['characters'] + state.get('_observed_characters', [])
    for target in targets:
        row = record_for(state, target['kind'], target['target_id'])
        row[target['field']] = values[target['key']]
        if target['kind'] == 'milestone' and target['field'] == 'day':
            try: value = float(values[target['key']])
            except (ValueError, TypeError): value = -1
            require(math.isfinite(value) and value >= 0, 'INVALID_PLANNING_OUTPUT', '事件时间需要可换算的非负数字。', 502)
            row['day'] = value
        if target['kind'] == 'volume':
            if target['field'] in ('target_chars','chapter_count_estimate'):
                try: value = float(values[target['key']])
                except (ValueError, TypeError): value = 0
                require(math.isfinite(value) and value>0 and value.is_integer(), 'INVALID_PLANNING_OUTPUT', '本卷目标字数与预计章数需要正整数。', 502)
                row[target['field']] = int(value)
            alias = {'summary':'core_event', 'opening':'cause', 'ending':'outcome', 'handoff':'aftermath'}.get(target['field'])
            if alias and alias in row: row[alias] = values[target['key']]
        if target['field'] == 'scene_lines':
            scenes = []
            for line in values[target['key']].splitlines():
                fields = [part.strip() for part in line.split('|')]
                require(len(fields) == 4 and all(fields[:3]), 'INVALID_PLANNING_OUTPUT', '场景请按名称、目的、地点、人物四列填写。', 502)
                names = scene_names(fields[3])
                participants, unresolved = [], []
                for name in names:
                    matches = {c['id'] for c in people if c['name'] == name or c['id'] == aliases.get(name, name)}
                    if len(matches) != 1: unresolved.append(name)
                    else: participants.extend(matches)
                require(not unresolved, 'INVALID_PLANNING_OUTPUT', '场景人物尚未匹配：'+'、'.join(unresolved)+'。请沿用已有姓名或标识；新人物需补充剧情职责与登场原因。', 502,
                        details={'unmatched_participants':unresolved, 'target_key':target['key'],
                                 'available_characters':[{'id':c['id'],'name':c['name']} for c in people]})
                scenes.append({'id': uid('scene'), 'title': fields[0], 'purpose': fields[1], 'setting': fields[2],
                               'participants': list(dict.fromkeys(participants))})
            row['scenes'] = scenes
    observed_names = {c['name'] for c in state.get('_observed_characters', [])}
    require(not any(c['name'] in observed_names for c in state['characters']), 'INVALID_PLANNING_OUTPUT', '正文中已登场的人物请沿用原标识，不要另建同名人物。', 502)


def apply_stage_output(payload, output):
    stage = payload['stages'][payload['step']]
    candidate = copy.deepcopy(payload['working_state'])
    if stage.get('kind') == 'chapter_segments':
        # From-start candidates may intentionally be shorter than the old
        # manuscript. Validate against the planning view, retaining prose.
        view = planning_view(candidate, payload.get('config', {}))
        apply_segments(view, stage, output)
        candidate['units'], candidate['volumes'] = view['units'], view['volumes']
    else:
        if stage.get('kind') == 'character_alignment':
            require(not output.get('new_characters'), 'INVALID_PLANNING_OUTPUT', '人物对齐只核对现有角色，不另建人物。', 502)
        apply_fills(candidate, stage['targets'], output, payload['context'])
    payload['working_state'] = candidate
    payload['counts'] = planning_counts(candidate, payload.get('config', {}))
    payload['summaries'].append(output['summary'])
    payload['step'] += 1
    payload.pop('last_output_error', None)


def reuse_stage_output(payload):
    """Replay only a response belonging to this exact unfinished stage."""
    step = payload['step']; output = payload.get('last_output')
    if step >= len(payload['stages']) or payload.get('active_call'): return False
    marker = payload.get('last_output_stage')
    candidates = [output] if output and (marker==step or marker is None and any(a.get('stage')==step and not a.get('error') for a in payload.get('attempts',[]))) else []
    # A stricter old validator may have rejected an otherwise complete paid response.
    # Revalidate the exact stage against the current schema before spending another call.
    from .model_api import ModelAPI
    for attempt in reversed(payload.get('attempts', [])):
        if attempt.get('stage') != step: continue
        response = ((attempt.get('error') or {}).get('details') or {}).get('response')
        if not isinstance(response,dict): continue
        try: candidates.append(ModelAPI.response_object(response, task='planning'))
        except AppError: continue
    for output in candidates:
        try: apply_stage_output(payload, output)
        except AppError as error:
            payload['last_output_error'] = error.as_dict()
            continue
        payload.pop('error', None)
        payload.update(last_output=output,last_output_stage=step)
        return True
    return False


def upgrade_replan_stages(payload):
    """Add allocation fields to not-yet-started stages of an older replan."""
    if not payload.get('config',{}).get('replace_planning'): return
    state=payload['working_state']
    for index,stage in enumerate(payload['stages']):
        if index<=payload['step'] or stage.get('kind')=='chapter_segments':continue
        ids={t['target_id'] for t in stage['targets'] if t['kind']=='volume'}
        keys={t['key'] for t in stage['targets']}
        for volume in state['volumes']:
            if volume['id'] not in ids:continue
            for field,label in (('target_chars','本卷目标字数（按全书分配，正整数）'),('chapter_count_estimate','本卷预计章数（正整数，与篇幅分配相符）')):
                key='volume:'+volume['id']+':'+field
                if key not in keys:stage['targets'].append({'key':key,'kind':'volume','target_id':volume['id'],'field':field,'label':label,'owner_title':volume['title'],'before':volume.get(field)})


class StoryWorkspaceService:
    def __init__(self, store, provider):
        self.store, self.provider = store, provider
        self.threads = set()

    def get(self, pid, bid, task_id):
        with self.store.connect() as db:
            self.store.branch(db, pid, bid)
            row = self.store.one(db, 'SELECT * FROM story_jobs WHERE id=? AND project_id=? AND branch_id=?', (task_id, pid, bid))
        return dict(json.loads(row['payload']), id=row['id'], status=row['status'])

    def list(self, pid, bid, compact=False):
        with self.store.connect() as db:
            self.store.branch(db, pid, bid)
            ids = [r[0] for r in db.execute("SELECT id FROM story_jobs WHERE project_id=? AND branch_id=? AND status!='deleted' ORDER BY created_at DESC", (pid, bid))]
        return [self.public(self.get(pid, bid, i), compact) for i in ids]

    @staticmethod
    def public(data, compact=False):
        scope_info = {'planning_depth': data.get('config', {}).get('planning_depth', 'chapters'),
                      'planning_scope': data.get('config', {}).get('scope', 'all'),
                      'can_reduce_scope': data.get('status') == 'paused' and has_chapter_stages(data),
                      'scope_change': data.get('scope_change')}
        if compact:
            return {**scope_info, **{k:data.get(k) for k in ('id','status','step','progress','counts','usage','error','budget','auto_apply','base_head','applied_head')},
                    'budget_info': budget_summary(data), 'stage_count': len(data.get('stages',[])), 'has_result': bool(data.get('step') and data.get('working_state'))}
        result = {**scope_info, **{k: v for k, v in data.items() if k not in ('working_state', 'context', 'model_routes', 'last_output', 'scope_history')}}
        result['budget_info'] = budget_summary(data)
        if data.get('step') and data.get('working_state'):
            state = data['working_state']
            result['result'] = {k: state.get(k) for k in ('world_bible', 'world_map', 'volumes', 'units', 'plans', 'characters', 'milestones')}
            result['result']['book'] = {k: state['contract'].get(k) for k in ('title', 'story_outline', 'ending')}
            result['result']['characters'] = state['characters'] + state.get('_observed_characters', [])
        return result

    def prepare(self, pid, bid, data):
        # Older clients may still send chapter-count switches. Whole-work
        # planning now always stops at book, volume and plot-unit outlines.
        config = {'planning_depth': 'outline'}
        require(isinstance(data.get('replace_planning',False),bool), 'INVALID_INPUT', '请选择补全或重新规划。')
        config['replace_planning'] = data.get('replace_planning',False)
        restart = data.get('restart_from_beginning', False)
        require(isinstance(restart, bool), 'INVALID_INPUT', '请选择是否从开篇重做规划。')
        require(not restart or config['replace_planning'] and data.get('scope') in (None, 'all'),
                'INVALID_PLANNING_SCOPE', '从开篇重做适用于整部作品的重新规划。')
        config['restart_from_beginning'] = restart
        for key, default in (('location_count', 6),):
            value = data.get(key, default)
            require(isinstance(value, int) and not isinstance(value, bool) and value > 0, 'INVALID_INPUT', '数量请填写正整数。')
            config[key] = value
        snap = self.store.snapshot(pid, bid)
        require(snap['branch']['head'] == data.get('expected_head'), 'STALE_HEAD', '资料已有更新，请刷新后重新规划。', 409)
        context = self.store.context(pid, bid)
        require(context['base_commit'] == snap['branch']['head'], 'STALE_HEAD', '资料已有更新，请刷新后重新规划。', 409)
        basis = copy.deepcopy(snap['state'])
        basis['_observed_characters'] = snap['current_characters']
        if data.get('scope') == 'volume_segments':
            volume = next((v for v in basis['volumes'] if v['id'] == data.get('volume_id')), None)
            require(volume, 'INVALID_VOLUME', '请选择当前作品的卷。')
            count = estimate_chapters(basis, volume, data.get('chapter_count'))
            config.update(scope='volume_segments', volume_id=volume['id'], chapter_count=count)
            working, stages = basis, [segment_stage(volume, count, replace=True)]
        else:
            require(data.get('scope') in (None, 'all'), 'INVALID_PLANNING_SCOPE', '请选择整部作品或本卷章段。')
            link_text_characters(basis, context)
            working, stages = scaffold(basis, config, snap['chapter_planning'], snap['current_characters'])
        return {'base_head': snap['branch']['head'], 'config': config, 'working_state': working, 'stages': stages,
                'step': 0, 'notes': str(data.get('notes', '')), 'attempts': [], 'summaries': [],
                'counts': planning_counts(working, config),
                'context': context}

    def start(self, pid, bid, data):
        key = data.get('idempotency_key')
        require(isinstance(key, str) and 0 < len(key) <= 160, 'INVALID_INPUT', '请重新发起规划。')
        request_hash = digest(data)
        with self.store.connect() as db:
            old = db.execute('SELECT * FROM story_jobs WHERE project_id=? AND idempotency_key=?', (pid, key)).fetchone()
            if old:
                require(old['branch_id'] == bid and old['request_hash'] == request_hash, 'IDEMPOTENCY_CONFLICT', '规划请求已变化。', 409)
                return {'id': old['id'], 'status': old['status']}
        payload = self.prepare(pid, bid, data)
        budget = data.get('budget', 1)
        require(isinstance(budget, (int, float)) and not isinstance(budget, bool) and math.isfinite(budget) and budget > 0,
                'INVALID_BUDGET', '请填写大于零的总预算。')
        self.provider.require_tasks(['planning'])
        payload.update(budget=budget, auto_apply=data.get('auto_apply', data.get('scope') != 'volume_segments') is True, model_routes=self.provider.route_snapshot(['planning']))
        with self.store.transaction() as db:
            self.store.assert_head(self.store.branch(db, pid, bid), payload['base_head'])
            require(not db.execute("SELECT 1 FROM story_jobs WHERE project_id=? AND branch_id=? AND status='running'", (pid, bid)).fetchone(),
                    'PLANNING_BUSY', '本分支的一键规划正在进行。', 409)
            require(not db.execute("SELECT 1 FROM runs WHERE project_id=? AND branch_id=? AND status='running'", (pid, bid)).fetchone(),
                    'WRITING_BUSY', '本分支正在写作，请完成或暂停后再统一规划。', 409)
            task_id = uid('story')
            db.execute('INSERT INTO story_jobs VALUES(?,?,?,?,?,?,?,?,?)', (task_id, pid, bid, key, request_hash, 'running', dump(payload), now(), now()))
        self.submit(pid, bid, task_id)
        return {'id': task_id, 'status': 'running'}

    def submit(self, pid, bid, task_id):
        t = threading.Thread(target=self.run, args=(pid, bid, task_id), daemon=True, name='narra-story-planning')
        self.threads.add(t); t.start()

    def save(self, pid, bid, task_id, payload, status='running'):
        with self.store.transaction() as db:
            self.store.branch(db, pid, bid)
            merge_budget(db, 'story', task_id, payload)
            changed = db.execute("UPDATE story_jobs SET payload=?,status=?,updated_at=? WHERE id=? AND status='running'", (dump(payload), status, now(), task_id)).rowcount
            require(changed, 'TASK_CANCELLED', '规划已停止，已完成的阶段保留。', 409)

    def run(self, pid, bid, task_id):
        payload = self.get(pid, bid, task_id)
        try:
            with self.provider.using_routes(payload['model_routes']):
                while payload['step'] < len(payload['stages']):
                    with self.store.connect() as db:
                        branch = self.store.branch(db, pid, bid)
                        require(branch['head'] == payload['base_head'], 'STALE_PLANNING_CONTEXT', '作品资料已经更新，已完成的规划保留；请基于最新资料重新规划。', 409)
                    if expand_character_alignment(payload):
                        self.save(pid, bid, task_id, payload)
                        continue
                    if reuse_stage_output(payload):
                        payload['progress'] = '已复用保存结果：' + payload['stages'][payload['step']-1]['label']
                        self.save(pid, bid, task_id, payload)
                        continue
                    cfg = self.provider.config('planning')
                    stage = payload['stages'][payload['step']]
                    context = copy.deepcopy(payload['context'])
                    state = payload['working_state']
                    if payload['config'].get('scope') != 'volume_segments':
                        link_text_characters(state, payload['context'])
                    view = planning_view(state, payload['config'])
                    context.update(planning_mode='story_workspace', workspace=view, contract=view['contract'],
                                   planning_catalog={k: view[k] for k in ('volumes', 'units', 'plans', 'milestones')},
                                   author_character_profiles=state['characters'], world_bible=state['world_bible'], world_map=state['world_map'])
                    context['replace_planning'] = bool(payload['config'].get('replace_planning'))
                    context['planning_characters'] = [{'id':c['id'], 'name':c['name'], 'status':c.get('introduction_status','recorded')}
                                                      for c in state['characters'] + state.get('_observed_characters', [])]
                    from .planning import planning_context
                    target_ids = {t.get('target_id') for t in stage['targets']}
                    volume_id = stage.get('volume_id') or next((v['id'] for v in state['volumes'] if v['id'] in target_ids), None)
                    volume_id = volume_id or next((u['volume_id'] for u in state['units'] if u['id'] in target_ids), None)
                    plan = dict(context.get('plan', {}), volume_id=volume_id or context.get('plan', {}).get('volume_id') or state['volumes'][0]['id'])
                    plan.pop('seq', None); plan.pop('chapter_id', None)
                    if payload['config'].get('restart_from_beginning'):
                        plan = {'seq': 1, 'volume_id': plan['volume_id'], 'pov': state['contract'].get('protagonist_id'),
                                'world_start': 0, 'world_end': 0}
                        # The bounded memory layer resolves the pre-chapter-1
                        # character/fact view. Published text stays untouched.
                        context.update(world_day=0, revision_task={'chapter_seq': 1},
                                       structural_revision={'scope': 'whole_book_from_start', 'instruction': payload['notes']})
                        context.pop('memory_selection', None)
                    context.update(plan=plan, story_planning=planning_context(view, plan))
                    if stage.get('kind') == 'chapter_segments':
                        context['chapter_segment_request'] = segment_request(view, stage)
                    context['planning_stage_kind'] = stage.get('kind', 'fields')
                    if payload.get('last_output_error'):
                        context['format_retry'] = {'message':payload['last_output_error']['message'], 'details':payload['last_output_error'].get('details')}
                    context['workspace_instruction'] = '本次只规划世界观、地图、必要人物、全书主线、各卷走向和剧情单元。本阶段只填 fill_targets，不展开逐章标题、逐章场景或整卷章节细纲；章节细纲留到实际写该章之前生成。把篇幅分配、张弛、转折、伏笔与兑现安排在全书、卷和单元层面。使用 fill_targets 和 story_planning 的稳定标识，关联 story_memory.characters、facts 与 world_map；已有事实以当前分支记忆为准，规划尚未发生。地点、人物目标、势力冲突与每卷事件互相对应。'
                    context['workspace_instruction'] += '人物随剧情需要逐步扩展，没有人数指标。优先让已有角色承担合理职责；开篇只确定当前必要的核心人物，远期尚不确定的角色先写职责与登场条件。当前卷或章节确需一个具名新人物时，可在 fills 之外返回 new_characters:[{name,role,entrance_reason,first_appearance,goal,long_goal,belief,location,boundary,voice,planned_arc}]，说明不可由已有角色承担的剧情需要及具体登场阶段；scene_lines 可使用本次新增姓名。不需要时返回空数组。新档案只是计划，正文出现有原文依据后才成为已登场状态。'
                    if stage.get('kind') == 'chapter_segments':
                        context['workspace_instruction'] = '本阶段只按 chapter_segment_request 安排当前卷的连续章段，返回 summary 和 chapter_segments，fills 为空数组。参考本卷大纲、前后卷衔接和记忆，沿用已有单元标识。不生成逐章细纲，不改写已有正文。后续新人物先写剧情职责与登场条件，实际写到时再建档。'
                    elif any(t['kind']=='book' for t in stage['targets']):
                        context['workspace_instruction'] += '本阶段写全书主要发展阶段及每卷主事件、成长和时期分配的简明总览。每卷详细事件和章段安排将在后续阶段分别保存，这里不重复写各卷的全部章段。'
                    elif any(t['kind']=='volume' for t in stage['targets']):
                        context['workspace_instruction'] += '本卷字数和预计章数按已选全书路线分配并填入相应数值字段。summary 概述本卷独立故事，各字段只写自己的具体内容，不在多个字段重复整卷细纲；粗略章段另有下一阶段，不在 summary 重复列出每个章段。'
                    elif stage.get('kind') == 'character_alignment':
                        context['workspace_instruction'] = '各卷和章段已完成。本阶段按 planning_references 中的最终安排核对人物 planned_arc 和 first_appearance，保持身份、性格、知情与作者锁定经历。卷纲和章段中明确的登场、信息来源、行动、离场、时间及关系结果优先于旧 planned_arc。先看 character_coverage：引用未完整时，缺少某段材料不证明那段经历未安排；只撤去有明确新安排证明已被替代或互斥的旧经历，未覆盖的具体事项保留为待核对，不反过来要求正文回避卷纲已有事件。已明确不安排的人物标明远期候选及登场条件，不为凑出场强加剧情。只更新列出的字段，不另造卷纲、人物或已发生事实。摘要说明消除了哪些不一致。'
                    if payload['config'].get('restart_from_beginning'):
                        context['workspace_instruction'] += '作者明确要求从开篇重新设计全书。当前旧正文、旧章节细纲和 before 中的旧方案是待替换版本，不作为必须重演的事实或结果；从作者的作品起点、题材、主角身份和明确锁定条件出发，依据已生成的新全书方向设计后续阶段。保留稳定标识。人物旧 planned_arc 可以重构，候选人物不必全部上场；本任务仅更新规划，不修改任何正文。'
                    failure = 0
                    while True:
                        reservation = self.provider.estimate({'context': context, 'fill_targets': stage['targets'], 'author_instruction': payload['notes']},
                                                             task='planning', max_output_tokens=self.provider.output_limit('planning'), system=self.provider.planning_completion_prompt(context))
                        refresh_budget(self.store, 'story', task_id, payload)
                        spent = sum(a['usage'].get('cost') if a['usage'].get('cost') is not None else a.get('reservation', 0) for a in payload['attempts'])
                        require(reservation is not None and spent + reservation <= payload['budget'], 'BUDGET_LIMIT_REACHED', '一键规划达到本次预算；已完成阶段已保留，可增加预算后继续。', 409)
                        payload.update(active_call={'reservation': reservation, 'connection': self.provider.identity(cfg)}, progress=stage['label'])
                        self.save(pid, bid, task_id, payload)
                        try:
                            output, usage = self.provider.complete_planning(context, stage['targets'], payload['notes'])
                        except AppError as error:
                            details = error.details if isinstance(error.details, dict) else {}
                            usage = details.get('usage') or {**self.provider.identity(cfg), 'cost': None, 'cost_is_estimate': True}
                            payload['attempts'].append({'stage': payload['step'], 'usage': usage, 'reservation': reservation, 'error': error.as_dict()})
                            payload['active_call'] = None
                            payload['usage'] = aggregate_usage(payload)
                            self.save(pid, bid, task_id, payload)
                            retryable = transient_model_error(error) or error.code in ('INVALID_MODEL_OUTPUT', 'INVALID_PLANNING_OUTPUT', 'INVALID_CHAPTER_PACING')
                            limit = int(cfg.get('network_retry_limit', 3) if transient_model_error(error) else cfg.get('output_retry_limit', 3))
                            if not retryable or failure >= limit:
                                raise
                            failure += 1
                            context['format_retry'] = {'message': error.message,
                                'instruction': '校正输出格式，保留已有作品与人物世界约束，严格复制本次 fill_targets.key，逐一返回本阶段全部字段。'}
                            time.sleep(min(failure, 3))
                            continue
                        payload['attempts'].append({'stage': payload['step'], 'usage': usage, 'reservation': reservation})
                        payload['usage'] = aggregate_usage(payload)
                        payload['active_call'] = None
                        payload['last_output'] = output
                        payload['last_output_stage'] = payload['step']
                        self.save(pid, bid, task_id, payload)
                        try:
                            apply_stage_output(payload, output)
                        except AppError as error:
                            payload['last_output_error'] = error.as_dict()
                            self.save(pid, bid, task_id, payload)
                            if failure >= int(cfg.get('output_retry_limit', 3)): raise
                            failure += 1
                            context['format_retry'] = {'message': error.message, 'details':error.details,
                                                       'instruction': '按错误说明修正本阶段输出。章段需覆盖预计章数并保留已有单元标识；人物沿用资料中的姓名或标识，必要的新人物补充登场原因。返回完整本阶段结果。'}
                            continue
                        self.save(pid, bid, task_id, payload)
                        break
                validate_world(payload['working_state']['world_bible'], payload['working_state']['world_map'])
                self.save(pid, bid, task_id, payload, 'completed')
            if payload['auto_apply']:
                self.apply(pid, bid, task_id, payload['base_head'])
        except AppError as error:
            payload['error'] = error.as_dict()
            with self.store.transaction() as db:
                merge_budget(db, 'story', task_id, payload)
                db.execute("UPDATE story_jobs SET payload=?,status='paused',updated_at=? WHERE id=? AND status IN ('running','completed')", (dump(payload), now(), task_id))
        except Exception:
            payload['error'] = {'code': 'STORY_PLANNING_ERROR', 'message': '一键规划中断，已完成阶段保留，可以继续。'}
            with self.store.transaction() as db:
                merge_budget(db, 'story', task_id, payload)
                db.execute("UPDATE story_jobs SET payload=?,status='paused',updated_at=? WHERE id=? AND status='running'", (dump(payload), now(), task_id))
        finally:
            self.threads.discard(threading.current_thread())

    def repair_saved_stage(self, pid, bid, task_id):
        """Repair one paused checkpoint locally, leaving execution and publication paused."""
        with self.store.transaction() as db:
            branch = self.store.branch(db, pid, bid)
            row = self.store.one(db, 'SELECT * FROM story_jobs WHERE id=? AND project_id=? AND branch_id=?', (task_id, pid, bid))
            require(row['status'] == 'paused', 'TASK_BUSY', '请等待规划停止后再恢复保存结果。', 409)
            payload = json.loads(row['payload'])
            require(payload['base_head'] == branch['head'], 'STALE_PLANNING_CONTEXT', '作品已有更新，原规划结果保留。', 409)
            before = payload['step']
            if not reuse_stage_output(payload): return {'id':task_id, 'repaired':False, 'step':before}
            payload['progress'] = '已恢复：' + payload['stages'][before]['label'] + '；可继续下一阶段'
            payload.setdefault('checkpoint_repairs', []).append({'from_step':before, 'to_step':payload['step'], 'at':now(), 'source':'saved_response'})
            db.execute('UPDATE story_jobs SET payload=?,updated_at=? WHERE id=?', (dump(payload), now(), task_id))
            return {'id':task_id, 'repaired':True, 'step':payload['step']}

    def apply(self, pid, bid, task_id, head):
        with self.store.transaction() as db:
            row = self.store.one(db, 'SELECT * FROM story_jobs WHERE id=? AND project_id=? AND branch_id=?', (task_id, pid, bid))
            payload = json.loads(row['payload'])
            branch, _ = self.store.read_state(db, pid, bid)
            if row['status'] == 'applied':
                return {'head': payload['applied_head'], 'already_applied': True}
            require(branch['head'] == payload['base_head'], 'STALE_PLANNING_CONTEXT', '生成期间作品已有更新，结果已保留。请基于最新资料重新规划。', 409)
            self.store.assert_head(branch, head)
            require(row['status'] in ('completed', 'paused') and payload['step'] == len(payload['stages']), 'PLANNING_NOT_READY', '规划尚未完成。', 409)
            require(head == payload['base_head'], 'STALE_PLANNING_CONTEXT', '生成期间作品已有更新，结果已保留。请基于最新资料重新规划。', 409)
            state = copy.deepcopy(payload['working_state']); state.pop('world_status', None)
            state.pop('_observed_characters', None)
            validate_world(state['world_bible'], state['world_map'])
            state['plan_version'] += 1
            message = '更新本卷章段安排' if payload.get('config', {}).get('scope') == 'volume_segments' else '一键规划：世界、人物与全书剧情同步'
            new_head = self.store._commit(db, pid, bid, state, message, head)
            payload.update(applied_head=new_head); payload.pop('error', None)
            db.execute("UPDATE story_jobs SET status='applied',payload=?,updated_at=? WHERE id=?", (dump(payload), now(), task_id))
            return {'head': new_head}

    def control(self, pid, bid, task_id, action, data):
        submit = False
        with self.store.transaction() as db:
            branch = self.store.branch(db, pid, bid)
            row = self.store.one(db, 'SELECT * FROM story_jobs WHERE id=? AND project_id=? AND branch_id=?', (task_id, pid, bid))
            payload = json.loads(row['payload'])
            if action == 'cancel':
                require(row['status'] not in ('applied', 'deleted'), 'INVALID_OPERATION', '这份规划已经保存或移除。')
                db.execute("UPDATE story_jobs SET status='cancelled',updated_at=? WHERE id=?", (now(), task_id))
                status = 'cancelled'
            elif action == 'outline':
                require(row['status'] in ('paused', 'completed'), 'TASK_BUSY', '请在规划停止后调整范围。', 409)
                base = self.store.one(db, 'SELECT state FROM commits WHERE id=? AND project_id=?', (payload['base_head'], pid))
                changed = use_outline_scope(payload, json.loads(base['state'])['plans'])
                status = row['status']
                if changed:
                    status = 'completed' if payload['step'] == len(payload['stages']) else 'paused'
                    if status == 'completed': validate_world(payload['working_state']['world_bible'], payload['working_state']['world_map'])
                    db.execute('UPDATE story_jobs SET status=?,payload=?,updated_at=? WHERE id=?', (status, dump(payload), now(), task_id))
            else:
                require(action == 'resume' and row['status'] == 'paused', 'INVALID_OPERATION', '请选择已暂停的规划任务。')
                require(branch['head'] == payload['base_head'], 'STALE_PLANNING_CONTEXT', '作品已有更新，请重新规划。', 409)
                require(not db.execute("SELECT 1 FROM runs WHERE project_id=? AND branch_id=? AND status='running'", (pid,bid)).fetchone(), 'WRITING_BUSY', '请先完成或暂停正在进行的写作。', 409)
                require(not db.execute("SELECT 1 FROM story_jobs WHERE project_id=? AND branch_id=? AND status='running'", (pid,bid)).fetchone(), 'PLANNING_BUSY', '已有规划正在进行。', 409)
                budget = data.get('budget', payload['budget'])
                require(isinstance(budget, (int, float)) and math.isfinite(budget) and budget > 0, 'INVALID_BUDGET', '请填写有效预算。')
                payload['budget'] = max(payload['budget'], valid_budget(budget)); payload.pop('error', None)
                upgrade_replan_stages(payload)
                base = self.store.one(db, 'SELECT state FROM commits WHERE id=? AND project_id=?', (payload['base_head'], pid))
                reduced = use_outline_scope(payload, json.loads(base['state'])['plans'])
                status = 'completed' if reduced and payload['step'] == len(payload['stages']) else 'running'
                if status == 'completed': validate_world(payload['working_state']['world_bible'], payload['working_state']['world_map'])
                db.execute('UPDATE story_jobs SET status=?,payload=?,updated_at=? WHERE id=?', (status, dump(payload), now(), task_id))
                submit = status == 'running'
        if submit: self.submit(pid, bid, task_id)
        return {'id': task_id, 'status': status}

    def recover(self):
        with self.store.transaction() as db:
            for row in db.execute("SELECT * FROM story_jobs WHERE status='running'").fetchall():
                payload = json.loads(row['payload'])
                if payload.get('active_call'):
                    call = payload['active_call']
                    payload['attempts'].append({'stage': payload['step'], 'usage': dict(call['connection'], cost=None), 'reservation': call['reservation']})
                    payload['active_call'] = None
                payload.update(error={'code': 'INTERRUPTED', 'message': '服务重启，已完成阶段保留；继续时从当前阶段开始。'}, usage=aggregate_usage(payload))
                db.execute("UPDATE story_jobs SET status='paused',payload=?,updated_at=? WHERE id=?", (dump(payload), now(), row['id']))
