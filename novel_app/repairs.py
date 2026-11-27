"""Issue-specific edits and explicit verification of the original review findings."""
import copy
import re

from .logic import require, digest


def open_issues(draft):
    report = draft.get('review') or {}
    require(report.get('draft_hash') == digest(draft['text']), 'REPAIR_REVIEW_STALE', '当前文字已有变化，请审核当前版本后按意见修改。', 409)
    pending = remaining_targets(draft)
    for item in pending:
        if item.get('current_quote'):
            item['source_spans'] = [{'quote': item['current_quote']}]
    keys = {i['issue_id'] for i in pending}
    return pending + [i for i in report.get('issues', []) if i.get('resolution', 'open') == 'open'
                      and i['issue_id'] not in keys]


def repair_targets(draft, selected):
    issues = open_issues(draft)
    require(isinstance(selected, list) and selected and all(isinstance(x, str) for x in selected),
            'REPAIR_ISSUES_REQUIRED', '请选择本次要修改的审核问题。')
    require(set(selected) <= {i['issue_id'] for i in issues}, 'REPAIR_REVIEW_STALE', '审核问题已更新，请重新选择本次要修改的问题。', 409)
    return [copy.deepcopy(i) for i in issues if i['issue_id'] in selected]


def target_ranges(chapter, target):
    """Locate review evidence in this manuscript, including split paragraph quotes."""
    text = chapter['text']
    current = target.get('current_quote')
    if current:
        start = text.find(current)
        return True, [(start, start + len(current))] if start >= 0 else []
    spans = [s for s in target.get('source_spans', []) if s.get('quote')]
    ranges = []
    for span in spans:
        quote = span['quote']
        # Local findings may quote identical words in different paragraphs.
        located = False
        if span.get('paragraph_id') and span.get('source_hash'):
            candidates = []
            for p in re.finditer(r'[^\n]+', text):
                pid = 'para_' + digest([chapter.get('revision_id', chapter.get('id', 'draft')), digest(text), p.start(), p.end()])[:20]
                start, end = span.get('start_codepoint'), span.get('end_codepoint')
                if (digest(p.group()) == span['source_hash']
                        and isinstance(start, int) and isinstance(end, int) and 0 <= start < end <= len(p.group())
                        and p.group()[start:end] == quote):
                    position = (p.start() + start, p.start() + end)
                    if pid == span['paragraph_id']:
                        ranges.append(position); located = True; break
                    candidates.append(position)
            if not located and len(candidates) == 1:
                ranges.extend(candidates); located = True
        if not located and text.count(quote) == 1:
            start = text.index(quote); ranges.append((start, start + len(quote)))
    return bool(spans), ranges


def apply_repair_edits(chapter, targets, output):
    edits = output.get('edits')
    require(isinstance(edits, list) and edits, 'NO_REPAIR_CHANGE', '模型没有给出可应用的修改，已保留当前稿和问题清单。', 502)
    wanted = {i['issue_id']: i for i in targets}
    anchors = {key: target_ranges(chapter, target) for key, target in wanted.items()}
    spans, touched, anchored = [], set(), set()
    for edit in edits:
        require(isinstance(edit, dict), 'INVALID_REPAIR_EDIT', '修改内容格式有误。', 502)
        before, after, ids = edit.get('before'), edit.get('after'), edit.get('issue_ids')
        require(isinstance(before, str) and before and isinstance(after, str) and before != after,
                'INVALID_REPAIR_EDIT', '修改必须提供不同的原句与替换文字。', 502)
        require(isinstance(ids, list) and ids and all(isinstance(x, str) and x in wanted for x in ids),
                'INVALID_REPAIR_EDIT', '修改未对应本次选中的审核问题。', 502)
        require(chapter['text'].count(before) == 1, 'INVALID_REPAIR_EDIT', '修改原句不能唯一定位，请提供完整的连续原文。', 502)
        start = chapter['text'].index(before)
        for key in ids:
            has_quote, ranges = anchors[key]
            if not has_quote or any(start < end and begin < start + len(before) for begin, end in ranges):
                anchored.add(key)
            else:
                require(isinstance(edit.get('explanation'), str) and edit['explanation'].strip(),
                        'INVALID_REPAIR_EDIT', '关联修改需要说明与所选问题的关系。', 502)
        spans.append((start, start + len(before), after)); touched.update(ids)
    spans.sort()
    require(touched == set(wanted), 'REPAIR_INCOMPLETE', '修改结果遗漏了本次选中的问题或补充要求，已保留原稿。', 502)
    require(anchored == set(wanted), 'INVALID_REPAIR_EDIT', '修改结果未处理所选问题引用的原文，已保留原稿。', 502)
    require(all(a[1] <= b[0] for a, b in zip(spans, spans[1:])), 'INVALID_REPAIR_EDIT', '多处修改有重叠，请合并为一处连续修改。', 502)
    text = chapter['text']
    for start, end, after in reversed(spans):
        text = text[:start] + after + text[end:]
    require(text.strip(), 'INVALID_REPAIR_EDIT', '修改后的正文不能为空。', 502)
    output.update({'title': chapter['title'], 'text': text, 'changes': [], 'repair_edits': copy.deepcopy(edits), 'touched_issue_ids': sorted(touched)})
    return output


def validate_repair_checks(output, targets, text):
    if not targets:
        return
    checks = output.get('repair_checks')
    ids = [i['issue_id'] for i in targets]
    require(isinstance(checks, list) and len(checks) == len(ids)
            and all(isinstance(c, dict) and isinstance(c.get('issue_id'), str) for c in checks)
            and set(c['issue_id'] for c in checks) == set(ids),
            'REPAIR_CHECK_MISSING', '复核没有逐项回答原审核问题，已保留候选与问题清单。', 502)
    for check in checks:
        require(isinstance(check.get('resolved'), bool) and isinstance(check.get('explanation'), str)
                and check['explanation'].strip() and isinstance(check.get('quote'), str),
                'REPAIR_CHECK_INVALID', '逐项复核需要解决状态、说明和当前正文依据。', 502)
        require((check['quote'] and check['quote'] in text) or (check['resolved'] and not check['quote']),
                'REPAIR_CHECK_INVALID', '逐项复核的依据无法定位当前候选正文。', 502)


def remaining_targets(draft):
    checks = {c['issue_id']: c for c in (draft.get('model_review') or {}).get('repair_checks', [])}
    result = []
    for target in draft.get('repair_targets', []):
        check = checks.get(target['issue_id'])
        if check and check.get('resolved'):
            continue
        item = copy.deepcopy(target)
        if check:
            item.update(current_quote=check['quote'], previous_verification=check['explanation'])
        result.append(item)
    return result
