"""Usage totals retain unknown calls and distinguish conservative estimates."""
import math


def valid_counter(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def valid_cost(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


def normalize_usage(usage):
    """Keep malformed provider counters unknown and retain the reported value for diagnosis."""
    result = dict(usage)
    adjustments = list(result.get('usage_adjustments') or [])
    for key in ('input_tokens', 'output_tokens', 'cached_input_tokens', 'reasoning_tokens', 'cost'):
        value = result.get(key)
        valid = valid_cost(value) if key == 'cost' else valid_counter(value)
        parent = result.get('input_tokens' if key == 'cached_input_tokens' else 'output_tokens')
        if key in ('cached_input_tokens', 'reasoning_tokens') and valid and valid_counter(parent):
            valid = value <= parent
        if value is not None and not valid:
            adjustments.append({'field': key, 'received': value, 'reason': '用量字段需为有效非负数，明细不能超过总量。'})
            result[key] = None
    if adjustments: result['usage_adjustments'] = adjustments
    return result


def aggregate_usage(payload):
    attempts=payload.get('attempts',[])
    offset=payload.get('reconciled_attempt_count',0)
    records=([payload['reconciled_usage']] if payload.get('reconciled_usage') else [])+[a['usage'] for a in attempts[offset:]]
    if not records:return payload.get('usage',{})
    last=records[-1]
    result={'engine':last.get('engine','api'),'model':last.get('model'),'provider_response_id':last.get('provider_response_id'),'attempt_count':len(attempts)}
    result.update({key:last[key] for key in ('profile_id','profile_name','endpoint_hash') if key in last})
    result['models_used'] = list(dict.fromkeys(u['model'] for u in records if u.get('model')))
    for key in ('cost','input_tokens','output_tokens','cached_input_tokens','reasoning_tokens'):
        values=[u.get(key) for u in records]
        valid = valid_cost if key == 'cost' else valid_counter
        result[key]=sum(values) if all(valid(v) for v in values) else None
    result['cost_is_estimate']=any(u.get('cost_is_estimate') for u in records)
    result['cost_basis']='累计用量，费用含保守估算' if result['cost_is_estimate'] else '按已记录用量与配置单价累计'
    if records and all(u.get('billing_mode')=='chatgpt_subscription' for u in records):
        result['billing_mode']='chatgpt_subscription'
        result['cost_basis']='计入 Codex 账户用量；本 App 无额外 API 按量费用'
    if result['cost'] is None:result['cost_basis']='存在待核对的调用用量'
    return result
