"""Run the signed-in local Codex client as a text-only model transport."""
import json
import os
import re
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path

from .logic import AppError, dump, require, uid

_CALL_LOCK = threading.RLock()


def runtime_dir(root):
    return Path(root) / '.data' / 'codex-runtime'


def available(root):
    try:
        auth = json.loads((runtime_dir(root) / 'auth.json').read_text(encoding='utf-8'))
        return auth.get('auth_mode') == 'chatgpt' and bool(auth.get('tokens'))
    except (OSError, ValueError):
        return False


def locate_cli():
    found = shutil.which('codex')
    if found: return found
    candidates = sorted((Path.home() / '.vscode' / 'extensions').glob('openai.chatgpt-*/bin/*/codex'))
    candidates += [Path('/Applications/Codex.app/Contents/Resources/codex')]
    return next((str(p) for p in reversed(candidates) if p.is_file() and os.access(p, os.X_OK)), '')


def connect(root, model=None):
    cli = locate_cli()
    require(cli, 'CODEX_NOT_INSTALLED', '本机尚未找到 Codex CLI，请先安装并登录 Codex。', 409)
    runtime = runtime_dir(root)
    source = Path.home() / '.codex' / 'auth.json'
    try: auth = json.loads(source.read_text(encoding='utf-8'))
    except (OSError, ValueError): auth = {}
    source_ready = auth.get('auth_mode') == 'chatgpt' and bool(auth.get('tokens'))
    require(source_ready or available(root), 'CODEX_LOGIN_REQUIRED', '请先在本机 Codex 中使用 ChatGPT 登录，然后重新连接。', 409)
    if source_ready:
        # An explicit reconnect refreshes the project login too, including an expired cache.
        require(_CALL_LOCK.acquire(blocking=False), 'CODEX_BUSY', 'Codex 正在执行任务，请等待当前调用结束后重新连接。', 409)
        try:
            runtime.mkdir(parents=True, exist_ok=True, mode=0o700); os.chmod(runtime, 0o700)
            target = runtime / 'auth.json'; temporary = runtime / (uid('auth') + '.tmp')
            fd = os.open(str(temporary), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                with os.fdopen(fd, 'w', encoding='utf-8') as f: json.dump(auth, f)
                os.replace(temporary, target)
            finally:
                if temporary.exists(): temporary.unlink()
        finally: _CALL_LOCK.release()
    if not model:
        try: config = (Path.home() / '.codex' / 'config.toml').read_text(encoding='utf-8')
        except OSError: config = ''
        match = re.search(r'^model\s*=\s*"([^"\n]+)"', config, re.M)
        model = match.group(1) if match else ''
    require(isinstance(model, str) and model.strip(), 'CODEX_MODEL_REQUIRED', '请填写当前 Codex 账户可用的模型名称。')
    return {'name': '本机 Codex', 'transport': 'codex_cli', 'cli_path': cli, 'model': model.strip(),
            'base_url': 'codex://local', 'api_key': '', 'input_price': 0, 'cached_input_price': 0, 'output_price': 0,
            'reasoning_effort': 'high', 'request_timeout_seconds': 1800,
            'max_output_tokens': 128000, 'network_retry_limit': 3}


def command(root, cfg, work):
    cli = cfg.get('cli_path') or locate_cli()
    require(cli and Path(cli).is_file() and os.access(cli, os.X_OK), 'CODEX_NOT_INSTALLED', 'Codex CLI 路径已失效，请在模型管理重新连接。', 409)
    return [cli, 'exec', '--json', '--ephemeral', '--skip-git-repo-check', '--sandbox', 'read-only',
            '--ignore-user-config', '--disable', 'shell_tool', '--disable', 'apps', '--disable', 'hooks',
            '-c', 'agents.enabled=false', '-c', 'web_search="disabled"', '-c', 'skills.bundled.enabled=false',
            '-c', 'model_provider="narra_codex"', '-c', 'model_providers.narra_codex.name="OpenAI"',
            '-c', 'model_providers.narra_codex.wire_api="responses"',
            '-c', 'model_providers.narra_codex.requires_openai_auth=true', '-c', 'model_providers.narra_codex.supports_websockets=false',
            '-c', 'model_reasoning_effort=' + json.dumps(cfg.get('reasoning_effort', 'high')),
            '-c', 'model_instructions_file=' + json.dumps(str(work / 'system.txt')),
            '-m', cfg['model'], '-C', str(work), '-o', str(work / 'last.txt'), '-']


def parse_events(lines):
    events = []
    for line in lines.splitlines():
        try:
            item = json.loads(line)
            if isinstance(item, dict): events.append(item)
        except ValueError: pass
    return events


def result_from_events(events, last, returncode, call_id):
    completed = next((e for e in reversed(events) if e.get('type') == 'turn.completed'), None)
    failed = next((e for e in reversed(events) if e.get('type') in ('error', 'turn.failed')), None)
    if not completed or returncode != 0:
        detail = (failed or {}).get('error') or {}
        message = (failed or {}).get('message') or (detail.get('message') if isinstance(detail, dict) else str(detail)) or '未收到完整结果，请查看本次调用记录。'
        message = re.sub(r'(?i)(Bearer\s+|sk-)[^\s"\']+', '[REDACTED]', str(message))[:800]
        interrupted = any(word in message.lower() for word in ('timed out','timeout','connection','stream disconnected','dns','temporarily unavailable'))
        raise AppError('UPSTREAM_RESULT_UNKNOWN' if interrupted else 'CODEX_CALL_FAILED', 'Codex 调用未完成：' + message, 502,
                       details={'codex_call_id': call_id, 'transport': {'kind':'connection_interrupted' if interrupted else 'codex_cli','returncode':returncode},
                                'usage':{'engine':'codex_cli','billing_mode':'chatgpt_subscription','cost':0,'input_tokens':None,'output_tokens':None,
                                         'cost_basis':'计入 Codex 账户用量；本次 token 未返回'}})
    require(not any((e.get('item') or {}).get('type') in ('command_execution','file_change','mcp_tool_call','web_search') for e in events),
            'CODEX_TOOL_OUTPUT', '本次只需要模型文本，Codex 返回了工具操作，结果已保留。', 502)
    require(isinstance(last, str) and last.strip(), 'INVALID_MODEL_OUTPUT', 'Codex 没有返回正文，调用记录已保留。', 502)
    usage = completed.get('usage') or {}
    return {'id':call_id,'choices':[{'finish_reason':'stop','message':{'content':last}}],
            'usage':{'prompt_tokens':usage.get('input_tokens'),'completion_tokens':usage.get('output_tokens'),
                     'prompt_tokens_details':{'cached_tokens':usage.get('cached_input_tokens',0)},
                     'completion_tokens_details':{'reasoning_tokens':usage.get('reasoning_output_tokens')}},
            'billing_mode':'chatgpt_subscription'}


def request(root, cfg, system, data, task):
    require(available(root), 'CODEX_LOGIN_REQUIRED', '本项目的 Codex 登录已失效，请在模型管理重新连接。', 409)
    # Serial use avoids concurrent refresh of a shared ChatGPT login cache.
    with _CALL_LOCK:
        work = runtime_dir(root) / 'calls' / uid('codex')
        work.mkdir(parents=True, mode=0o700)
        (work / 'system.txt').write_text(system + '\n\n本次作为小说 App 的文本模型：只返回任务要求的 JSON；不调用工具，不读写文件，不执行命令。', encoding='utf-8')
        (work / 'input.json').write_text(dump(data), encoding='utf-8')
        task_env = {k:v for k,v in os.environ.items() if not k.startswith('CODEX_') and k not in ('OPENAI_API_KEY','OPENAI_BASE_URL')}
        # Supported CLI runtime storage; all mutable auth, logs and caches stay in this project.
        task_env.update(CODEX_HOME=str(runtime_dir(root)), TMPDIR=str(work), TEMP=str(work), TMP=str(work))
        started = time.monotonic()
        with (work / 'events.jsonl').open('w', encoding='utf-8') as out, (work / 'stderr.txt').open('w', encoding='utf-8') as err:
            proc = subprocess.Popen(command(root, cfg, work), stdin=subprocess.PIPE, stdout=out, stderr=err,
                                    cwd=str(work), env=task_env, text=True, encoding='utf-8', start_new_session=os.name!='nt')
            try:
                proc.communicate(dump(data), timeout=float(cfg.get('request_timeout_seconds',1800)))
            except subprocess.TimeoutExpired:
                if os.name == 'nt': proc.kill()
                else: os.killpg(proc.pid, signal.SIGTERM)
                proc.communicate()
                raise AppError('UPSTREAM_RESULT_UNKNOWN', 'Codex 等待超时，本章和调用记录已保留。', 502,
                               details={'codex_call_id':work.name,'transport':{'kind':'timeout','task':task}})
        events = parse_events((work / 'events.jsonl').read_text(encoding='utf-8'))
        last = (work / 'last.txt').read_text(encoding='utf-8') if (work / 'last.txt').exists() else ''
        result = result_from_events(events, last, proc.returncode, work.name)
        (work / 'receipt.json').write_text(dump({'task':task,'model':cfg['model'],'seconds':round(time.monotonic()-started,3),
                                                'usage':result['usage'],'billing_mode':'chatgpt_subscription'}), encoding='utf-8')
        return result
