"""Conservative review label normalization and budgeted classification retries."""
import copy
import unittest
from unittest.mock import Mock
from novel_app.editorial import CATEGORY_LAYERS, normalized_category
from novel_app.logic import AppError
from novel_app.provider import REVIEW_VERSION
import test_review_retry as fixture


def report(category='language/style',severity='review'):
    value=copy.deepcopy(fixture.GOOD)
    value['issues']=[{'category':category,'severity':severity,'quote':'她把信折好','explanation':'核对这段的动作表达。'}]
    if severity=='must_fix':value['passed']=False
    return value


class ReviewCategoriesTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.ReviewRetryTests(methodName='runTest');self.h.setUp()
        self.provider,self.worker,self.store=self.h.provider,self.h.worker,self.h.store
    def tearDown(self):self.h.tearDown()
    def review(self,output):
        context=self.store.context(self.h.pid,self.h.bid)
        with self.h.responses([output]):
            return self.provider.review(context,{'title':'山路','text':fixture.TEXT},100)

    def test_all_existing_categories_remain_unchanged(self):
        for value in CATEGORY_LAYERS:
            with self.subTest(value=value):self.assertEqual(normalized_category(value),value)

    def test_same_layer_labels_aliases_case_and_spacing_are_normalized(self):
        cases={'language/style':'language',' Style ／ language ':'language','language、repetition':'language',
               '语言表达':'language','文风':'style','character/narrative':'narrative','人物与场景':'narrative',
               'logic/knowledge/meaning':'continuity','事实与衔接':'continuity',' Timeline ':'timeline',
               '结构或叙事':'narrative','logic & evidence':'continuity','STYLE':'style'}
        for value,expected in cases.items():
            with self.subTest(value=value):self.assertEqual(normalized_category(value),expected)

    def test_ambiguous_unknown_missing_and_nonstring_categories_are_not_guessed(self):
        for value in ('language/logic','language/invented','language/','/style','language/character/logic','',None,[],{'language':True},True):
            with self.subTest(value=value):
                self.assertIsNone(normalized_category(value))
                with self.assertRaises(AppError) as caught:self.review(report(value))
                error=caught.exception
                self.assertTrue(error.retryable);self.assertEqual(error.code,'INVALID_MODEL_OUTPUT')
                self.assertEqual(error.details['review_validation']['kind'],'issue_category')
                self.assertEqual(error.details['review_validation']['value'],value)
                self.assertEqual(error.details['review_validation']['path'],'issues[0].category')

    def test_mixed_labels_keep_all_findings_and_reconcile_required_fixes(self):
        original=report();original['passed']=False
        original['issues']=[dict(original['issues'][0],category=category,severity=severity,explanation='问题 '+str(i))
            for i,(category,severity) in enumerate([('language/style','review'),('language/style','optional'),
            ('language/style','review'),('narrative','optional'),('logic','must_fix'),('logic','must_fix'),('logic','review')])]
        output,usage=self.review(original)
        self.assertEqual(len(output['issues']),7);self.assertFalse(output['passed'])
        self.assertEqual([i['category'] for i in output['issues']],['language']*3+['narrative']+['logic']*3)
        self.assertEqual([dict(i,category=j['category']) for i,j in zip(output['issues'],original['issues'])],original['issues'])
        self.assertTrue(output['layers']['language']['passed']);self.assertFalse(output['layers']['continuity']['passed'])
        self.assertEqual(output['consistency_adjustments'][0]['must_fix_count'],2)
        self.assertEqual(len(output['category_adjustments']),3);self.assertEqual(usage['review_category_adjustments'],output['category_adjustments'])
        d=self.store.create_draft(self.h.pid,self.h.bid,{'title':'山路','text':fixture.TEXT,'target_chars':100})
        saved=self.store.save_model_review(self.h.pid,self.h.bid,d['id'],output,d['version'],d['base_commit'],'mock',REVIEW_VERSION)
        self.assertEqual(saved['model_review']['category_adjustments'],output['category_adjustments'])
        self.assertEqual(len(saved['model_review']['issues']),7);self.assertFalse(saved['review']['model_passed'])
        self.assertTrue({i['issue_id'] for i in saved['model_review']['issues']} <= {i['issue_id'] for i in saved['review']['issues']})
        self.assertEqual(len(self.h.requests),1)

    def test_classification_does_not_relax_quotes_or_author_rule_levels(self):
        invalid=report();invalid['issues'][0]['quote']='没有出现在正文里的句子。'
        with self.assertRaises(AppError) as caught:self.review(invalid)
        self.assertEqual(caught.exception.details['review_validation']['kind'],'issue_quote')
        self.store.mutate(self.h.pid,self.h.bid,self.h.snap()['branch']['head'],'style',{
            'id':'author-optional','scope':'全书','description':'减少重复动作','priority':'optional'})
        invalid=report(severity='must_fix');invalid['issues'][0]['rule_ids']=['author-optional']
        with self.assertRaises(AppError) as caught:self.review(invalid)
        self.assertIn('等级',caught.exception.message)

    def test_unknown_classification_retries_same_chapter_and_counts_fees_once(self):
        self.h.create()
        with self.h.responses([report('language/logic'),report()]):self.h.drain()
        self.assertEqual(self.h.run_data()['status'],'completed');self.assertEqual(len(self.h.requests),2)
        self.provider.generate.assert_called_once();self.provider.rewrite.assert_not_called()
        feedback=self.h.sent_data(1)['review_retry_feedback']
        self.assertEqual(feedback['previous_error']['kind'],'issue_category')
        self.assertIn('保留有依据的问题及其等级',feedback['instruction'])
        self.assertEqual(self.h.sent_data(0)['chapter'],self.h.sent_data(1)['chapter'])
        p=self.h.job()['payload'];self.assertEqual(len(p['attempts']),4);self.assertAlmostEqual(p['usage']['cost'],.0014)
        self.assertEqual(len(p['review_failures']),1)

    def test_unrecognized_classification_stops_at_configured_retry_limit(self):
        self.provider.save({'review_retry_limit':1});self.h.create()
        with self.h.responses([report('invented')]*2):self.h.drain()
        self.assertEqual(len(self.h.requests),2);self.assertEqual(self.h.run_data()['status'],'paused')
        self.assertEqual(self.h.job()['error']['code'],'REVIEW_RETRY_EXHAUSTED');self.assertIn('分类',self.h.job()['error']['message'])
        self.assertEqual(self.store.draft(self.h.pid,self.h.bid,self.h.job()['payload']['draft_id'])['text'],fixture.TEXT)
        self.provider.rewrite.assert_not_called()

    def test_category_retry_honors_zero_limit(self):
        self.provider.save({'review_retry_limit':0});self.h.create()
        with self.h.responses([report(None)]):self.h.drain()
        self.assertEqual(len(self.h.requests),1);self.assertEqual(self.h.job()['error']['code'],'REVIEW_RETRY_EXHAUSTED')
        self.assertEqual(self.h.job()['payload']['review_retry']['count'],0)

    def test_cancelling_during_classification_failure_stops_before_retry(self):
        self.h.create()
        with self.h.responses([report('invented')],lambda *_:self.worker.control(self.h.pid,self.h.bid,self.h.rid,'cancel')):self.worker.tick()
        self.assertEqual(len(self.h.requests),1);self.assertEqual(self.h.run_data()['status'],'cancelled')
        self.provider.rewrite.assert_not_called()

    def test_classification_retry_checks_remaining_budget(self):
        self.provider.estimate=Mock(side_effect=lambda *a,**k:.002 if k.get('task')=='model_review' else .001)
        self.h.create(budget=.003)
        with self.h.responses([report('invented')]):self.worker.tick()
        self.assertEqual(len(self.h.requests),1);self.assertEqual(self.h.job()['error']['code'],'BUDGET_LIMIT_REACHED')
        self.worker.control(self.h.pid,self.h.bid,self.h.rid,'resume',budget=10)
        with self.h.responses([report()]):self.h.drain()
        self.assertEqual(self.h.run_data()['status'],'completed')
        self.assertEqual(self.h.sent_data(1)['review_retry_feedback']['previous_error']['kind'],'issue_category')
        self.provider.generate.assert_called_once();self.provider.rewrite.assert_not_called()

    def test_new_author_text_prevents_retrying_an_old_category_report(self):
        self.h.create()
        def edit(*_):
            d=self.store.draft(self.h.pid,self.h.bid,self.h.job()['payload']['draft_id'])
            self.store.update_draft(self.h.pid,self.h.bid,d['id'],{'version':d['version'],'text':d['text']+'作者补充。'})
        with self.h.responses([report('invented')],edit):self.worker.tick()
        self.assertEqual(len(self.h.requests),1);self.assertEqual(self.h.job()['error']['code'],'STALE_DRAFT')
        self.assertTrue(self.store.draft(self.h.pid,self.h.bid,self.h.job()['payload']['draft_id'])['text'].endswith('作者补充。'))

    def test_ten_chapter_batch_keeps_findings_and_continues_after_rewrite(self):
        self.h.create(max_chapters=10,auto_plan=True)
        with self.h.responses([report(severity='must_fix')]+[fixture.GOOD]*10):
            for _ in range(30):
                if not self.worker.tick():break
        self.assertEqual(self.h.run_data()['status'],'completed',self.h.job()['error'])
        self.assertEqual([c['seq'] for c in self.h.snap()['state']['chapters']],list(range(1,11)))
        self.assertEqual(self.provider.generate.call_count,10);self.provider.repair.assert_called_once()
        self.assertEqual(len(self.h.requests),11);self.assertEqual(self.h.run_data()['payload']['max_chapters'],10)
        self.assertTrue(any('核对这段的动作表达' in i['explanation'] for i in self.provider.repair.call_args.args[3]['issues']))
        first=self.h.run_data()['jobs'][0]['payload'];self.assertFalse(first.get('review_failures'))
        self.assertEqual(first['quality_round'],1)

    def test_prompt_example_uses_a_single_valid_category(self):
        self.review(report())
        prompt=self.h.requests[0]['messages'][0]['content']
        self.assertIn('每条只填写一个英文分类字符串',prompt)
        self.assertIn('"category":"language"',prompt);self.assertNotIn('使用 language/style',prompt)
