"""Synthetic patch responses and explicit item checks for worker flow tests."""
import copy
from novel_app.repairs import apply_repair_edits


def checked_report(data, report):
    if not isinstance(report, dict):
        return report
    report = copy.deepcopy(report)
    if isinstance(report, dict) and 'chapter' in data and data.get('repair_targets') and 'repair_checks' not in report:
        report['repair_checks'] = [{'issue_id': t['issue_id'], 'resolved': True,
            'explanation': '测试中的修改已经逐项确认。', 'quote': data['chapter']['text'][:12]} for t in data['repair_targets']]
    return report


def patch_response(data, text):
    return {'edits': [{'issue_ids': [t['issue_id'] for t in data['repair_targets']],
        'before': data['source_chapter']['text'], 'after': text, 'explanation': '按测试指定的结果处理清单。'}]}


def fake_repair(context, draw, chapter, feedback, minimum):
    data = {'repair_targets': feedback['repair_targets'], 'source_chapter': chapter}
    patch = patch_response(data, chapter['text'] + '她又核对了一遍。')
    return apply_repair_edits(chapter, data['repair_targets'], patch), {'engine': 'api', 'model': 'test-model', 'input_tokens': 100, 'output_tokens': 100, 'cost': .001}
