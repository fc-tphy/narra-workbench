"""API transport, output parsing and per-connection token/cost accounting."""
import copy
import http.client
import json
import re
import socket
import time
import urllib.error
import urllib.request
from .logic import AppError, require, dump
from .model_connections import ModelConnections, OUTPUT_SETTINGS
from .model_json import decode_object
from .review_rules import prompt_rule_references
from .usage import normalize_usage


def safe_error_text(value, config, limit=1600):
    if not isinstance(value, (str, int)) or isinstance(value, bool): return ''
    text = str(value)
    secret = config.get('api_key')
    if secret: text = text.replace(secret, '[REDACTED]')
    text = re.sub(r'(?i)\bBearer\s+[^\s;,\"\']+', 'Bearer [REDACTED]', text)
    text = re.sub(r'(?i)(\b(?:api[_ -]?key|access[_ -]?token|authorization|password|token)\s*[=:]\s*[\"\']?)[^\s;&,\"\']+', r'\1[REDACTED]', text)
    text = re.sub(r'(?i)(https?://)[^/\s@]+@', r'\1[REDACTED]@', text)
    text = re.sub(r'\bsk-[A-Za-z0-9_*.-]{4,}', '[REDACTED]', text)
    return re.sub(r'[\x00-\x20\x7f]+', ' ', text).strip()[:limit]


def upstream_error_details(error, config):
    """Keep the provider's short error explanation, never its whole HTTP body."""
    def clean(value, limit=1600): return safe_error_text(value, config, limit)

    headers = error.headers or {}
    details = {}
    request_id = clean(headers.get('x-request-id') or headers.get('request-id'), 160)
    if request_id: details['request_id'] = request_id
    try:
        raw = error.read(16385)
    except Exception:
        raw = None
    finally:
        try: error.close()
        except Exception: pass
    if not isinstance(raw, bytes) or len(raw) > 16384: return details
    try:
        document = json.loads(raw.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        if headers.get('Content-Type', '').split(';')[0].strip() == 'text/plain' and not raw.lstrip().startswith(b'<'):
            message = clean(raw.decode('utf-8', errors='replace'))
            if message: details['message'] = message
        return details
    if not isinstance(document, dict): return details
    value = document.get('error', document)
    if isinstance(value, str): value = {'message': value}
    if not isinstance(value, dict): return details
    for key in ('message', 'code', 'type', 'param'):
        text = clean(value.get(key), 1600 if key == 'message' else 160)
        if text: details[key] = text
    return details


class ModelAPI(ModelConnections):
    def pricing_config(self, usage, run_config=None):
        """Never reprice one connection's receipt with another connection's rates."""
        prices = usage.get('price_snapshot') or {}
        if prices.get('input_price') is not None and prices.get('output_price') is not None:
            return dict(prices)
        run_config = run_config or {}
        task = usage.get('task', 'writing')
        binding = (run_config.get('model_routes') or {}).get(task)
        document = self.registry()
        pid = usage.get('profile_id') or (binding or {}).get('profile_id')
        cfg = next((p for p in document['profiles'] if p['id'] == (pid or document['default_profile_id'])), None)
        if cfg is None:return None
        model = usage.get('model') or (binding or {}).get('model') or run_config.get('provider_model')
        endpoint = usage.get('endpoint_hash') or (binding or {}).get('endpoint_hash') or run_config.get('provider_endpoint_hash')
        if model and cfg.get('model') != model:return None
        if endpoint and self.identity(cfg)['endpoint_hash'] != endpoint:return None
        return dict(cfg)

    def estimate(self, context, max_output_tokens=None, system=None, task='writing'):
        cfg = self.config(task)
        if cfg.get('transport') == 'codex_cli': return 0
        if cfg.get('input_price') is None or cfg.get('output_price') is None:
            return None
        if system is None:
            system=self.request_prompt(context,task) if task in ('writing','rewriting','model_review','planning') else self.system_prompt({}, 'writing')
        budget_payload=copy.deepcopy(context)
        if task == 'planning' and isinstance(budget_payload, dict) and 'fill_targets' in budget_payload and isinstance(budget_payload.get('context'), dict):
            budget_payload = self.planning_completion_data(budget_payload['context'], budget_payload['fill_targets'], budget_payload.get('author_instruction', ''))
        if task in ('writing','rewriting','model_review','planning') and isinstance(budget_payload,dict):
            if isinstance(budget_payload.get('context'),dict):budget_payload['context']=self.prompt_context(budget_payload['context'],task)
            elif 'contract' in budget_payload:budget_payload=self.prompt_context(budget_payload,task)
            if task=='rewriting' and isinstance(budget_payload.get('draft'),dict):budget_payload['draft']=self.rewrite_source(budget_payload['draft'])
        reserved_input = len(dump(budget_payload).encode('utf-8')) + len(system.encode('utf-8')) + 2000
        cap = self.output_limit(task, cfg) if max_output_tokens is None else self.valid_output_limit(max_output_tokens)
        input_rate = max(cfg['input_price'], cfg.get('cached_input_price') or 0)
        return (reserved_input * input_rate + cap * cfg['output_price']) / 1000000

    def _usage(self, response, cfg, task):
        raw = response.get('usage') or {}
        raw = raw if isinstance(raw, dict) else {}
        inp, out = raw.get('prompt_tokens'), raw.get('completion_tokens')
        details = raw.get('prompt_tokens_details') or {}
        cached = details.get('cached_tokens') if isinstance(details, dict) else None
        completion_details = raw.get('completion_tokens_details') or {}
        reasoning = completion_details.get('reasoning_tokens') if isinstance(completion_details, dict) else None
        choices = response.get('choices')
        choice = choices[0] if isinstance(choices, list) and choices and isinstance(choices[0], dict) else {}
        usage={**self.identity(cfg), 'engine': 'api', 'task': task, 'model': cfg['model'], 'provider_response_id': response.get('id'), 'input_tokens': inp, 'output_tokens': out, 'reasoning_tokens': reasoning, 'cached_input_tokens': cached, 'cost': None, 'finish_reason': choice.get('finish_reason')}
        if cfg.get('transport') == 'codex_cli':
            usage.update(engine='codex_cli',cost=0,cost_is_estimate=False,billing_mode='chatgpt_subscription',
                         cost_basis='计入 Codex 账户用量；本 App 无额外 API 按量费用')
            return normalize_usage(usage)
        return self.price_usage(usage,cfg)

    def price_usage(self, usage, config=None):
        result=normalize_usage(usage)
        if result.get('cost') is not None:return result
        cfg=self.pricing_config(result) if config is None else config
        if cfg is None:return result
        inp,out,cached=result.get('input_tokens'),result.get('output_tokens'),result.get('cached_input_tokens')
        if not all(isinstance(v,int) and not isinstance(v,bool) and v>=0 for v in (inp,out)) or cfg.get('input_price') is None or cfg.get('output_price') is None:
            result['cost_basis']='本次调用用量待核对';return result
        estimated=bool(cached and cfg.get('cached_input_price') is None) or any(
            a.get('field') == 'cached_input_tokens' for a in result.get('usage_adjustments', []))
        hit=cached or 0
        hit_rate=cfg.get('cached_input_price') if cfg.get('cached_input_price') is not None else cfg['input_price']
        result['cost']=((inp-hit)*cfg['input_price']+hit*hit_rate+out*cfg['output_price'])/1000000
        result['cost_is_estimate']=estimated
        result['cost_basis']='缓存输入按普通输入单价保守估算' if estimated else '供应商用量与配置单价'
        result['price_snapshot']={k:cfg.get(k) for k in ('input_price','cached_input_price','output_price')}
        return result

    def _request(self, system, data, task, validator, output_cap=None):
        data = prompt_rule_references(data)
        cfg = self.config(task)
        native = cfg.get('transport') == 'codex_cli'
        require(native or cfg.get('api_key') and cfg.get('base_url') and cfg.get('model'), 'API_NOT_CONFIGURED', '请先连接模型。', 409)
        cap = self.output_limit(task, cfg) if output_cap is None else self.valid_output_limit(output_cap)
        token_parameter = self.output_token_parameter(cfg)
        timeout = self.valid_request_timeout(cfg.get('request_timeout_seconds', 600))
        body = {'model': cfg['model'], 'messages': [{'role': 'system', 'content': system}, {'role': 'user', 'content': dump(data)}], token_parameter: cap}
        url = cfg['base_url'] if cfg['base_url'].endswith('/chat/completions') else cfg['base_url'] + '/chat/completions'
        request = None if native else urllib.request.Request(url, data=dump(body).encode('utf-8'), headers={'Authorization': 'Bearer ' + cfg['api_key'], 'Content-Type': 'application/json', 'Accept': 'application/json'}, method='POST')
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                return None
        started = time.monotonic()
        def transport_error(kind, message, cause=None, **extra):
            transport = {'kind': kind, 'task': task, 'requested_max_tokens': cap, 'timeout_seconds': timeout,
                         'elapsed_seconds': round(time.monotonic() - started, 3), **extra}
            if cause is not None:
                transport['exception_type'] = type(cause).__name__
                reason = safe_error_text(str(cause), cfg, 500)
                if reason: transport['reason'] = reason; message += ' 连接原因：' + reason
                if isinstance(getattr(cause, 'errno', None), int): transport['errno'] = cause.errno
            details = {'transport': transport, 'connection': self.identity(cfg)}
            if kind == 'dns_resolution':
                transport['request_sent'] = False
                details['usage'] = {**self.identity(cfg), 'engine':'api', 'task':task,
                    'input_tokens':0, 'output_tokens':0, 'cached_input_tokens':0, 'reasoning_tokens':0,
                    'cost':0, 'cost_is_estimate':False, 'cost_basis':'域名解析失败，请求未发出，无模型用量',
                    'transport_error':transport, 'requested_max_tokens':cap, 'request_timeout_seconds':timeout,
                    'price_snapshot':{k:cfg.get(k) for k in ('input_price','cached_input_price','output_price')}}
                return AppError('UPSTREAM_CONNECTION_FAILED', message, 502, retryable=True, details=details)
            return AppError('UPSTREAM_RESULT_UNKNOWN', message, 502, details=details)
        def timeout_error():
            label = OUTPUT_SETTINGS.get(task, ('', '本次任务'))[1]
            message = '「%s」的%s响应等待超时，本次等待设置为 %s 秒，尚未收到完整结果。可在「模型管理 → 编辑连接 → 请求等待时间」调长后重试。' % (cfg.get('name') or cfg['model'], label, format(timeout, 'g'))
            return transport_error('timeout', message)
        try:
            if native:
                from .codex_transport import request as codex_request
                result = codex_request(self.root, cfg, system, data, task)
            else:
                with urllib.request.build_opener(NoRedirect).open(request, timeout=timeout) as response:
                    raw = response.read(6 * 1024 * 1024 + 1)
                require(len(raw) <= 6 * 1024 * 1024, 'INVALID_MODEL_OUTPUT', '模型响应过大，请缩小本次任务。', 502)
                result = json.loads(raw.decode('utf-8'))
            require(isinstance(result, dict), 'INVALID_MODEL_OUTPUT', '请检查模型的 JSON 响应协议。', 502)
        except (socket.timeout, TimeoutError):
            raise timeout_error()
        except http.client.IncompleteRead as error:
            raise transport_error('incomplete_read', '接收模型响应时连接中断，未收到完整结果。现有正文与审核意见已保留。',
                                  received_bytes=len(error.partial), expected_bytes=error.expected) from error
        except urllib.error.HTTPError as error:
            upstream = upstream_error_details(error, cfg)
            label = OUTPUT_SETTINGS.get(task, ('', '本次任务'))[1]
            connection = cfg.get('name') or cfg['model']
            message = '「%s」%s调用被服务商拒绝（HTTP %s）。本次输出额度 %s token，模型 %s。' % (connection, label, error.code, cap, cfg['model'])
            if upstream.get('message'): message += '服务商说明：' + upstream['message']
            else: message += '服务商未返回可读的错误说明。'
            parameter = upstream.get('param')
            if parameter: message += ' 错误参数：' + parameter + '。'
            if parameter in ('max_tokens', 'max_completion_tokens') or any(name in upstream.get('message', '') for name in ('max_tokens', 'max_completion_tokens')):
                message += ' 请在「模型管理 → %s → 编辑连接」检查输出额度参数和「%s」的额度；单项额度优先于连接默认值。' % (connection, label)
            details = {'transport': {'kind': 'http_status', 'task': task, 'http_status': error.code,
                                    'requested_max_tokens': cap, 'requested_token_parameter': token_parameter},
                       'connection': self.identity(cfg), 'upstream': upstream}
            raise AppError('UPSTREAM_ERROR', message, 502, retryable=error.code in (429, 500, 502, 503, 504), details=details)
        except urllib.error.URLError as error:
            if isinstance(error.reason, (socket.timeout, TimeoutError)): raise timeout_error() from error
            if isinstance(error.reason,socket.gaierror):
                raise transport_error('dns_resolution','模型地址或网络代理的域名无法解析，请检查网络和连接地址。本次请求未发出，当前进度已保留。',error.reason) from error
            raise transport_error('connection_interrupted', '模型连接中断，当前进度已保留。', error.reason) from error
        except socket.gaierror as error:
            raise transport_error('dns_resolution','模型地址或网络代理的域名无法解析，请检查网络和连接地址。本次请求未发出，当前进度已保留。',error) from error
        except (http.client.HTTPException, OSError) as error:
            raise transport_error('connection_interrupted', '模型连接在请求或接收响应时中断，现有内容已保留。', error) from error
        except (ValueError, UnicodeDecodeError):
            raise AppError('INVALID_MODEL_OUTPUT', '模型响应格式有误，请检查兼容协议。', 502)
        usage = self._usage(result, cfg, task)
        usage['requested_max_tokens'] = None if native else cap
        usage['requested_token_parameter'] = 'codex-managed' if native else token_parameter
        usage['request_timeout_seconds'] = timeout
        try:
            choices = result.get('choices') or []
            require(isinstance(choices, list) and choices and isinstance(choices[0], dict), 'INVALID_MODEL_OUTPUT', '模型响应缺少正文。', 502)
            choice = choices[0]
            if choice.get('finish_reason') == 'length':
                label = OUTPUT_SETTINGS.get(task, ('', '本次任务'))[1]
                message = '本次%s已按设置发送 %s token 输出额度，服务商返回了截断结果。请在模型设置中调整%s的输出额度后重试。' % (label, cap, label)
                if usage.get('reasoning_tokens'):
                    message += ' 其中 %s token 用于深度思考。' % usage['reasoning_tokens']
                raise AppError('INCOMPLETE_MODEL_OUTPUT', message, 502)
            output, repairs = self.response_object(result, task, with_repairs=True)
            if repairs: usage['format_repairs'] = repairs
            validator(output)
            if output.get('change_adjustments'):
                usage['change_kind_adjustments']=copy.deepcopy(output['change_adjustments'])
            if task=='model_review' and output.get('consistency_adjustments'):
                usage['review_consistency_adjustments']=copy.deepcopy(output['consistency_adjustments'])
            if task=='model_review' and output.get('category_adjustments'):
                usage['review_category_adjustments']=copy.deepcopy(output['category_adjustments'])
            if task=='model_review' and output.get('rule_reference_adjustments'):
                usage['review_rule_reference_adjustments']=copy.deepcopy(output['rule_reference_adjustments'])
            return output, usage
        except AppError as error:
            if task in ('writing','planning','rewriting') and error.code in ('INVALID_MODEL_OUTPUT','INCOMPLETE_CHAPTER_PLAN','INVALID_CHAPTER_PACING'):
                details = error.details if isinstance(error.details, dict) else {}
                details['output_validation'] = {**details.get('output_validation', {}), 'code':error.code, 'message':error.message}
                error.details = details
                error.retryable = True
            if task == 'model_review' and isinstance(error.details,dict) and error.details.get('output_validation',{}).get('kind')=='json_syntax':
                error.details['review_validation']=error.details['output_validation']
            if task == 'model_review' and error.code == 'INVALID_MODEL_OUTPUT':
                # Other malformed review fields use the same bounded review-only
                # retry path instead of escaping as an unrecoverable worker error.
                details = error.details if isinstance(error.details, dict) else {}
                if not details.get('review_validation'):
                    details['review_validation'] = {'kind': 'review_schema', 'message': error.message}
                error.details = details
                error.retryable = True
            error.details = {**(error.details if isinstance(error.details,dict) else {}),'usage': usage, 'response': result}
            raise

    @staticmethod
    def response_object(result, task=None, with_repairs=False):
        choices = result.get('choices') if isinstance(result, dict) else None
        require(isinstance(choices, list) and choices and isinstance(choices[0], dict),
                'INVALID_MODEL_OUTPUT', '模型响应缺少正文。', 502)
        choice = choices[0]
        require(choice.get('finish_reason') == 'stop', 'INCOMPLETE_MODEL_OUTPUT',
                '模型未正常完成输出（%s），请查看本次调用记录。' % choice.get('finish_reason'), 502)
        message = choice.get('message')
        content = message.get('content') if isinstance(message, dict) else None
        require(isinstance(content, str), 'INVALID_MODEL_OUTPUT', '模型正文格式有误。', 502)
        output, repairs = decode_object(content,task)
        return (output,repairs) if with_repairs else output

