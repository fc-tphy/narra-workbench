from quality_fixtures import fake_repair
import copy
import unittest
from unittest.mock import Mock
import test_continuation as fixture
from novel_app.logic import AppError, dump
from novel_app.editorial import validate_layers, issue_layer
from novel_app.review_recovery import recover_category_report


class ReviewCategoryRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.ContinuationTests(methodName='runTest');self.h.setUp()
        self.store,self.worker,self.provider=self.h.store,self.h.worker,self.h.provider
        self.pid,self.bid=self.h.pid,self.h.bid
        self.report={'passed':False,'summary':'有一处衔接需要修改。','layers':{key:{'passed':key!='continuity','summary':'本层结果。'} for key in ('language','narrative','continuity')},
                     'issues':[{'category':'continuity','severity':'must_fix','quote':'她将纸折好，放进衣袋。','explanation':'核对与前文的承接。'}],'changes':[]}
    def tearDown(self):self.h.tearDown()
    def fail(self,message='审核问题需要归入语言、人物场景或事实衔接的明确类别。'):
        raw={'id':'paid-report','choices':[{'finish_reason':'stop','message':{'content':dump(self.report)}}]}
        self.provider.review.side_effect=AppError('INVALID_MODEL_OUTPUT',message,502,
            details={'usage':{**fixture.USAGE,'provider_response_id':'paid-report'},'response':raw})
        rid=self.h.create()['run_id'];self.worker.tick()
        job=self.h.getrun(rid)['jobs'][0];self.provider.review.reset_mock();return job
    def test_continuity_is_a_valid_category_and_remains_in_its_layer(self):
        validate_layers(self.report);self.assertEqual(issue_layer(self.report['issues'][0]),'continuity')
    def test_unknown_category_and_inconsistent_conclusion_still_fail(self):
        for category,passed in [('invented',False),('continuity',True)]:
            report=copy.deepcopy(self.report);report['issues'][0]['category']=category;report['layers']['continuity']['passed']=passed
            with self.subTest(category=category,passed=passed),self.assertRaises(AppError):validate_layers(report)
    def test_saved_category_report_recovers_without_rewriting_or_new_usage(self):
        job=self.fail();before=self.store.draft(self.pid,self.bid,job['payload']['draft_id'])
        after=recover_category_report(self.worker,self.pid,self.bid,job['id'])
        self.assertEqual(after['text'],before['text']);self.assertEqual(after['chapter_id'],before['chapter_id'])
        self.assertTrue(after['review']['model_checked']);self.assertFalse(after['model_review']['passed'])
        self.assertEqual(after['model_review']['issues'][0]['category'],'continuity')
        current=self.h.getrun(job['run_id']);self.assertEqual(current['status'],'paused')
        self.assertEqual(current['jobs'][0]['payload']['usage'],job['payload']['usage'])
        self.provider.review.assert_not_called();self.provider.rewrite.assert_not_called()

    def test_saved_conclusion_conflict_recovers_and_resume_uses_its_findings(self):
        self.report['layers']['continuity']['passed']=True
        job=self.fail('事实与衔接的结论应与本层明确的必改问题一致；待复核和可选建议单独列出。')
        before=self.store.draft(self.pid,self.bid,job['payload']['draft_id']);head=self.h.snap()['branch']['head']
        restored=recover_category_report(self.worker,self.pid,self.bid,job['id'])
        self.assertEqual(restored['text'],before['text']);self.assertEqual(self.h.snap()['branch']['head'],head)
        current=self.h.getrun(job['run_id']);self.assertEqual(current['status'],'paused')
        self.assertEqual(current['jobs'][0]['payload']['usage'],job['payload']['usage'])
        self.assertEqual(restored['model_review']['consistency_adjustments'][0]['path'],'layers.continuity.passed')
        self.assertFalse(restored['model_review']['layers']['continuity']['passed'])
        self.provider.review.assert_not_called();self.provider.rewrite.assert_not_called()
        self.provider.review.side_effect=None
        self.provider.repair=Mock(side_effect=fake_repair)
        self.provider.review.side_effect=lambda ctx,d,n,**kw:({**copy.deepcopy(fixture.REVIEW),'repair_checks':[{'issue_id':t['issue_id'],'resolved':True,'explanation':'已核对','quote':'她又核对了一遍。'} for t in ctx.get('repair_targets',[])]},fixture.USAGE)
        self.worker.control(self.pid,self.bid,job['run_id'],'resume');self.h.drain()
        self.assertEqual(self.h.getrun(job['run_id'])['status'],'completed')
        self.provider.generate.assert_called_once();self.provider.repair.assert_called_once();self.provider.review.assert_called_once()
        self.assertTrue(self.provider.review.call_args.args[1]['text'].endswith('她又核对了一遍。'))
        self.assertEqual(self.h.snap()['counts']['chapters'],1)

    def test_saved_compound_categories_recover_every_issue_without_new_calls(self):
        source=self.report['issues'][0]
        self.report['layers']['continuity']['passed']=True
        self.report['issues']=[dict(source,category=category,severity=severity,explanation='问题 '+str(i))
            for i,(category,severity) in enumerate([('language/style','review'),('language/style','optional'),
            ('language/style','review'),('narrative','optional'),('logic','must_fix'),('logic','must_fix'),('logic','review')])]
        job=self.fail();before=self.store.draft(self.pid,self.bid,job['payload']['draft_id']);head=self.h.snap()['branch']['head']
        result=recover_category_report(self.worker,self.pid,self.bid,job['id'])
        self.assertEqual(result['text'],before['text']);self.assertEqual(result['chapter_id'],before['chapter_id'])
        self.assertEqual(self.h.snap()['branch']['head'],head);self.assertEqual(len(result['model_review']['issues']),7)
        self.assertEqual(len(result['model_review']['category_adjustments']),3)
        self.assertEqual(sum(i['severity']=='must_fix' for i in result['model_review']['issues']),2)
        self.assertFalse(result['model_review']['passed']);self.assertFalse(result['model_review']['layers']['continuity']['passed'])
        current=self.h.getrun(job['run_id']);self.assertEqual(current['status'],'paused')
        self.assertEqual(current['jobs'][0]['payload']['usage'],job['payload']['usage'])
        self.assertEqual(current['jobs'][0]['payload']['recovered_review']['category_adjustments'],result['model_review']['category_adjustments'])
        self.provider.review.assert_not_called();self.provider.rewrite.assert_not_called()
    def test_later_manual_edit_is_not_reviewed_with_old_response(self):
        job=self.fail();d=self.store.draft(self.pid,self.bid,job['payload']['draft_id'])
        self.store.update_draft(self.pid,self.bid,d['id'],{'version':d['version'],'text':d['text']+'新句子。'})
        with self.assertRaises(AppError) as e:recover_category_report(self.worker,self.pid,self.bid,job['id'])
        self.assertEqual(e.exception.code,'STALE_DRAFT');self.provider.review.assert_not_called()
    def test_cancelled_task_cannot_be_recovered(self):
        job=self.fail();self.worker.control(self.pid,self.bid,job['run_id'],'cancel')
        with self.assertRaises(AppError):recover_category_report(self.worker,self.pid,self.bid,job['id'])
    def test_later_scene_edit_is_not_reviewed_with_old_response(self):
        job=self.fail();d=self.store.draft(self.pid,self.bid,job['payload']['draft_id'])
        self.store.update_draft(self.pid,self.bid,d['id'],{'version':d['version'],'world_end':d['world_end']+1})
        with self.assertRaises(AppError) as e:recover_category_report(self.worker,self.pid,self.bid,job['id'])
        self.assertEqual(e.exception.code,'STALE_DRAFT');self.provider.review.assert_not_called()
    def test_multiline_quote_is_saved_as_exact_paragraph_spans(self):
        self.provider.generate.return_value=({'title':'两段','text':'她收好信。\n\n她走到门前。','changes':[]},fixture.USAGE)
        self.provider.generate.side_effect=None
        self.report['issues'][0]['quote']='她收好信。\n\n她走到门前。'
        job=self.fail();result=recover_category_report(self.worker,self.pid,self.bid,job['id'])
        issue=result['model_review']['issues'][0]
        self.assertEqual(issue['current_quote'],self.report['issues'][0]['quote'])
        self.assertEqual([s['quote'] for s in issue['source_spans']],['她收好信。','她走到门前。'])
        self.assertEqual([s['start_codepoint'] for s in issue['source_spans']],[0,0])
