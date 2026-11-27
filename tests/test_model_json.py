import json
import unittest
from novel_app.logic import AppError
from novel_app.model_json import decode_object
from novel_app.provider import Provider


class ModelJSONTests(unittest.TestCase):
    def test_valid_strings_and_escaped_json_examples_are_unchanged(self):
        value={'text':'原句：,"},"issues": []；逗号 ,} 和换行\n都保留。','items':[1,2]}
        parsed,repairs=decode_object(json.dumps(value,ensure_ascii=False),'model_review')
        self.assertEqual(parsed,value);self.assertEqual(repairs,[])

    def test_fenced_json_and_bom_are_supported(self):
        self.assertEqual(decode_object('\ufeff```json\n{"text":"正文"}\n```')[0],{'text':'正文'})

    def test_raw_string_line_breaks_and_tabs_preserve_decoded_manuscript(self):
        body='第一段。\r\n\n第二段\t保留缩进，路径 \\n 与引号 "原文"。'
        raw=json.dumps({'title':'本章','text':body,'changes':[]},ensure_ascii=False)
        raw=raw.replace('\\r\\n\\n','\r\n\n').replace('\\t','\t')
        result,repairs=decode_object(raw,'writing')
        self.assertEqual(result['text'],body)
        self.assertEqual([r['kind'] for r in repairs],['string_whitespace_escape']*4)

    def test_escaping_whitespace_does_not_accept_other_invalid_json(self):
        for raw in ('{"text":"甲\n乙\x00"}', '{"text":"甲\n乙","text":"丙"}',
                    '{"text":"甲\\\n乙"}', '{"text":"甲\n乙', '{"text":"甲\n"乙"}'):
            with self.subTest(raw=raw),self.assertRaises(AppError):decode_object(raw,'writing')

    def test_trailing_commas_are_removed_only_outside_strings(self):
        value,repairs=decode_object('{"text":"保留 ,}","items":[1,2,],}')
        self.assertEqual(value,{'text':'保留 ,}','items':[1,2]});self.assertEqual(len(repairs),2)

    def test_malformed_review_layer_boundary_preserves_all_report_content(self):
        report={'passed':True,'summary':'结果','layers':{k:{'passed':True,'summary':'本层结论。'} for k in ('language','narrative','continuity')},'issues':[],'changes':[]}
        raw=json.dumps(report,ensure_ascii=False,separators=(',',':')).replace('}},"issues"',',"},"issues"')
        value,repairs=decode_object(raw,'model_review')
        self.assertEqual(value,report);self.assertEqual(repairs[0]['kind'],'review_layer_boundary')
        with self.assertRaises(AppError):decode_object(raw,'writing')

    def test_missing_values_duplicates_truncation_and_guessed_quotes_are_rejected(self):
        for raw in ('{"value":','{"value":}', '{"x":1,"x":2}', '{"x":NaN}', '{"text":"甲"乙"}', '{"x":1', '{"x":1}{"y":2}'):
            with self.subTest(raw=raw),self.assertRaises(AppError) as raised:decode_object(raw,'model_review')
            self.assertEqual(raised.exception.details['output_validation']['kind'],'json_syntax')

    def test_a_length_terminated_response_is_not_locally_repaired(self):
        response={'choices':[{'finish_reason':'length','message':{'content':'{"value":1,}'}}]}
        with self.assertRaises(AppError) as raised:Provider.response_object(response,'model_review')
        self.assertEqual(raised.exception.code,'INCOMPLETE_MODEL_OUTPUT')
