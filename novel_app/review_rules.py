"""Keep internal finding labels distinct from author-owned language rule IDs."""
from .logic import AppError

MODEL_FINDING = 'MODEL-REVIEW'
INTERNAL_RULE_MARKERS = frozenset((MODEL_FINDING, 'FR-009', 'FR-016', 'CHAPTER-LENGTH'))


def prompt_rule_references(data):
    """Separate our known check labels from author-owned rule_ids, without editing text."""
    known = {r.get('id') for r in data.get('context', {}).get('language_rules', [])}
    def visit(value):
        if isinstance(value, dict):
            return {key: [visit(item) for item in field if not isinstance(item, str) or item not in INTERNAL_RULE_MARKERS or item in known]
                    if key == 'rule_ids' and isinstance(field, list) else visit(field)
                    for key, field in value.items()}
        if isinstance(value, list):
            return [visit(item) for item in value]
        return value
    return visit(data)


def validate_rule_references(output, rules):
    known = {r['id']: r for r in rules if r.get('id')}
    allowed = [{'id': key, 'priority': rule.get('priority', 'review')} for key, rule in known.items()]
    for index, item in enumerate(output['issues']):
        ids = item.get('rule_ids', [])
        def invalid(message, reason):
            raise AppError('INVALID_MODEL_OUTPUT', message, 502, retryable=True,
                details={'review_validation': {'kind': 'rule_reference', 'path': 'issues[%s].rule_ids' % index,
                    'reason': reason, 'received': ids, 'allowed_rules': allowed}})
        if not isinstance(ids, list) or not all(isinstance(key, str) for key in ids):
            invalid('审核引用的语言规则编号格式有误。', 'format')
        cleaned = [key for key in ids if key not in INTERNAL_RULE_MARKERS or key in known]
        if cleaned != ids:
            if not isinstance(output.get('rule_reference_adjustments'), list):
                output['rule_reference_adjustments'] = []
            output.setdefault('rule_reference_adjustments', []).append({
                'path': 'issues[%s].rule_ids' % index, 'before': list(ids), 'after': list(cleaned),
                'reason': '本地检查来源标记不属于作者语言规则编号。'})
            item['rule_ids'] = cleaned
        ids = cleaned
        if any(key not in known for key in ids):
            invalid('审核引用的语言规则不属于本次作品。', 'unknown_rule')
        if ids and item['severity'] == 'must_fix' and not any(known[key].get('priority') == 'must_fix' for key in ids):
            invalid('具体语言规则的等级应遵循作者设置，待复核或可选规则不能直接升级为必改。', 'priority')
