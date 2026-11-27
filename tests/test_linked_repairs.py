"""One finding can require consistent changes at several locations in the same chapter."""
import copy
import unittest

from novel_app.logic import AppError
from novel_app.repairs import apply_repair_edits


class LinkedRepairTests(unittest.TestCase):
    def setUp(self):
        self.chapter = {'title': '第二章', 'text': '阿箬递来十四包药。\n三日后，他用了三包。\n药还剩十一包。\n他关上门。'}
        self.targets = [{'issue_id': 'quantity', 'source_spans': [{'quote': '阿箬递来十四包药。'}],
                         'explanation': '初始应为十三包，使用三包后余量应为十包。'}]
        self.edits = [
            {'issue_ids': ['quantity'], 'before': '阿箬递来十四包药。', 'after': '阿箬递来十三包药。', 'explanation': '纠正初始数量。'},
            {'issue_ids': ['quantity'], 'before': '药还剩十一包。', 'after': '药还剩十包。', 'explanation': '初始减一后，同步减一剩余数量。'}]

    def test_primary_and_dependent_changes_apply_in_any_order(self):
        for edits in (self.edits, list(reversed(self.edits))):
            with self.subTest(edits=edits):
                original = copy.deepcopy(self.chapter)
                result = apply_repair_edits(self.chapter, self.targets, {'edits': edits})
                self.assertEqual(result['text'], '阿箬递来十三包药。\n三日后，他用了三包。\n药还剩十包。\n他关上门。')
                self.assertEqual(result['title'], '第二章'); self.assertEqual(self.chapter, original)
                self.assertEqual(result['touched_issue_ids'], ['quantity'])

    def test_secondary_change_alone_does_not_cover_the_original_finding(self):
        with self.assertRaises(AppError):
            apply_repair_edits(self.chapter, self.targets, {'edits': self.edits[1:]})

    def test_secondary_change_requires_an_explanation(self):
        for explanation in (None, '', '  ', 12):
            edits = copy.deepcopy(self.edits); edits[1]['explanation'] = explanation
            with self.subTest(explanation=explanation), self.assertRaises(AppError):
                apply_repair_edits(self.chapter, self.targets, {'edits': edits})

    def test_each_selected_finding_needs_its_own_primary_location(self):
        targets = self.targets + [{'issue_id': 'door', 'source_spans': [{'quote': '他关上门。'}]}]
        edits = copy.deepcopy(self.edits); edits[0]['issue_ids'].append('door')
        with self.assertRaises(AppError): apply_repair_edits(self.chapter, targets, {'edits': edits})
        edits.append({'issue_ids': ['door'], 'before': '他关上门。', 'after': '他拉上门闩。'})
        self.assertIn('拉上门闩', apply_repair_edits(self.chapter, targets, {'edits': edits})['text'])

    def test_related_edits_still_require_unique_nonoverlapping_originals(self):
        for tail in (
            {'issue_ids': ['quantity'], 'before': '包。', 'after': '袋。', 'explanation': '关联修改'},
            {'issue_ids': ['quantity'], 'before': '十一包', 'after': '十包', 'explanation': '重叠修改'},
            {'issue_ids': ['unknown'], 'before': '他关上门。', 'after': '他走了。', 'explanation': '未知问题'},
            {'issue_ids': ['quantity'], 'before': '不存在的句子', 'after': '新句子', 'explanation': '缺少定位'},
        ):
            output = {'edits': self.edits + [tail]}; before = copy.deepcopy(output)
            with self.subTest(tail=tail), self.assertRaises(AppError):
                apply_repair_edits(self.chapter, self.targets, output)
            self.assertEqual(output, before)

    def test_missing_selected_issue_rejects_whole_patch(self):
        targets = self.targets + [{'issue_id': 'door', 'source_spans': [{'quote': '他关上门。'}]}]
        with self.assertRaises(AppError) as error:
            apply_repair_edits(self.chapter, targets, {'edits': self.edits})
        self.assertEqual(error.exception.code, 'REPAIR_INCOMPLETE')

    def test_author_request_can_add_a_location_without_a_review_quote(self):
        targets = self.targets + [{'issue_id': 'author_request', 'source_spans': []}]
        edits = self.edits + [{'issue_ids': ['author_request'], 'before': '他关上门。', 'after': '他关上门，点起灯。'}]
        self.assertTrue(apply_repair_edits(self.chapter, targets, {'edits': edits})['text'].endswith('点起灯。'))

    def test_cross_paragraph_quote_accepts_separate_edits_with_surrounding_context(self):
        chapter = {'title':'井下', 'text':'落土打在灯上。他连拉六下急停。\n\n绞架停了。井口又落下一块石头。\n\n主绳还垂在原位。'}
        targets = [{'issue_id':'signal','current_quote':'他连拉六下急停。\n\n绞架停了。',
                    'source_spans':[{'quote':'他连拉六下急停。'},{'quote':'绞架停了。'}]}]
        edits = [
            {'issue_ids':['signal'],'before':'落土打在灯上。他连拉六下急停。','after':'落土打在灯上。他连拉六下求援。'},
            {'issue_ids':['signal'],'before':'绞架停了。井口又落下一块石头。','after':'绞架收紧。井口又落下一块石头，绞架放慢了。'},
            {'issue_ids':['signal'],'before':'主绳还垂在原位。','after':'主绳已经绷紧。','explanation':'同步后文绳索状态。'}]
        result = apply_repair_edits(chapter,targets,{'edits':edits})
        self.assertEqual(result['text'],'落土打在灯上。他连拉六下求援。\n\n绞架收紧。井口又落下一块石头，绞架放慢了。\n\n主绳已经绷紧。')
        self.assertIn('六下急停',chapter['text'])

    def test_later_source_span_is_a_valid_primary_location(self):
        targets = [{'issue_id':'quantity','source_spans':[{'quote':'阿箬递来十四包药。'},{'quote':'药还剩十一包。'}]}]
        self.assertIn('还剩十包',apply_repair_edits(self.chapter,targets,{'edits':self.edits[1:]})['text'])

    def test_overlapping_quote_and_edit_need_not_contain_each_other(self):
        chapter = {'title':'夜路','text':'他站在门旁，雨点打在袖口。他攥紧信纸。'}
        target = [{'issue_id':'rain','current_quote':'门旁，雨点打在袖口。他攥紧'}]
        result = apply_repair_edits(chapter,target,{'edits':[{'issue_ids':['rain'],'before':'他站在门旁，雨点打在袖口。','after':'他退进门内，袖口还滴着水。'}]})
        self.assertEqual(result['text'],'他退进门内，袖口还滴着水。他攥紧信纸。')

    def test_same_words_at_an_unrelated_location_do_not_anchor_the_edit(self):
        chapter = {'title':'余药','text':'桌上剩十一包。\n药箱里剩十一包。'}
        targets = [{'issue_id':'box','current_quote':'药箱里剩十一包。'}]
        with self.assertRaises(AppError):
            apply_repair_edits(chapter,targets,{'edits':[{'issue_ids':['box'],'before':'桌上剩十一包。','after':'桌上剩十包。','explanation':'修改数量。'}]})

    def test_missing_current_quote_cannot_fall_back_to_an_obsolete_span(self):
        targets = [{'issue_id':'quantity','current_quote':'已经删掉的原句。','source_spans':[{'quote':'阿箬递来十四包药。'}]}]
        with self.assertRaises(AppError):apply_repair_edits(self.chapter,targets,{'edits':self.edits})
