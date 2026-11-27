"""Project-local API profiles, task routing and request-scoped connection selection."""
import copy
import json
import math
import os
import threading
import urllib.parse
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from .logic import AppError, require, uid, digest

OUTPUT_SETTINGS = {
    'writing': ('writing_max_output_tokens', '正文写作'),
    'rewriting': ('rewriting_max_output_tokens', 'AI 修改与重写'),
    'model_review': ('review_max_output_tokens', '正文审核'),
    'planning': ('planning_max_output_tokens', '大纲与章节规划'),
    'book_idea': ('idea_max_output_tokens', '整套构思'),
    'book_field': ('field_max_output_tokens', '单项构思'),
    'style_learning': ('analysis_max_output_tokens', '风格学习'),
}
DEFAULT_CONFIG = {'base_url': '', 'model': '', 'api_key': '', 'input_price': None,
                  'output_price': None, 'cached_input_price': None, 'max_output_tokens': 6000,
                  'output_token_parameter': 'auto',
                  'request_timeout_seconds': 600,
                  'review_retry_limit': 2, 'repair_retry_limit': 3, 'output_retry_limit': 3, 'network_retry_limit': 2, 'network_retry_delay': 3}
_LOCKS = {}
_LOCKS_GUARD = threading.Lock()


def workflow_tasks(config, state=None, include_optional=False):
    operation = config.get('operation', 'generate')
    if operation == 'review': return ['model_review']
    if operation == 'rewrite' and config.get('delivery') == 'editor': return ['rewriting']
    if operation == 'rewrite': return ['rewriting', 'model_review']
    if include_optional:
        return ['planning', 'model_review', 'rewriting'] if config.get('revision_only') else ['writing', 'planning', 'model_review', 'rewriting']
    policy = (state or {}).get('contract', {}).get('quality_policy', {})
    tasks = ['planning'] if config.get('revision_only') else ['writing', 'planning']
    if policy.get('model_review', True): tasks.append('model_review')
    limits = config.get('quality_limits', {})
    if config.get('revise_existing') or (policy.get('enforce_length', True) and limits.get('expansions', 2)) or (policy.get('model_review', True) and limits.get('repairs', 2)):
        tasks.append('rewriting')
    return tasks


def previous_task_routes(config, task):
    """Only an explicit resume with current model assignments authorizes a switch."""
    return [{k:v for k,v in route.items() if k != 'profile_name'} if route else None
            for entry in config.get('model_route_history', [])
            for route in [(entry.get('routes') or {}).get(task)]]


class ModelConnections:
    def __init__(self, root):
        self.root = Path(root)
        self.path = self.root / '.data' / 'provider.json'
        with _LOCKS_GUARD:
            self._config_lock = _LOCKS.setdefault(str(self.path.resolve()), threading.RLock())
        self._selection = ContextVar('model_selection', default=(None, None))
        self._frozen = ContextVar('model_request_config', default={})

    def registry(self):
        with self._config_lock:
            saved = json.loads(self.path.read_text(encoding='utf-8')) if self.path.exists() else {}
        if saved.get('schema_version') == 2:
            return saved
        # Reading an old installation does not rewrite its credentials or settings.
        return {'schema_version': 2, 'revision': 0, 'default_profile_id': 'default', 'routes': {},
                'profiles': [{**DEFAULT_CONFIG, **saved, 'id': 'default', 'name': '原有连接' if saved else '默认连接'}]}

    @staticmethod
    def identity(cfg):
        return {'profile_id': cfg.get('id'), 'profile_name': cfg.get('name', ''),
                'model': cfg.get('model', ''), 'endpoint_hash': digest(cfg.get('base_url', '')),
                **({'transport':'codex_cli'} if cfg.get('transport')=='codex_cli' else {})}

    def config(self, task=None):
        if task in self._frozen.get():
            return copy.deepcopy(self._frozen.get()[task])
        document = self.registry()
        routes, legacy = self._selection.get()
        binding = (routes or {}).get(task) if task else None
        selected = binding.get('profile_id') if binding else (
            document['default_profile_id'] if legacy or not task else document['routes'].get(task) or document['default_profile_id'])
        profile = next((p for p in document['profiles'] if p['id'] == selected), None)
        require(profile is not None or not selected, 'MODEL_CONNECTION_REMOVED', '任务使用的 API 连接已删除，请恢复任务并选择当前模型分工。', 409)
        cfg = {**DEFAULT_CONFIG, **(profile or {})}
        if binding:
            require(cfg['model'] == binding['model'] and digest(cfg['base_url']) == binding['endpoint_hash'],
                    'MODEL_CHANGED', '任务原有连接的模型或地址已修改，请恢复任务并选择当前模型分工。', 409)
        elif legacy and task:
            require(not legacy.get('provider_model') or cfg['model'] == legacy['provider_model'], 'MODEL_CHANGED', '模型已切换，请恢复任务并选择当前模型分工。', 409)
            require(not legacy.get('provider_endpoint_hash') or digest(cfg['base_url']) == legacy['provider_endpoint_hash'], 'MODEL_CHANGED', '模型地址已切换，请恢复任务并选择当前模型分工。', 409)
        return copy.deepcopy(cfg)

    @contextmanager
    def using_routes(self, routes=None, legacy=None):
        token = self._selection.set((routes, legacy if not routes else None))
        try:
            yield
        finally:
            self._selection.reset(token)

    @contextmanager
    def using_config(self, task, cfg):
        # Estimation, transport and pricing of one attempt use the same settings.
        token = self._frozen.set({**self._frozen.get(), task: copy.deepcopy(cfg)})
        try:
            yield
        finally:
            self._frozen.reset(token)

    def route_snapshot(self, tasks=None):
        with self._config_lock:
            return {task: self.identity(self.config(task)) for task in (tasks or OUTPUT_SETTINGS)}

    def require_tasks(self, tasks):
        for task in tasks:
            cfg = self.config(task); label = OUTPUT_SETTINGS[task][1]
            if cfg.get('transport') == 'codex_cli':
                from .codex_transport import available
                require(available(self.root) and cfg.get('model'), 'CODEX_LOGIN_REQUIRED', '请在模型管理重新连接本机 Codex。', 409)
                continue
            require(cfg.get('api_key') and cfg.get('model') and cfg.get('base_url'), 'API_NOT_CONFIGURED', '请在模型管理中连接「%s」使用的 API。' % label, 409)
            require(cfg.get('input_price') is not None and cfg.get('output_price') is not None, 'UNKNOWN_PRICING', '请填写「%s」所用 API 的输入和输出单价。' % label, 409)

    def safe_config(self, cfg):
        if cfg.get('transport') == 'codex_cli':
            from .codex_transport import available
            return {k:v for k,v in cfg.items() if k!='api_key'} | {'configured':bool(available(self.root) and cfg.get('model')),
                'has_key':False,'billing_mode':'chatgpt_subscription','output_limit_supported':False}
        return {k: v for k, v in cfg.items() if k != 'api_key'} | {
            'configured': bool(cfg.get('api_key') and cfg.get('base_url') and cfg.get('model')),
            'has_key': bool(cfg.get('api_key'))}

    def public(self):
        document = self.registry()
        profiles = [self.safe_config({**DEFAULT_CONFIG, **p}) for p in document['profiles']]
        default = next((p for p in profiles if p['id'] == document['default_profile_id']), self.safe_config(DEFAULT_CONFIG))
        tasks = {}
        for task, (_, label) in OUTPUT_SETTINGS.items():
            selected = document['routes'].get(task) or document['default_profile_id']
            profile = next((p for p in profiles if p['id'] == selected), {})
            tasks[task] = {'label': label, 'profile_id': selected, 'profile_name': profile.get('name', '未配置'),
                           'model': profile.get('model', ''), 'configured': bool(profile.get('configured')),
                           'uses_default': not document['routes'].get(task)}
        return {**default, 'schema_version': 2, 'revision': document['revision'], 'profiles': profiles,
                'default_profile_id': document['default_profile_id'], 'routes': document['routes'], 'tasks': tasks}

    def _write(self, document):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name('provider-' + uid('save') + '.tmp')
        try:
            fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                json.dump(document, handle, ensure_ascii=False, allow_nan=False)
                handle.flush(); os.fsync(handle.fileno())
            os.replace(tmp, self.path)
            os.chmod(self.path, 0o600)
        finally:
            if tmp.exists(): tmp.unlink()

    def validate_config(self, data, existing=None):
        cfg = {**DEFAULT_CONFIG, **(existing or {})}
        transport = data.get('transport', cfg.get('transport','chat_completions'))
        require(transport in ('chat_completions','codex_cli'), 'INVALID_MODEL_CONFIG', '请选择 API 或本机 Codex 连接。')
        cfg['transport'] = transport
        if transport == 'codex_cli':
            cfg.update(transport=transport, base_url='codex://local', api_key='', input_price=0, cached_input_price=0, output_price=0)
            if 'cli_path' in data:
                require(isinstance(data['cli_path'], str), 'INVALID_MODEL_CONFIG', 'Codex 路径请填写文字。')
                cfg['cli_path'] = data['cli_path']
            effort = data.get('reasoning_effort', cfg.get('reasoning_effort','high'))
            require(effort in ('low','medium','high','xhigh','max','ultra'), 'INVALID_MODEL_CONFIG', '请选择 Codex 的思考强度。')
            cfg['reasoning_effort'] = effort
        if 'output_token_parameter' in data:
            value = data['output_token_parameter']
            require(isinstance(value, str) and value in ('auto', 'max_tokens', 'max_completion_tokens'),
                    'INVALID_TOKEN_PARAMETER', '输出额度参数请选择自动、max_tokens 或 max_completion_tokens。')
            cfg['output_token_parameter'] = value
        for key in ('base_url', 'model'):
            if key in data:
                require(isinstance(data[key], str), 'INVALID_ENDPOINT' if key == 'base_url' else 'INVALID_MODEL', '模型名称和地址请填写文字。')
                cfg[key] = data[key].strip().rstrip('/') if key == 'base_url' else data[key].strip()
        if cfg['base_url'] and transport != 'codex_cli':
            parts = urllib.parse.urlparse(cfg['base_url'])
            require(parts.scheme in ('https', 'http') and parts.hostname and not parts.username and not parts.password and not parts.query and not parts.fragment, 'INVALID_ENDPOINT', '请输入无用户名、密码和查询参数的 HTTP(S) API 基础地址。')
            require(parts.scheme == 'https' or parts.hostname in ('localhost', '127.0.0.1', '::1'), 'HTTPS_REQUIRED', '远程 API 地址使用 HTTPS；本机服务可用 HTTP。')
        if data.get('clear_key'):
            cfg['api_key'] = ''
        elif data.get('api_key'):
            require(isinstance(data['api_key'], str), 'INVALID_KEY', 'API 密钥请填写文字。')
            if data['api_key'].strip(): cfg['api_key'] = data['api_key'].strip()
        for key in ('input_price', 'cached_input_price', 'output_price'):
            value = data.get(key, cfg.get(key))
            try: amount = float(value) if value not in (None, '') else None
            except (TypeError, ValueError, OverflowError): amount = -1
            require(amount is None or not isinstance(value, bool) and math.isfinite(amount) and amount >= 0, 'INVALID_PRICE', '单价请填写非负数字。')
            cfg[key] = amount
        cfg['max_output_tokens'] = self.valid_output_limit(data.get('max_output_tokens', cfg['max_output_tokens']))
        for key, label in OUTPUT_SETTINGS.values():
            if key in data: cfg[key] = None if data[key] in (None, '') else self.valid_output_limit(data[key], label)
        for key, validate in (('review_retry_limit', self.valid_review_retry_limit), ('repair_retry_limit', self.valid_repair_retry_limit), ('output_retry_limit', self.valid_output_retry_limit), ('network_retry_limit', self.valid_network_retry_limit), ('network_retry_delay', self.valid_network_retry_delay), ('request_timeout_seconds', self.valid_request_timeout)):
            if key in data: cfg[key] = validate(data[key])
        if transport == 'codex_cli':
            cfg.update(base_url='codex://local', api_key='', input_price=0, cached_input_price=0, output_price=0)
        return cfg

    def save(self, data):
        """Compatibility endpoint edits the default connection only."""
        with self._config_lock:
            document = self.registry()
            return self.manage({'action': 'save_profile', 'id': document['default_profile_id'], 'profile': data,
                                **({'expected_revision': data['expected_revision']} if 'expected_revision' in data else {})})

    def manage(self, data, before_delete=None):
        require(isinstance(data, dict), 'INVALID_MODEL_CONFIG', '请填写 API 连接信息。')
        with self._config_lock:
            document = self.registry()
            if 'expected_revision' in data:
                require(type(data['expected_revision']) is int and data['expected_revision'] == document['revision'], 'STALE_MODEL_CONFIG', '模型设置已在另一处更新，请刷新后再保存。', 409)
            action = data.get('action')
            if action == 'connect_codex':
                from .codex_transport import connect
                fields = connect(self.root, data.get('model'))
                old = next((p for p in document['profiles'] if p.get('transport')=='codex_cli'), None)
                return self.manage({'action':'save_profile','id':old['id'] if old else None,'profile':fields,
                                    'expected_revision':document['revision']})
            profiles = document['profiles']; ids = {p['id'] for p in profiles}
            if action == 'save_profile':
                pid = data.get('id')
                require(pid is None or isinstance(pid, str), 'INVALID_MODEL_CONFIG', '请选择已有连接或添加新连接。')
                old = next((p for p in profiles if p['id'] == pid), None)
                require(not pid or old, 'MODEL_CONNECTION_REMOVED', '这组 API 已删除，请重新添加。', 404)
                fields = data.get('profile')
                require(isinstance(fields, dict), 'INVALID_MODEL_CONFIG', '请填写 API 连接信息。')
                name = fields.get('name', (old or {}).get('name', '新连接'))
                require(isinstance(name, str) and 0 < len(name.strip()) <= 120, 'INVALID_NAME', '连接名称请填写 1 至 120 个字符。')
                profile = self.validate_config(fields, old)
                profile.update(id=pid or uid('api'), name=name.strip())
                if old: profiles[profiles.index(old)] = profile
                else: profiles.append(profile)
                if not document['default_profile_id']: document['default_profile_id'] = profile['id']
            elif action == 'set_routes':
                default = data.get('default_profile_id', document['default_profile_id'])
                require(isinstance(default, str) and default in ids or default is None and not profiles, 'INVALID_MODEL_ROUTE', '请选择已有的默认 API。')
                routes = data.get('routes', document['routes'])
                require(isinstance(routes, dict) and all(task in OUTPUT_SETTINGS and (pid is None or isinstance(pid, str) and (not pid or pid in ids)) for task, pid in routes.items()), 'INVALID_MODEL_ROUTE', '每项工作请选择已有的 API，或沿用默认。')
                document.update(default_profile_id=default, routes={task: pid for task, pid in routes.items() if pid})
            elif action == 'delete_profile':
                pid = data.get('id'); require(isinstance(pid, str) and pid in ids, 'MODEL_CONNECTION_REMOVED', '这组 API 已删除。', 404)
                replacement = data.get('replacement_id')
                require(replacement is None or isinstance(replacement, str) and (not replacement or replacement in ids and replacement != pid), 'INVALID_MODEL_ROUTE', '请选择其他 API 接替。')
                replacement = replacement or None
                used = document['default_profile_id'] == pid or pid in document['routes'].values()
                require(not used or replacement or len(profiles) == 1, 'MODEL_IN_USE', '这组 API 正被分工使用，请选择接替连接。', 409)
                if before_delete: before_delete(pid)
                document['profiles'] = [p for p in profiles if p['id'] != pid]
                if document['default_profile_id'] == pid: document['default_profile_id'] = replacement
                document['routes'] = {task: replacement if selected == pid else selected for task, selected in document['routes'].items() if selected != pid or replacement}
            else:
                raise AppError('INVALID_MODEL_ACTION', '请选择添加、编辑、分工或删除连接。')
            document['revision'] += 1
            self._write(document)
            result = self.public()
            if action == 'save_profile': result['saved_profile_id'] = profile['id']
            return result

    @staticmethod
    def valid_output_limit(value, label='连接默认'):
        try: amount = int(value)
        except (TypeError, ValueError, OverflowError): raise AppError('INVALID_TOKEN_LIMIT', label + '输出 token 请填写正整数。')
        require(not isinstance(value, bool) and amount > 0 and (not isinstance(value, float) or value == amount), 'INVALID_TOKEN_LIMIT', label + '输出 token 请填写正整数。')
        return amount

    def output_limit(self, task='writing', config=None):
        cfg = self.config(task) if config is None else config
        key, label = OUTPUT_SETTINGS.get(task, ('max_output_tokens', '连接默认'))
        value = cfg.get(key)
        return self.valid_output_limit(cfg.get('max_output_tokens', 6000) if value in (None, '') else value, label)

    @staticmethod
    def output_token_parameter(config):
        selected = config.get('output_token_parameter', 'auto')
        if selected in ('max_tokens', 'max_completion_tokens'):
            return selected
        # Exact host matching keeps existing third-party and local APIs compatible.
        host = urllib.parse.urlsplit(config.get('base_url', '')).hostname
        return 'max_completion_tokens' if host == 'api.openai.com' else 'max_tokens'

    @staticmethod
    def _retry_limit(value, code, label):
        try: amount = int(value)
        except (TypeError, ValueError, OverflowError): raise AppError(code, label + '请填写非负整数。')
        require(not isinstance(value, bool) and amount >= 0 and (not isinstance(value, float) or value == amount), code, label + '请填写非负整数。')
        return amount

    @classmethod
    def valid_review_retry_limit(cls, value): return cls._retry_limit(value, 'INVALID_REVIEW_RETRY_LIMIT', '审核自动重试次数')

    @classmethod
    def valid_repair_retry_limit(cls, value): return cls._retry_limit(value, 'INVALID_REPAIR_RETRY_LIMIT', '修改结果自动重试次数')

    @classmethod
    def valid_output_retry_limit(cls, value): return cls._retry_limit(value, 'INVALID_OUTPUT_RETRY_LIMIT', '生成格式自动重试次数')

    @classmethod
    def valid_network_retry_limit(cls, value): return cls._retry_limit(value, 'INVALID_NETWORK_RETRY_LIMIT', '网络自动重试次数')

    @staticmethod
    def valid_request_timeout(value):
        try: seconds = float(value)
        except (TypeError, ValueError, OverflowError): raise AppError('INVALID_REQUEST_TIMEOUT', '请求等待时间请填写大于零的秒数。')
        require(not isinstance(value, bool) and math.isfinite(seconds) and seconds > 0,
                'INVALID_REQUEST_TIMEOUT', '请求等待时间请填写大于零的秒数。')
        return seconds

    @staticmethod
    def valid_network_retry_delay(value):
        try: seconds = float(value)
        except (TypeError, ValueError, OverflowError): raise AppError('INVALID_NETWORK_RETRY_DELAY', '网络重试间隔请填写非负秒数。')
        require(not isinstance(value, bool) and math.isfinite(seconds) and seconds >= 0, 'INVALID_NETWORK_RETRY_DELAY', '网络重试间隔请填写非负秒数。')
        return seconds


def assert_connection_idle(store, provider, profile_id):
    """A saved task keeps its selected connection until it finishes or is cancelled."""
    default_id = provider.registry()['default_profile_id']
    with store.connect() as db:
        groups = [('runs', "status IN ('running','paused')"), ('planning_jobs', "status='running'"), ('story_jobs', "status IN ('running','paused')"),
                  ('idea_jobs', "status='running'"), ('style_samples', "status IN ('processing','analyzing')")]
        for table, where in groups:
            for row in db.execute('SELECT payload FROM ' + table + ' WHERE ' + where):
                payload = json.loads(row['payload'])
                routes = payload.get('model_routes')
                in_use = any(binding.get('profile_id') == profile_id for binding in routes.values()) if routes else (
                    profile_id == default_id and (table != 'runs' or payload.get('engine') == 'api'))
                require(not in_use, 'MODEL_CONNECTION_BUSY', '仍有进行中或暂停的任务使用这组 API。请先完成、取消，或在恢复任务时改用其他连接，再删除。', 409)
