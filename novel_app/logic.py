import hashlib
import json
import re
import uuid
from datetime import datetime, timezone


def uid(prefix):
    return prefix + '_' + uuid.uuid4().hex[:20]


def now():
    return datetime.now(timezone.utc).isoformat()


def dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), sort_keys=True)


def digest(value):
    return hashlib.sha256((value if isinstance(value, str) else dump(value)).encode('utf-8')).hexdigest()


COUNT_WHITESPACE_V1 = frozenset(chr(n) for n in [*range(9, 14), *range(28, 33), 0x85, 0xA0, 0x1680, *range(0x2000, 0x200B), 0x2028, 0x2029, 0x202F, 0x205F, 0x3000])


def count_chars(text):
    return sum(c not in COUNT_WHITESPACE_V1 for c in text)


class AppError(Exception):
    def __init__(self, code, message, status=400, retryable=False, details=None):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status
        self.retryable, self.details = retryable, details

    def as_dict(self):
        return {'code': self.code, 'message': self.message, 'retryable': self.retryable, 'details': self.details}


def require(condition, code, message, status=400, **kw):
    if not condition:
        raise AppError(code, message, status, **kw)


def paragraphs(text, previous=None):
    # Preserve paragraph identity when text is unchanged; edits receive new identity.
    old = {}
    for p in previous or []:
        old.setdefault(p['text'], []).append(p['id'])
    out = []
    for match in re.finditer(r'[^\n]+', text):
        value = match.group()
        ids = old.get(value, [])
        out.append({'id': ids.pop(0) if ids else uid('para'), 'text': value, 'start_codepoint': match.start(), 'end_codepoint': match.end(), 'source_hash': digest(value)})
    return out


def timeline_validate(state, current_day=None):
    current = state['world_day'] if current_day is None else float(current_day)
    results = []
    for milestone in state['milestones']:
        if milestone.get('occurred_chapter_id'):
            continue
        day = milestone.get('day')
        if day is None:
            results.append({'id': milestone['id'], 'title': milestone['title'], 'status': 'unknown', 'message': '设置日期与前置行动后可计算行程。', 'path': [], 'slack': None})
            continue
        if day < current and not any(milestone.get('locks', {}).values()):
            continue
        tasks = {r['id']: r for r in milestone.get('requirements', [])}
        earliest, ends, visiting, order = {}, {}, set(), []
        def visit(key):
            require(key in tasks, 'INVALID_DEPENDENCY', '前置条件引用了不存在的节点。')
            require(key not in visiting, 'CYCLIC_PLAN', '前置条件存在循环，请拆成不同时间的行动。')
            if key in ends:
                return ends[key]
            visiting.add(key)
            item = tasks[key]
            duration = float(item.get('duration', 0))
            require(duration >= 0, 'INVALID_DURATION', '行动时长不能为负数。')
            start = max([current, float(item.get('earliest') or current)] + [visit(p) for p in item.get('after', [])])
            earliest[key] = start
            ends[key] = start + duration
            visiting.remove(key)
            order.append(key)
            return ends[key]
        try:
            for key in tasks:
                visit(key)
            finish = max(ends.values(), default=current)
            latest_end = {k: float(day) for k in tasks}
            for key in reversed(order):
                for predecessor in tasks[key].get('after', []):
                    latest_end[predecessor] = min(latest_end[predecessor], latest_end[key] - float(tasks[key].get('duration', 0)))
            path = [dict(tasks[k], earliest_start=earliest[k], earliest_end=ends[k], latest_start=latest_end[k]-float(tasks[k].get('duration', 0)), slack=latest_end[k]-ends[k]) for k in order]
            slack = float(day) - finish
            locked = milestone.get('locks', {}).get('time') and milestone.get('locks', {}).get('participation')
            status = 'blocked' if slack < 0 and locked else 'risk' if slack < 0 else 'ready' if tasks else 'unknown'
            message = ('现有路径至少缺少 %s 天。' % round(-slack, 2)) if slack < 0 else ('按当前行程，预留 %s 天。' % round(slack, 2)) if tasks else '已确定时间，前置条件尚未拆解。'
            results.append({'id': milestone['id'], 'title': milestone['title'], 'status': status, 'slack': slack, 'path': path, 'message': message, 'day': day})
        except AppError as error:
            results.append({'id': milestone['id'], 'title': milestone['title'], 'status': 'blocked', 'slack': None, 'path': [], 'message': error.message})
    return {'world_day': current, 'results': results, 'blocked': sum(r['status'] == 'blocked' for r in results), 'algorithm': 'DAG earliest/latest start; hard lower bounds; resource conflicts require author input'}


def issue(category, severity, explanation, quote='', revision_id='', paragraph=None, rule_ids=None, supported=True, suggested='', references=None):
    span = []
    if quote:
        start = (paragraph or {}).get('text', quote).find(quote)
        span = [{'revision_id': revision_id, 'paragraph_id': (paragraph or {}).get('id', ''), 'start_codepoint': max(0, start), 'end_codepoint': max(0, start) + len(quote), 'source_hash': digest((paragraph or {}).get('text', quote)), 'quote': quote}]
    return {'issue_id': uid('issue'), 'category': category, 'severity': severity, 'rule_ids': rule_ids or [], 'source_spans': span, 'reference_spans': references or [], 'evidence_status': 'supported' if supported else 'insufficient', 'explanation': explanation, 'suggested_action': 'local_rewrite' if suggested else 'author_review', 'uncertainty': '' if supported else '请结合前后场景确认这处表达。', 'affected_entities': [], 'extensions': {'suggested_text': suggested}, 'resolution': 'open'}


def review_text(state, draft, revisions=None):
    from .editorial import exact_terms,ordered_issues
    text = draft.get('text', '')
    paras = paragraphs(text)
    issues = []
    rid = draft.get('revision_id', draft.get('id', 'draft'))
    # Local checks may run again after a pause. Stable anchors and issue IDs let
    # an already-paid edit address the same findings without another request.
    for p in paras:
        p['id'] = 'para_' + digest([rid, digest(text), p['start_codepoint'], p['end_codepoint']])[:20]
    if not text.strip():
        issues.append(issue('structure', 'must_fix', '请先写入本章正文。'))
    for rule in state.get('style_rules', []):
        terms=exact_terms(rule)
        for term in terms:
            if term not in text:continue
            for p in paras:
                if term in p['text']:
                    # Scope and exceptions require context, so only unconditional whole-book rules can block.
                    hard = rule.get('priority') == 'must_fix' and rule.get('scope') == '全书' and not rule.get('exceptions')
                    severity = 'must_fix' if hard else 'optional' if rule.get('priority') == 'optional' else 'review'
                    replacement=str(rule.get('replacement') or '')
                    literal=replacement if len(terms)==1 and '\n' not in replacement else ''
                    title=str(rule.get('description','语言规则')).strip().split('\n')[0].lstrip('# ').strip()
                    title=title[:120]+('…' if len(title)>120 else '')
                    record=issue('language', severity, '命中语言规则「'+title+'」的词项“'+term+'”。' + ('存在适用范围或例外，请先确认归属。' if not hard else ''), term, rid, p, [rule['id']], supported=hard, suggested=literal)
                    record['extensions']['rewrite_guidance']=replacement if not literal else ''
                    issues.append(record)
    sentences = re.findall(r'[^。！？\n]{12,}[。！？]', text)
    seen = set()
    for sentence in sentences:
        if sentence in seen:
            p = next((p for p in paras if sentence in p['text']), None)
            issues.append(issue('repetition', 'optional', '本章出现重复长句；可能为有意回响，建议核对。', sentence, rid, p, supported=False))
            break
        seen.add(sentence)
    for protected in state.get('protected_spans', []):
        if protected.get('chapter_id') == draft.get('chapter_id') and protected.get('text') not in text:
            issues.append(issue('meaning', 'must_fix', '修改删除了受保护的伏笔、誓言或暗号：' + protected.get('text', '')))
    feasibility = timeline_validate(state, max(state['world_day'], draft.get('world_end', state['world_day'])))
    volume_id = draft.get('volume_id')
    for result in feasibility['results']:
        milestone = next((m for m in state['milestones'] if m['id'] == result['id']), {})
        if result['status'] == 'blocked' and milestone.get('volume_id') == volume_id:
            issues.append(issue('timeline', 'must_fix', result['title'] + '：' + result['message'], rule_ids=['FR-009', 'FR-016']))
    for change in draft.get('changes', []):
        quote = change.get('quote', '')
        if not quote or quote not in text:
            issues.append(issue('evidence', 'review', '候选状态变化缺少最终正文中的精确原句，将保留为未确认候选。', supported=False))
    from .quality import chapter_quality
    word_count = chapter_quality(state, draft)
    if word_count['enforce_length'] and word_count['remaining_chars']:
        issues.append(issue('word_count', 'must_fix', '本章 %s / %s 字，还差 %s 字。' % (word_count['chars'], word_count['target_chars'], word_count['remaining_chars']), rule_ids=['CHAPTER-LENGTH']))
    from .quality import draft_signature
    scope = [rid, draft_signature(draft), state['style_version'], state['plan_version']]
    for index, item in enumerate(issues):
        item['issue_id'] = 'issue_' + digest([scope, index, {k: v for k, v in item.items() if k != 'issue_id'}])[:20]
    return {'id': uid('review'), 'draft_hash': digest(text), 'style_version': state['style_version'], 'plan_version': state['plan_version'], 'created_at': now(), 'issues': ordered_issues(issues), 'word_count': word_count, 'checks': ['成稿语言规则的精确词项', '重复长句', '章节字数', '非空正文', '受保护原句', '已拆解时间约束', '候选变化原句'], 'limitations': '本地检查负责精确词项和明确约束；语境、句法与叙事质量由模型分层审核。'}


def meaning_risks(before, after):
    risks = []
    for name, pattern in [('承诺和确定程度', r'一定|保证|必须|尽量|也许|可能|绝不'), ('否定', r'没(?:有)?|不是|不能|不曾|绝不'), ('时间与数量', r'\d+|[一二三四五六七八九十百]+[天日年月时石两]')]:
        if re.findall(pattern, before) != re.findall(pattern, after):
            risks.append(name + '发生词项变化，需要作者确认。')
    return risks
