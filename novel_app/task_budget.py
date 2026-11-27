"""Shared cumulative budgets; checkpoint writers retain concurrent top-ups."""
import json
from .logic import require
from .usage import valid_cost

TABLES = {'run': 'runs', 'story': 'story_jobs', 'planning': 'planning_jobs',
          'sample': 'style_samples', 'idea': 'idea_jobs'}


def merge_budget(db, kind, task_id, payload):
    row = db.execute('SELECT payload FROM ' + TABLES[kind] + ' WHERE id=?', (task_id,)).fetchone()
    if row:
        saved = json.loads(row['payload'])
        values = [p.get('budget') for p in (payload, saved) if valid_cost(p.get('budget'))]
        if values: payload['budget'] = max(values)
        if 'budget_updates' in saved: payload['budget_updates'] = saved['budget_updates']
    return payload


def refresh_budget(store, kind, task_id, payload):
    with store.connect() as db:
        return merge_budget(db, kind, task_id, payload)


def valid_budget(value):
    require(valid_cost(value) and value > 0, 'INVALID_BUDGET', '请填写大于零的有效预算。')
    return float(value)


def budget_summary(payload, records=None):
    """Unknown costs remain unknown; reservations are never counted twice."""
    records = records if records is not None else [payload]
    known = estimated = held = 0.0
    unknown = 0
    tokens = {'input_tokens': 0, 'output_tokens': 0}
    unknown_tokens = False
    account_usage = any(isinstance(p,dict) and p.get('transport')=='codex_cli' for p in (payload.get('model_routes') or {}).values())
    for record in records:
        offset = record.get('reconciled_attempt_count', 0)
        attempts = ([{'usage': record['reconciled_usage']}] if record.get('reconciled_usage') else []) + record.get('attempts', [])[offset:]
        if not attempts and record.get('usage'): attempts = [{'usage': record['usage']}]
        for attempt in attempts:
            usage = attempt.get('usage') or {}
            account_usage = account_usage or usage.get('billing_mode') == 'chatgpt_subscription'
            cost = usage.get('cost')
            if valid_cost(cost):
                known += cost
                if usage.get('cost_is_estimate'): estimated += cost
            else:
                unknown += 1
            for key in tokens:
                value = usage.get(key)
                if valid_cost(value): tokens[key] += value
                else: unknown_tokens = True
        active = record.get('active_call')
        if active:
            call = active if isinstance(active, dict) else record.get('active_request', {})
            reserve = call.get('reservation', call.get('reserved_cost', record.get('active_reservation', record.get('reserved_cost', 0))))
            if valid_cost(reserve): held += reserve
    cap = payload.get('budget')
    cap = cap if valid_cost(cap) else None
    return {'limit': cap, 'spent': known, 'reserved': held, 'estimated': estimated,
            'unknown_calls': unknown, 'remaining': max(0, cap-known-held) if cap is not None and not unknown else None,
            'unknown_tokens': unknown_tokens, **({'account_usage':True} if account_usage else {}), **tokens}
