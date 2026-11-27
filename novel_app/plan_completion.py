"""Durable AI planning completion, restricted to explicitly requested empty fields."""
import copy
import json
import math
import threading

from .logic import AppError, require, uid, now, dump, digest
from .chapter_preparation import valid_tension_curve
from .task_budget import merge_budget, refresh_budget, budget_summary
from .usage import aggregate_usage

FIELDS = {
    'book': {'story_outline': '故事主线', 'ending': '全书终点'},
    'volume': {'summary': '本卷主线', 'opening': '开局与前卷承接', 'turning_point': '关键转折',
               'character_arc': '人物变化', 'ending': '本卷结局', 'handoff': '交给下一卷的线索'},
    'unit': {'goal': '单元目标', 'causal_reason': '行动动机', 'start_state': '开始时的局面',
             'end_state': '结束时的变化', 'handoff': '交给下个单元的线索', 'turning_point': '关键转折', 'pacing': '张弛与余波'},
    'chapter': {'bridge_from': '承接上一章', 'goal': '本章目标', 'turning_point': '关键转折',
                'result': '本章结果', 'next_hook': '留给下一章的行动与悬念', 'pacing':'本章节奏职责',
                'tension_curve':'紧张度变化', 'release':'缓冲与余波', 'payoff':'本章兑现', 'next_rhythm':'前后章节奏衔接'},
}
SCOPE_NAMES = {'all': '全书、卷与剧情单元', 'book': '全书方向', 'volume': '本卷及其剧情单元',
               'unit': '本剧情单元', 'chapter': '本章计划'}
COLLECTIONS = {'volume': 'volumes', 'unit': 'units', 'chapter': 'plans'}
for _kind in ('volume', 'unit'):
    FIELDS[_kind].update(growth_plan='成长与新行动条件', time_span='时期与时间跨度', completion_criteria='阶段完成条件')
FIELD_OPTIONS = {kind: dict(fields, **({'title': '名称'} if kind != 'book' else {})) for kind, fields in FIELDS.items()}
FIELD_OPTIONS['unit']['chapter_range'] = '章节范围'
FIELD_OPTIONS['chapter']['scene_lines'] = '场景安排'


def empty_value(value):
    return value is None or isinstance(value, str) and value.strip() in ('', '待补充', '待定', '待规划')


def collect_targets(state, scope, target_id=None):
    require(scope in SCOPE_NAMES, 'INVALID_PLANNING_SCOPE', '请选择全书、卷、剧情单元或章节。')
    selected = None
    if scope in COLLECTIONS:
        selected = next((r for r in state[COLLECTIONS[scope]] if r['id'] == target_id), None)
        require(selected, 'NOT_FOUND', '所选规划不属于当前作品分支。', 404)
    rows = [('book', dict(state['contract'], id='book'))] if scope in ('all', 'book') else []
    if scope == 'all':
        rows += [(kind, row) for kind, collection in COLLECTIONS.items() if kind != 'chapter' for row in state[collection]]
    elif scope == 'volume':
        rows += [('volume', selected)]
        rows += [(kind, r) for kind, collection in (('unit', 'units'),)
                 for r in state[collection] if r['volume_id'] == target_id]
    elif scope == 'unit':
        rows += [('unit', selected)]
    elif scope == 'chapter':
        rows += [('chapter', selected)]
    targets = []
    for kind, row in rows:
        for field, label in FIELDS[kind].items():
            if empty_value(row.get(field)):
                targets.append({'key': kind + ':' + row['id'] + ':' + field, 'kind': kind,
                                'target_id': row['id'], 'field': field, 'label': label,
                                'owner_title': row.get('title', '全书'), 'before': row.get(field)})
    return targets, selected


def completion_targets(targets):
    """Short per-request aliases prevent transcription of long storage IDs."""
    return [dict(t, key='field_%s' % (i+1)) for i, t in enumerate(targets)]


def restore_completion_keys(output, targets):
    aliases = {'field_%s' % (i+1): t['key'] for i, t in enumerate(targets)}
    if isinstance(output, dict) and isinstance(output.get('fills'), list):
        for fill in output['fills']:
            if isinstance(fill, dict) and isinstance(fill.get('key'), str):
                fill['key'] = aliases.get(fill['key'], fill['key'])


def validate_completion(output, targets):
    restore_completion_keys(output, targets)
    require(isinstance(output, dict), 'INVALID_PLANNING_OUTPUT', '规划补全结果格式不完整。', 502)
    fills = output.get('fills')
    expected = {t['key'] for t in targets}
    require(isinstance(output.get('summary'), str) and isinstance(fills, list),
            'INVALID_PLANNING_OUTPUT', '规划补全结果格式不完整。', 502)
    require(len(fills) == len(expected) and all(isinstance(f, dict) and isinstance(f.get('key'), str) for f in fills)
            and {f['key'] for f in fills} == expected,
            'INVALID_PLANNING_OUTPUT', '补全结果需要逐项对应本次字段，已有内容已保留。', 502,
            details={'expected_keys':[t['key'] for t in targets],
                     'received_keys':[f.get('key') if isinstance(f,dict) else None for f in fills] if isinstance(fills,list) else None})
    for fill in fills:
        target=next(t for t in targets if t['key']==fill['key'])
        value=fill.get('value')
        numeric_field = (target.get('kind'),target.get('field')) in (('milestone','day'),('volume','target_chars'),('volume','chapter_count_estimate'))
        numeric_value = numeric_field and isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value) and value>=0
        require((numeric_value or isinstance(value, str) and not empty_value(value))
                and isinstance(fill.get('reason', ''), str),
                'INVALID_PLANNING_OUTPUT', '规划补全需要具体内容，不能继续填写“待补充”。', 502)
        if target.get('field')=='tension_curve':
            require(valid_tension_curve(fill['value']), 'INVALID_CHAPTER_PACING', '紧张度请使用 1—5 的强弱变化，例如 2→4→2。',502)


class PlanningService:
    def __init__(self, store, provider):
        self.store, self.provider = store, provider
        self.threads = set()
        self.inflight = set()
        self.inflight_lock = threading.Lock()

    def recover(self):
        with self.store.transaction() as db:
            for row in db.execute("SELECT * FROM planning_jobs WHERE status='running'").fetchall():
                payload = json.loads(row['payload'])
                active = bool(payload.get('active_call'))
                if active:
                    if not payload.get('attempts') and payload.get('usage'): payload['attempts'] = [{'usage': payload['usage']}]
                    payload.setdefault('attempts', []).append({'usage': {**payload.get('active_connection', {}), 'cost': None}, 'created_at': now()})
                    payload['usage'] = aggregate_usage(payload)
                payload['active_call'] = False
                payload['error'] = {'code': 'UPSTREAM_RESULT_UNKNOWN' if active else 'INTERRUPTED',
                                    'message': '上次规划补全中断，调用结果需核对；已有规划已保留。' if active else '规划补全在调用前中断，已有规划已保留。'}
                db.execute('UPDATE planning_jobs SET status=?,payload=?,updated_at=? WHERE id=?',
                           ('result_unknown' if active else 'failed', dump(payload), now(), row['id']))

    def get(self, project_id, branch_id, task_id):
        with self.store.connect() as db:
            self.store.branch(db, project_id, branch_id)
            row = self.store.one(db, 'SELECT * FROM planning_jobs WHERE id=? AND project_id=? AND branch_id=?',
                                 (task_id, project_id, branch_id))
            payload=json.loads(row['payload'])
            return dict(payload, id=row['id'], status=row['status'], created_at=row['created_at'], budget_info=budget_summary(payload))

    def list(self, project_id, branch_id):
        with self.store.connect() as db:
            self.store.branch(db, project_id, branch_id)
            rows = db.execute("SELECT * FROM planning_jobs WHERE project_id=? AND branch_id=? AND status!='deleted' ORDER BY created_at DESC LIMIT 20",
                              (project_id, branch_id)).fetchall()
        result = []
        for row in rows:
            p = json.loads(row['payload'])
            result.append({k: p.get(k) for k in ('scope', 'target_id', 'scope_label', 'target_title', 'base_head', 'usage', 'error', 'apply_error', 'applied_head', 'applied_count')}
                          | {'id': row['id'], 'status': row['status'], 'created_at': row['created_at'], 'target_count': len(p['targets'])})
        return result

    def prepare(self, project_id, branch_id, data):
        if data.get('field'):
            return self.prepare_field(project_id, branch_id, data)
        scope = data.get('scope', 'volume')
        with self.store.connect() as db:
            branch, state = self.store.read_state(db, project_id, branch_id)
            if data.get('expected_head'):
                self.store.assert_head(branch, data['expected_head'])
            targets, selected = collect_targets(state, scope, data.get('target_id'))
            volume_id = (selected['id'] if scope == 'volume' else selected.get('volume_id')) if selected else data.get('volume_id')
            if not volume_id:
                volume_id = (state['chapters'][-1]['volume_id'] if state['chapters'] else state['volumes'][0]['id'])
            plan_id = selected['id'] if scope == 'chapter' else None
            written_ids = {t['target_id'] for t in targets if t['kind'] == 'chapter'}
            written = [self.store.chapter_revision(db, project_id, c) for c in state['chapters'] if c.get('plan_id') in written_ids]
        overrides = {'volume_id': volume_id}
        if not plan_id:
            overrides.update({'title': (selected or {}).get('title', state['contract']['title']),
                              'goal': ' '.join(str((selected or {}).get(k, '')) for k in ('summary', 'goal', 'opening', 'ending'))
                                      + ' ' + state['contract'].get('theme', '') + ' ' + state['contract'].get('conflict', '')})
        context = self.store.context(project_id, branch_id, plan_id, overrides)
        require(context['base_commit'] == branch['head'], 'STALE_HEAD', '资料正在更新，请重新打开补全规划。', 409)
        context['planning_catalog'] = {k: copy.deepcopy(state[k]) for k in ('volumes', 'units', 'plans', 'milestones')}
        context['author_characters'] = self.store.project_characters(state)
        context['author_confirmed_facts'] = copy.deepcopy(state['facts'])
        context['written_target_chapters'] = [{'chapter_id': r['chapter_id'], 'plan_id': r.get('plan_id'), 'title': r['title'], 'text': r['text']} for r in written]
        context['formal_chapter_directory'] = [{k: c.get(k) for k in ('id', 'plan_id', 'title', 'seq', 'volume_id', 'world_start', 'world_end')} for c in state['chapters']]
        self.add_book_memory(context, project_id, state,branch_id)
        notes = data.get('notes', '')
        require(isinstance(notes, str), 'INVALID_INPUT', '补充要求请填写文字。')
        request = {'context': self.provider.prompt_context(context, 'planning'), 'fill_targets': targets, 'author_instruction': notes}
        cap = self.provider.output_limit('planning')
        reservation = self.provider.estimate(request, max_output_tokens=cap, task='planning', system=self.provider.planning_completion_prompt(context)) if targets else 0
        return {'scope': scope, 'target_id': data.get('target_id'), 'volume_id': volume_id,
                'scope_label': SCOPE_NAMES[scope], 'target_title': (selected or {}).get('title', state['contract']['title']),
                'base_head': branch['head'], 'targets': targets, 'context': context, 'notes': notes,
                'reserved_cost': reservation, 'output_tokens_limit': cap}

    def add_book_memory(self, context, project_id, state,branch_id=None):
        # Planning is an author view of the current branch, including all saved chapters.
        with self.store.connect() as db:
            context.update(self.store.complete_reference(db, project_id, state,branch_id))
        context['planning_memory_status'] = context['reference_status']
        # Full prose above already contains the recent chapters and retrieved passages.
        for key in ('reader_history_not_character_knowledge', 'retrieved_history_not_character_knowledge', 'written_target_chapters'):
            context.pop(key, None)

    def prepare_field(self, project_id, branch_id, data):
        kind, field = data.get('scope'), data.get('field')
        require(kind in FIELD_OPTIONS and field in FIELD_OPTIONS[kind], 'INVALID_PLANNING_FIELD', '请选择可生成的规划文本项。')
        form = data.get('form', {})
        require(isinstance(form, dict), 'INVALID_INPUT', '规划表单格式不正确。')
        with self.store.connect() as db:
            branch, state = self.store.read_state(db, project_id, branch_id)
            self.store.assert_head(branch, data.get('expected_head'))
        selected = state['contract'] if kind == 'book' else next((r for r in state[COLLECTIONS[kind]] if r['id'] == data.get('target_id')), None)
        require(kind == 'book' or not data.get('target_id') or selected, 'NOT_FOUND', '所选规划不属于当前分支。', 404)
        allowed = set(FIELD_OPTIONS[kind]) | {'volume_id', 'unit_id', 'pov', 'world_start', 'world_end', 'order', 'seq', 'target_chars', 'status', 'chapter_id', 'chapter_start', 'chapter_end', 'range_scope', 'chapter_count_estimate'}
        editing = {**(selected or {}), **{k:v for k,v in form.items() if k in allowed}}
        require(all(isinstance(editing.get(k, ''), str) for k in FIELD_OPTIONS[kind]), 'INVALID_INPUT', '规划内容请填写文字。')
        volume_id = (selected or {}).get('id') if kind == 'volume' and selected else editing.get('volume_id') or data.get('volume_id') or state['volumes'][0]['id']
        require(any(v['id'] == volume_id for v in state['volumes']), 'INVALID_VOLUME', '请选择当前作品中的卷。')
        editing_chapter=None
        if kind=='chapter' and editing.get('chapter_id'):
            with self.store.connect() as db:
                drafts=self.store.active_drafts(db,project_id,branch_id)
                formal=next((c for c in state['chapters'] if c['id']==editing['chapter_id']),None)
                editing_chapter=next((d for d in drafts if d['chapter_id']==editing['chapter_id']),None)
                if not editing_chapter and formal:editing_chapter=self.store.chapter_revision(db,project_id,formal)
                elif editing_chapter:
                    editing_chapter=self.store.project_draft(db,state,project_id,branch_id,editing_chapter)
            require(editing_chapter and editing_chapter['volume_id']==volume_id,'INVALID_CHAPTER_PLAN','所选章节不属于当前分支和卷。',409)
        context = self.store.context(project_id, branch_id, None, {'volume_id':volume_id, 'title':editing.get('title', ''), 'goal':editing.get('goal', '')})
        require(context['base_commit'] == branch['head'], 'STALE_HEAD', '资料已有更新，请重新打开规划。', 409)
        self.add_book_memory(context, project_id, state,branch_id)
        context['planning_edit'] = {'kind':kind, 'target_id':data.get('target_id'), 'form':editing, 'field':field}
        if editing_chapter:
            context['planning_target_chapter']={k:editing_chapter.get(k) for k in ('chapter_id','seq','title','text','world_start','world_end','scenes')}
        context['planning_mode'] = 'single_field'
        targets = [{'key':kind+':'+(data.get('target_id') or 'new')+':'+field, 'kind':kind, 'target_id':data.get('target_id') or 'new',
                    'field':field, 'label':FIELD_OPTIONS[kind][field], 'owner_title':editing.get('title') or SCOPE_NAMES[kind], 'before':editing.get(field, '')}]
        notes = data.get('notes', '')
        require(isinstance(notes, str), 'INVALID_INPUT', '补充要求请填写文字。')
        cap = self.provider.output_limit('planning')
        request = {'context':self.provider.prompt_context(context,'planning'), 'fill_targets':targets, 'author_instruction':notes}
        cost = self.provider.estimate(request, max_output_tokens=cap, task='planning', system=self.provider.planning_completion_prompt(context))
        return {'scope':kind, 'target_id':data.get('target_id'), 'field':field, 'field_mode':True, 'volume_id':volume_id,
                'scope_label':'单项生成 · '+FIELD_OPTIONS[kind][field], 'target_title':targets[0]['owner_title'],
                'base_head':branch['head'], 'targets':targets, 'context':context, 'notes':notes, 'reserved_cost':cost, 'output_tokens_limit':cap}

    def start(self, project_id, branch_id, data):
        routes = self.provider.route_snapshot(['planning'])
        with self.provider.using_routes(routes):
            return self._start(project_id, branch_id, data, routes)

    def _start(self, project_id, branch_id, data, routes):
        key = data.get('idempotency_key', '')
        require(isinstance(key, str) and 0 < len(key) <= 160, 'MISSING_IDEMPOTENCY_KEY', '请重新点击补全规划。')
        config = {k: copy.deepcopy(data.get(k)) for k in ('scope', 'target_id', 'volume_id', 'expected_head', 'notes', 'field', 'form')}
        require(isinstance(data.get('auto_apply', True), bool), 'INVALID_INPUT', '请选择是否自动填入空项。')
        try:
            budget = float(data.get('budget', 1))
        except (ValueError, TypeError, OverflowError):
            budget = 0
        require(math.isfinite(budget) and budget > 0, 'INVALID_BUDGET', '请填写大于零的本次预算。')
        config.update(budget=budget, auto_apply=data.get('auto_apply', True))
        request_hash = digest(config)
        with self.store.connect() as db:
            saved = db.execute('SELECT * FROM planning_jobs WHERE project_id=? AND idempotency_key=?', (project_id, key)).fetchone()
            if saved:
                require(saved['branch_id'] == branch_id and saved['request_hash'] == request_hash, 'IDEMPOTENCY_CONFLICT', '这次补全的范围或要求已变化，请重新发起。', 409)
                return {'id': saved['id'], 'status': saved['status'], 'reused': True}
        payload = self.prepare(project_id, branch_id, data)
        require(not payload.get('field_mode') or not config['auto_apply'], 'INVALID_OPERATION', '单项生成先填入编辑表单，由作者保存规划。')
        if not payload['targets']:
            return {'id': None, 'status': 'no_changes', 'target_count': 0}
        self.provider.require_tasks(['planning'])
        require(payload['reserved_cost'] is not None, 'UNKNOWN_PRICING', '请先填写模型输入和输出单价。', 409)
        require(payload['reserved_cost'] <= budget, 'BUDGET_LIMIT_REACHED', '本次规划预算不足，请调整预算或缩小补全范围。', 409)
        cfg = self.provider.config('planning')
        payload.update(budget=budget, auto_apply=config['auto_apply'], provider_model=cfg.get('model'), provider_endpoint_hash=digest(cfg.get('base_url', '')), model_routes=routes)
        with self.store.transaction() as db:
            self.store.assert_head(self.store.branch(db, project_id, branch_id), payload['base_head'])
            saved = db.execute('SELECT * FROM planning_jobs WHERE project_id=? AND idempotency_key=?', (project_id, key)).fetchone()
            if saved:
                require(saved['branch_id'] == branch_id and saved['request_hash'] == request_hash, 'IDEMPOTENCY_CONFLICT', '相同请求标识对应不同规划。', 409)
                return {'id': saved['id'], 'status': saved['status'], 'reused': True}
            require(not db.execute("SELECT id FROM planning_jobs WHERE project_id=? AND branch_id=? AND status='running'", (project_id, branch_id)).fetchone(),
                    'PLANNING_BUSY', '本分支已有规划补全任务，请等待完成后继续。', 409)
            task_id = uid('planning')
            db.execute('INSERT INTO planning_jobs VALUES(?,?,?,?,?,?,?,?,?)',
                       (task_id, project_id, branch_id, key, request_hash, 'running', dump(payload), now(), now()))
        self._submit(project_id, branch_id, task_id)
        return {'id': task_id, 'status': 'running', 'target_count': len(payload['targets'])}

    def _submit(self, project_id, branch_id, task_id):
        thread = threading.Thread(target=self._run, args=(project_id, branch_id, task_id), name='narra-planning', daemon=True)
        self.threads.add(thread); thread.start()

    def _run(self, project_id, branch_id, task_id):
        with self.inflight_lock:
            if task_id in self.inflight: return
            self.inflight.add(task_id)
        try:
            payload = self.get(project_id, branch_id, task_id)
            if payload['status'] != 'running': return
            with self.provider.using_routes(payload.get('model_routes'), payload):
                self._run_selected(project_id, branch_id, task_id, payload)
        finally:
            self.threads.discard(threading.current_thread())
            with self.inflight_lock: self.inflight.discard(task_id)

    def resume(self, project_id, branch_id, task_id):
        with self.inflight_lock, self.store.transaction() as db:
            branch = self.store.branch(db, project_id, branch_id)
            require(task_id not in self.inflight, 'TASK_BUSY', '任务正在收尾，请稍后继续。', 409)
            row = self.store.one(db, 'SELECT * FROM planning_jobs WHERE id=? AND project_id=? AND branch_id=?', (task_id, project_id, branch_id))
            require(row['status'] == 'failed', 'INVALID_OPERATION', '请选择已停止的规划补全任务。', 409)
            p = json.loads(row['payload'])
            require(p['base_head'] == branch['head'], 'STALE_PLANNING_CONTEXT', '作品已有更新，旧结果保留；请按最新资料重新规划。', 409)
            require(not budget_summary(p)['unknown_calls'], 'UNKNOWN_COST', '原调用费用待核对，规划记录已保留。', 409)
            if not p.get('attempts') and p.get('usage'):
                p['attempts'] = [{'usage': p['usage'], 'created_at': now()}]
            p.pop('error', None); p['active_call'] = False
            db.execute("UPDATE planning_jobs SET status='running',payload=?,updated_at=? WHERE id=?", (dump(p), now(), task_id))
        self._submit(project_id, branch_id, task_id)
        return {'id': task_id, 'status': 'running'}

    def _run_selected(self, project_id, branch_id, task_id, payload):
        call_usage = None
        try:
            cfg = self.provider.config('planning')
            require(cfg.get('model') == payload['provider_model'] and digest(cfg.get('base_url', '')) == payload['provider_endpoint_hash'],
                    'PROVIDER_CHANGED', '模型连接已改变，请按新配置重新发起规划补全。', 409)
            with self.provider.using_config('planning', cfg):
                self.provider.require_tasks(['planning'])
                reservation = self.provider.estimate({'context': payload['context'], 'fill_targets': payload['targets'], 'author_instruction': payload['notes']}, max_output_tokens=payload['output_tokens_limit'], task='planning', system=self.provider.planning_completion_prompt(payload['context']))
                refresh_budget(self.store, 'planning', task_id, payload)
                costs = budget_summary(payload)
                require(not costs['unknown_calls'], 'UNKNOWN_COST', '原调用费用待核对，规划记录已保留。', 409)
                require(reservation is not None and costs['spent'] + reservation <= payload['budget'], 'BUDGET_LIMIT_REACHED', '规划预算不足，可在任务与用量中追加预算后继续。', 409)
                payload.update(active_call=True, active_reservation=reservation, active_connection=self.provider.identity(cfg))
                with self.store.transaction() as db:
                    merge_budget(db, 'planning', task_id, payload)
                    row = db.execute('UPDATE planning_jobs SET payload=?,updated_at=? WHERE id=? AND status=?', (dump(payload), now(), task_id, 'running'))
                    if not row.rowcount:
                        self.threads.discard(threading.current_thread())
                        return
                output, usage = self.provider.complete_planning(payload['context'], payload['targets'], payload['notes'], payload['output_tokens_limit'])
                call_usage = usage
            validate_completion(output, payload['targets'])
            payload.update(output=output, usage=usage, active_call=False)
            status = 'completed'
        except AppError as error:
            payload['error'] = error.as_dict()
            details = error.details if isinstance(error.details, dict) else {}
            call_usage = call_usage or details.get('usage') or ({**payload.get('active_connection', {}), 'cost': None, 'input_tokens': None, 'output_tokens': None} if payload.get('active_call') else None)
            payload['usage'] = call_usage or payload.get('usage', {'cost': 0, 'input_tokens': 0, 'output_tokens': 0})
            if details.get('response'):
                payload['failed_output'] = details['response']
                payload['error']['details'] = {'provider_response_id': payload['usage'].get('provider_response_id')}
            status = 'result_unknown' if error.code == 'UPSTREAM_RESULT_UNKNOWN' else 'failed'
        except Exception:
            payload['error'] = {'code': 'PLANNING_ERROR', 'message': '本次补全未完成，已有规划已保留。'}
            if payload.get('active_call'): call_usage = call_usage or {**payload.get('active_connection', {}), 'cost': None}
            status = 'failed'
        if call_usage is not None:
            payload.setdefault('attempts', []).append({'usage': call_usage, 'created_at': now()})
            payload['usage'] = aggregate_usage(payload)
        payload['active_call'] = False
        with self.store.transaction() as db:
            merge_budget(db, 'planning', task_id, payload)
            changed = db.execute('UPDATE planning_jobs SET status=?,payload=?,updated_at=? WHERE id=? AND status=?',
                                 (status, dump(payload), now(), task_id, 'running')).rowcount
        if changed and status == 'completed' and payload['auto_apply']:
            try:
                self.apply(project_id, branch_id, task_id, payload['base_head'])
            except AppError as error:
                with self.store.transaction() as db:
                    row = self.store.one(db, 'SELECT payload FROM planning_jobs WHERE id=?', (task_id,))
                    saved = json.loads(row['payload']); saved['apply_error'] = error.as_dict()
                    db.execute("UPDATE planning_jobs SET status='needs_review',payload=?,updated_at=? WHERE id=? AND status='completed'", (dump(saved), now(), task_id))
        self.threads.discard(threading.current_thread())

    def apply(self, project_id, branch_id, task_id, expected_head):
        with self.store.transaction() as db:
            row = self.store.one(db, 'SELECT * FROM planning_jobs WHERE id=? AND project_id=? AND branch_id=?', (task_id, project_id, branch_id))
            payload = json.loads(row['payload'])
            require(not payload.get('field_mode'), 'INVALID_OPERATION', '单项结果请在对应规划表单中保存。')
            if row['status'] == 'applied':
                return {'head': payload['applied_head'], 'count': payload['applied_count'], 'already_applied': True}
            require(row['status'] in ('completed', 'needs_review'), 'PLANNING_NOT_READY', '规划补全尚未完成。', 409)
            branch, state = self.store.read_state(db, project_id, branch_id)
            self.store.assert_head(branch, expected_head)
            require(branch['head'] == payload['base_head'], 'STALE_PLANNING_CONTEXT', '生成期间资料已有更新。补全结果已保留，可查看对照，或基于最新资料重新补全。', 409)
            validate_completion(payload['output'], payload['targets'])
            values = {f['key']: f['value'] for f in payload['output']['fills']}
            for target in payload['targets']:
                record = state['contract'] if target['kind'] == 'book' else next((r for r in state[COLLECTIONS[target['kind']]] if r['id'] == target['target_id']), None)
                require(record is not None and empty_value(record.get(target['field'])), 'PLANNING_FIELD_CHANGED', '对应规划已填写或移走，补全结果已保留。', 409)
                record[target['field']] = values[target['key']]
            state['plan_version'] += 1
            count = len(payload['targets'])
            head = self.store._commit(db, project_id, branch_id, state, 'AI 补全 %s 项规划 · %s' % (count, payload['scope_label']), branch['head'])
            payload.update(applied_head=head, applied_count=count, applied_at=now())
            db.execute("UPDATE planning_jobs SET status='applied',payload=?,updated_at=? WHERE id=?", (dump(payload), now(), task_id))
            return {'head': head, 'count': count}
