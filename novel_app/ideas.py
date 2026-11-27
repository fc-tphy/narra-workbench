"""Durable, asynchronous AI suggestions for the new-book form."""
import copy
import json
import math
import secrets
import threading
from .logic import AppError, require, uid, now, dump, digest
from .provider import idea_prompt
from .ideation import constraints, FIELD_NAMES
from .network_retry import transient_model_error
from .usage import aggregate_usage, normalize_usage, valid_cost
from .task_budget import merge_budget, refresh_budget


class IdeaService:
    def __init__(self, store, provider):
        self.store, self.provider = store, provider
        self.stop = threading.Event()
        self.threads = set()
        self.inflight = set()
        self.inflight_lock = threading.Lock()

    def recover(self):
        with self.store.transaction() as db:
            for row in db.execute("SELECT * FROM idea_jobs WHERE status='running'").fetchall():
                payload = json.loads(row['payload'])
                if payload.get('output') and not payload.get('active_call') and payload.get('network_retry', {}).get('status') == 'succeeded':
                    status = 'completed'
                    payload.pop('error', None)
                elif payload.get('active_call'):
                    request = payload.get('active_request') or {}
                    self._record_attempt(payload, self._unknown_usage(payload, request.get('reserved_cost') if request.get('allow_estimated_retry') else None), 'unknown')
                    payload['error'] = {'code': 'UPSTREAM_RESULT_UNKNOWN', 'message': '上次构思请求中断，输入与调用记录已保留，可核对后重新生成。'}
                    status = 'result_unknown'
                else:
                    payload['error'] = {'code': 'INTERRUPTED', 'message': '构思在发送请求前或重连等待中停止，输入与已有调用记录已保留。'}
                    status = 'failed'
                payload['active_call'] = False
                db.execute('UPDATE idea_jobs SET status=?,payload=?,updated_at=? WHERE id=?', (status, dump(payload), now(), row['id']))

    def get(self, task_id):
        with self.store.connect() as db:
            row = self.store.one(db, 'SELECT * FROM idea_jobs WHERE id=?', (task_id,))
            return dict(json.loads(row['payload']), id=row['id'], status=row['status'], created_at=row['created_at'])

    def resume(self, task_id):
        with self.inflight_lock, self.store.transaction() as db:
            require(task_id not in self.inflight, 'TASK_BUSY', '任务正在收尾，请稍后继续。', 409)
            row = self.store.one(db, 'SELECT * FROM idea_jobs WHERE id=?', (task_id,))
            require(row['status'] == 'failed', 'INVALID_OPERATION', '请选择已停止的构思任务。', 409)
            payload = json.loads(row['payload'])
            require(valid_cost(payload.get('usage', {}).get('cost', 0)), 'UNKNOWN_COST', '原调用费用待核对，输入与结果已保留。', 409)
            payload.pop('error', None)
            payload['network_retry'] = {'count': 0, 'status': 'queued'}
            payload['active_call'] = False
            db.execute("UPDATE idea_jobs SET status='running',payload=?,updated_at=? WHERE id=?", (dump(payload), now(), task_id))
        thread = threading.Thread(target=self._run, args=(task_id,), name='narra-idea', daemon=True)
        self.threads.add(thread); thread.start()
        return {'id': task_id, 'status': 'running'}

    def start(self, data):
        task = 'book_idea' if data.get('field') == 'all' else 'book_field'
        routes = self.provider.route_snapshot([task])
        with self.provider.using_routes(routes):
            return self._start(data, routes)

    def _start(self, data, routes):
        field = data.get('field')
        require(field in ('all', *FIELD_NAMES), 'INVALID_FIELD', '请选择书名、题材、核心主题、核心冲突或整套构思。')
        require(isinstance(data.get('preferences', {}), dict), 'INVALID_IDEA_INPUT', '创作资料需要逐项填写。')
        preferences = {k: copy.deepcopy(v) for k, v in data.get('preferences', {}).items() if k in ('title', 'genre', 'theme', 'conflict', 'audience', 'pov', 'style', 'target_chars', 'volume_count', 'chapter_target')}
        preferences['volume_count'] = max(1, min(50, int(preferences.get('volume_count') or 12)))
        spec = constraints(preferences, field)
        key = str(data.get('idempotency_key', ''))
        require(0 < len(key) <= 160, 'MISSING_IDEMPOTENCY_KEY', '请重新点击生成。')
        try:
            budget = float(data.get('budget', 1))
        except (TypeError, ValueError, OverflowError):
            budget = 0
        require(math.isfinite(budget) and budget > 0, 'INVALID_BUDGET', '请填写大于零的构思预算。')
        request_hash = digest({'field': field, 'preferences': preferences, 'budget': budget})
        with self.store.connect() as db:
            saved = db.execute('SELECT * FROM idea_jobs WHERE idempotency_key=?', (key,)).fetchone()
            if saved:
                return self._reuse(saved, request_hash)
        task = 'book_idea' if field == 'all' else 'book_field'
        self.provider.require_tasks([task])
        cfg = self.provider.config(task)
        cap = self.provider.output_limit(task)
        reservation = self.provider.estimate({'preferences': preferences, 'field': field, 'constraints': spec}, max_output_tokens=cap, system=idea_prompt(field), task=task)
        require(reservation is not None, 'UNKNOWN_PRICING', '请先在模型设置中填写输入和输出单价。', 409)
        require(budget > 0 and reservation <= budget, 'BUDGET_LIMIT_REACHED', '构思预算不足，请增加本次预算。', 409)
        with self.store.transaction() as db:
            saved = db.execute('SELECT * FROM idea_jobs WHERE idempotency_key=?', (key,)).fetchone()
            if saved:
                return self._reuse(saved, request_hash)
            task_id = uid('idea')
            payload = {'field': field, 'preferences': preferences, 'constraints': spec, 'seed': secrets.token_hex(16), 'budget': budget, 'reserved_cost': reservation, 'output_tokens_limit': cap, 'model_routes': routes}
            payload.update(request_timeout_seconds=self.provider.valid_request_timeout(cfg.get('request_timeout_seconds', 600)),
                           network_retry={'count': 0, 'limit': self.provider.valid_network_retry_limit(cfg.get('network_retry_limit', 2)), 'status': 'queued'})
            db.execute('INSERT INTO idea_jobs VALUES(?,?,?,?,?,?,?)', (task_id, key, request_hash, 'running', dump(payload), now(), now()))
        thread = threading.Thread(target=self._run, args=(task_id,), name='narra-idea', daemon=True)
        self.threads.add(thread)
        thread.start()
        return {'id': task_id, 'status': 'running', 'output_tokens_limit': cap, 'request_timeout_seconds': payload['request_timeout_seconds']}

    @staticmethod
    def _reuse(saved, request_hash):
        require(saved['request_hash'] == request_hash, 'IDEMPOTENCY_CONFLICT', '这次构思的内容已改变，请重新生成。', 409)
        payload = json.loads(saved['payload'])
        return {'id': saved['id'], 'status': saved['status'], 'output_tokens_limit': payload.get('output_tokens_limit'),
                'request_timeout_seconds': payload.get('request_timeout_seconds'), 'reused': True}

    def _save(self, task_id, payload, status='running'):
        with self.store.transaction() as db:
            merge_budget(db, 'idea', task_id, payload)
            return bool(db.execute('UPDATE idea_jobs SET status=?,payload=?,updated_at=? WHERE id=? AND status=\'running\'',
                                   (status, dump(payload), now(), task_id)).rowcount)

    @staticmethod
    def _record_attempt(payload, usage, status):
        usage = normalize_usage(usage)
        payload.setdefault('attempts', []).append({'id': uid('attempt'), 'status': status, 'usage': usage, 'created_at': now()})
        payload['usage'] = usage if len(payload['attempts']) == 1 else {**usage, **aggregate_usage(payload)}
        payload['active_call'] = False

    @staticmethod
    def _unknown_usage(payload, reservation=None, transport=None):
        usage = {**payload.get('active_connection', {}), 'engine': 'api', 'task': 'book_idea' if payload['field'] == 'all' else 'book_field',
                 'input_tokens': None, 'output_tokens': None, 'cost': reservation, 'transport_error': transport or {}}
        if reservation is not None:
            usage.update(cost_is_estimate=True, reserved_cost=reservation,
                         cost_basis='网络中断未返回用量，暂按调用前预算预留估算，待实际账单核对')
        return usage

    @staticmethod
    def _exhausted(payload):
        state = payload['network_retry']; state['status'] = 'exhausted'
        raise AppError('NETWORK_RETRY_EXHAUSTED', '构思请求仍未完成，已自动重试 %s 次。已保留输入和调用记录，可调整连接设置后重新生成。' % state['count'], 409,
                       details={'retry_count': state['count'], 'retry_limit': state['limit']})

    def _generate(self, task_id, payload):
        task = 'book_idea' if payload['field'] == 'all' else 'book_field'
        with self.provider.using_routes(payload.get('model_routes')):
            while True:
                require(not self.stop.is_set(), 'INTERRUPTED', '构思已停止，输入与调用记录已保留。', 409)
                cfg = self.provider.config(task)
                limit = self.provider.valid_network_retry_limit(cfg.get('network_retry_limit', 2))
                delay = self.provider.valid_network_retry_delay(cfg.get('network_retry_delay', 3))
                timeout = self.provider.valid_request_timeout(cfg.get('request_timeout_seconds', 600))
                state = payload.setdefault('network_retry', {'count': 0})
                state.setdefault('count', 0)
                state.update(limit=limit, delay_seconds=delay)
                if state['count'] > limit: self._exhausted(payload)
                with self.provider.using_config(task, cfg):
                    self.provider.require_tasks([task])
                    reservation = self.provider.estimate({'preferences': payload['preferences'], 'field': payload['field'], 'constraints': payload['constraints'], 'inspiration_seed': payload['seed']}, max_output_tokens=payload.get('output_tokens_limit'), system=idea_prompt(payload['field']), task=task)
                    refresh_budget(self.store, 'idea', task_id, payload)
                    spent = payload.get('usage', {}).get('cost', 0)
                    require(reservation is not None, 'UNKNOWN_PRICING', '请填写当前构思连接的单价。', 409)
                    require(valid_cost(spent), 'UNKNOWN_COST', '已有构思调用费用待核对，输入与调用记录已保留。', 409)
                    require(spent + reservation <= payload['budget'], 'BUDGET_LIMIT_REACHED', '构思累计用量与下一次调用预留超过本次预算，输入和调用记录已保留。', 409)
                    payload.update(active_call=True, active_connection=self.provider.identity(cfg), request_timeout_seconds=timeout,
                                   active_request={'started_at': now(), 'reserved_cost': reservation, 'allow_estimated_retry': bool(limit), 'timeout_seconds': timeout})
                    state.update(status='requesting', started_at=payload['active_request']['started_at'])
                    require(self._save(task_id, payload), 'IDEA_TASK_CHANGED', '本次构思状态已更新，请刷新后查看。', 409)
                    try:
                        output, usage = self.provider.ideate(payload['preferences'], payload['field'], payload['seed'], output_tokens_limit=payload.get('output_tokens_limit'))
                    except AppError as error:
                        details = error.details if isinstance(error.details, dict) else {}
                        transient = transient_model_error(error)
                        usage = details.get('usage') or self._unknown_usage(payload, reservation if transient and limit else None, details.get('transport'))
                        self._record_attempt(payload, usage, 'failed' if details.get('usage') else 'unknown')
                        if details.get('response'): payload['failed_output'] = details['response']
                        state.update(status='failed', last_error=error.message)
                        self._save(task_id, payload)
                        if not transient or not limit: raise
                        if state['count'] >= limit: self._exhausted(payload)
                        state.update(count=state['count'] + 1, status='reconnecting', updated_at=now())
                        self._save(task_id, payload)
                        require(not self.stop.wait(delay), 'INTERRUPTED', '构思在重连等待中停止，输入与调用记录已保留。', 409)
                        continue
                    self._record_attempt(payload, usage, 'succeeded')
                    payload.update(output=output)
                    state['status'] = 'succeeded'
                    self._save(task_id, payload)
                    return

    def _run(self, task_id):
        with self.inflight_lock:
            if task_id in self.inflight: return
            self.inflight.add(task_id)
        try:
            payload = self.get(task_id)
            if payload['status'] != 'running': return
            try:
                self._generate(task_id, payload)
                payload.pop('error', None)
                status = 'completed'
            except AppError as error:
                payload['error'] = error.as_dict()
                if isinstance(error.details, dict) and error.details.get('response'):
                    payload['failed_output'] = error.details['response']
                    payload['error']['details'] = {key: error.details.get('usage', {}).get(key) for key in ('provider_response_id', 'requested_max_tokens', 'input_tokens', 'output_tokens', 'reasoning_tokens')}
                status = 'result_unknown' if error.code == 'UPSTREAM_RESULT_UNKNOWN' else 'failed'
            except Exception:
                payload['error'] = {'code': 'IDEA_ERROR', 'message': '这次构思未完成，输入和已有调用记录已保留。'}
                if payload.get('active_call'): self._record_attempt(payload, self._unknown_usage(payload), 'unknown')
                status = 'failed'
            payload.setdefault('usage', {'cost': 0, 'input_tokens': 0, 'output_tokens': 0})
            payload['active_call'] = False
            self._save(task_id, payload, status)
        finally:
            self.threads.discard(threading.current_thread())
            with self.inflight_lock: self.inflight.discard(task_id)
