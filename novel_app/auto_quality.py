"""Independent expansion and focused correction rounds for generated chapters."""
import copy

from .logic import count_chars, require
from .repairs import remaining_targets


def quality_limits(value):
    require(isinstance(value, dict) and set(value) == {'expansions', 'repairs'},
            'INVALID_QUALITY_LIMITS', '请分别填写补字数和按问题修改的次数。')
    result = {}
    for key, raw in value.items():
        try:
            number = int(raw)
        except (ValueError, TypeError, OverflowError):
            number = -1
        require(not isinstance(raw, bool) and number >= 0
                and (not isinstance(raw, float) or raw == number),
                'INVALID_QUALITY_LIMITS', '自动修改次数请填写非负整数，0 表示不自动执行。')
        result[key] = number
    return result


def automatic_rounds(progress, draft, target):
    saved = progress.get('automatic_quality_rounds')
    if saved is not None:
        return dict(saved)
    # Older jobs shared a single counter. Classify their saved input versions;
    # an expansion must not consume a correction opportunity.
    rounds = {'expansions': 0, 'repairs': 0}
    count = int(progress.get('quality_round', 0))
    history = draft.get('rewrite_history', [])[-count:] if count else []
    for previous in history:
        key = 'expansions' if count_chars(previous.get('text', '')) < target else 'repairs'
        rounds[key] += 1
    rounds['repairs'] += max(0, count - len(history))
    return rounds


def mandatory_targets(draft):
    targets = []
    seen = set()
    for item in remaining_targets(draft) + draft['review']['issues']:
        if item.get('severity') != 'must_fix' or item.get('resolution', 'open') != 'open':
            continue
        item = copy.deepcopy(item)
        quote = item.get('current_quote') or '\n\n'.join(s.get('quote', '') for s in item.get('source_spans', []))
        key = item['issue_id']
        if key in seen:
            continue
        seen.add(key)
        if quote:
            item['current_quote'] = quote
        targets.append(item)
    return targets
