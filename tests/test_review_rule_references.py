"""Internal finding labels must neither stall a batch nor weaken author rules."""
import copy
import json
import unittest
from unittest.mock import Mock

import test_review_retry as fixture
import test_review_category_recovery as recovery_fixture
from novel_app.logic import AppError
from novel_app.review_recovery import recover_saved_review
from novel_app.review_rules import prompt_rule_references


def report(ids, severity='review'):
    out=copy.deepcopy(fixture.GOOD)
    out['passed']=severity!='must_fix';out['layers']['language']['passed']=out['passed']
    out['issues']=[{'category':'language','severity':severity,'rule_ids':ids,
                   'quote':'她把信折好','explanation':'核对动作的表达。'}]
    return out


class RuleReferenceTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.ReviewRetryTests(methodName='runTest');self.h.setUp()
        self.store,self.provider,self.worker=self.h.store,self.h.provider,self.h.worker
    def tearDown(self):self.h.tearDown()
    def context(self):return self.store.context(self.h.pid,self.h.bid)
    def validate(self,output,context=None):
        self.provider.validate_review(output,context or self.context(),{'title':'山路','text':fixture.TEXT})
        return output
    def rule(self,priority='must_fix'):
        self.store.mutate(self.h.pid,self.h.bid,self.h.snap()['branch']['head'],'style',
            {'id':'author-rule','scope':'全书','description':'让动作顺序明确。','priority':priority})

    def test_internal_label_is_normalized_without_losing_issue_or_severity(self):
        output=report(['MODEL-REVIEW'],'must_fix');original=copy.deepcopy(output['issues'][0])
        self.validate(output)
        self.assertEqual(output['issues'][0],{**original,'rule_ids':[]})
        self.assertFalse(output['passed']);self.assertEqual(len(output['issues']),1)
        self.assertEqual(output['rule_reference_adjustments'][0]['before'],['MODEL-REVIEW'])

    def test_real_ids_survive_internal_label_normalization(self):
        self.rule();output=self.validate(report(['MODEL-REVIEW','author-rule'],'must_fix'))
        self.assertEqual(output['issues'][0]['rule_ids'],['author-rule'])

    def test_unknown_ids_and_priority_conflicts_still_require_valid_audit(self):
        self.rule('optional')
        for ids,reason in [(['other-book-rule'],'unknown_rule'),(['MODEL-REVIEW','other-book-rule'],'unknown_rule'),
                           (['MODEL-REVIEW','author-rule'],'priority'),('MODEL-REVIEW','format')]:
            with self.subTest(ids=ids),self.assertRaises(AppError) as caught:self.validate(report(ids,'must_fix'))
            self.assertTrue(caught.exception.retryable)
            self.assertEqual(caught.exception.details['review_validation']['reason'],reason)

    def test_outgoing_findings_strip_only_internal_rule_fields_without_mutation(self):
        self.rule();data={'context':self.context(),'source_chapter':{'text':'原文中写着 MODEL-REVIEW。'},
            'feedback':{'issues':[{'rule_ids':['MODEL-REVIEW','author-rule']}]},
            'repair_targets':[{'issue_id':'original-issue','rule_ids':['MODEL-REVIEW']}]}
        before=copy.deepcopy(data);clean=prompt_rule_references(data)
        self.assertEqual(data,before);self.assertEqual(clean['source_chapter'],before['source_chapter'])
        self.assertEqual(clean['feedback']['issues'][0]['rule_ids'],['author-rule'])
        self.assertEqual(clean['repair_targets'][0],{'issue_id':'original-issue','rule_ids':[]})

    def test_actual_repair_and_review_requests_do_not_leak_fallback_ids(self):
        self.h.create()
        self.provider.repair=Mock(wraps=self.provider.__class__.repair.__get__(self.provider))
        def patch(data):
            self.assertEqual(data['repair_targets'][0]['rule_ids'],[])
            self.assertEqual(data['feedback']['issues'][0]['rule_ids'],[])
            return {'edits':[{'issue_ids':[data['repair_targets'][0]['issue_id']],
                'before':data['source_chapter']['text'],'after':fixture.TEXT+'她向前一步。','explanation':'核对动作'}]}
        with self.h.responses([report([],'must_fix'),patch,fixture.GOOD]):self.h.drain()
        self.assertEqual(self.h.run_data()['status'],'completed',self.h.job()['error'])
        self.assertEqual(self.h.sent_data(2)['repair_targets'][0]['rule_ids'],[])
        self.assertEqual(self.h.sent_data(2)['context']['repair_targets'][0]['rule_ids'],[])
        self.assertIn('MODEL-REVIEW',self.store.draft(self.h.pid,self.h.bid,self.h.job()['payload']['draft_id'])['repair_targets'][0]['rule_ids'])

    def test_unknown_id_retries_same_text_without_rewriting(self):
        self.h.create()
        with self.h.responses([report(['invented']),report([])]):self.h.drain()
        self.assertEqual(self.h.run_data()['status'],'completed');self.assertEqual(len(self.h.requests),2)
        self.provider.repair.assert_not_called();self.provider.rewrite.assert_not_called()
        first,second=self.h.sent_data(0),self.h.sent_data(1)
        self.assertEqual(first['chapter'],second['chapter'])
        self.assertEqual(second['review_retry_feedback']['previous_error']['kind'],'rule_reference')
        p=self.h.job()['payload'];self.assertEqual(len(p['review_failures']),1);self.assertEqual(len(p['attempts']),4)

    def test_internal_label_alone_needs_no_extra_paid_review(self):
        self.h.create()
        with self.h.responses([report(['MODEL-REVIEW'])]):self.h.drain()
        self.assertEqual(self.h.run_data()['status'],'completed');self.assertEqual(len(self.h.requests),1)
        self.assertTrue(self.h.job()['payload']['model_review']['rule_reference_adjustments'])

    def test_unresolvable_rule_ids_exhaust_configured_retry_count(self):
        self.h.create()
        with self.h.responses([report(['invented'])]*3):self.h.drain()
        self.assertEqual(self.h.job()['error']['code'],'REVIEW_RETRY_EXHAUSTED')
        self.assertIn('规则编号或等级',self.h.job()['error']['message'])
        self.assertEqual(len(self.h.requests),3);self.provider.repair.assert_not_called()

    def test_rule_priority_retry_preserves_author_choice(self):
        self.rule('optional');self.h.create()
        with self.h.responses([report(['author-rule'],'must_fix'),report(['author-rule'],'optional')]):self.h.drain()
        self.assertEqual(self.h.run_data()['status'],'completed');self.provider.repair.assert_not_called()
        self.assertEqual(self.h.snap()['state']['style_rules'][0]['priority'],'optional')

    def test_quote_checks_are_not_relaxed_by_internal_marker(self):
        output=report(['MODEL-REVIEW']);output['issues'][0]['quote']='原文里没有。'
        with self.assertRaises(AppError) as caught:self.validate(output)
        self.assertEqual(caught.exception.details['review_validation']['kind'],'issue_quote')

    def test_other_malformed_review_fields_also_retry_without_rewriting(self):
        self.h.create();bad=copy.deepcopy(fixture.GOOD);bad['changes']='不是数组'
        with self.h.responses([bad,fixture.GOOD]):self.h.drain()
        self.assertEqual(self.h.run_data()['status'],'completed');self.assertEqual(len(self.h.requests),2)
        self.assertEqual(self.h.sent_data(1)['review_retry_feedback']['previous_error']['kind'],'review_schema')
        self.provider.repair.assert_not_called();self.provider.rewrite.assert_not_called()

    def test_rule_retry_keeps_budget_and_zero_retry_limit(self):
        self.provider.save({'review_retry_limit':0});self.h.create()
        with self.h.responses([report(['invented'])]):self.h.drain()
        self.assertEqual(len(self.h.requests),1);self.assertEqual(self.h.job()['error']['code'],'REVIEW_RETRY_EXHAUSTED')
        self.assertEqual(self.store.draft(self.h.pid,self.h.bid,self.h.job()['payload']['draft_id'])['text'],fixture.TEXT)


class RuleReferenceRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.h=recovery_fixture.ReviewCategoryRecoveryTests(methodName='runTest');self.h.setUp()
    def tearDown(self):self.h.tearDown()

    def test_saved_report_is_recovered_without_model_calls_or_manuscript_edit(self):
        self.h.report['issues'][0]['rule_ids']=['MODEL-REVIEW']
        job=self.h.fail('审核引用的语言规则不属于本次作品。')
        before=self.h.store.draft(self.h.pid,self.h.bid,job['payload']['draft_id']);snap=self.h.h.snap()
        result=recover_saved_review(self.h.worker,self.h.pid,self.h.bid,job['id'])
        self.assertEqual(result['text'],before['text']);self.assertEqual(self.h.h.snap()['state'],snap['state'])
        self.assertEqual(self.h.h.getrun(job['run_id'])['jobs'][0]['payload']['attempts'],job['payload']['attempts'])
        self.assertFalse(result['model_review']['passed']);self.assertTrue(result['model_review']['rule_reference_adjustments'])
        self.h.provider.review.assert_not_called();self.h.provider.rewrite.assert_not_called()

    def test_recovery_rejects_foreign_rule_instead_of_discarding_it(self):
        self.h.report['issues'][0]['rule_ids']=['unknown-rule']
        job=self.h.fail('审核引用的语言规则不属于本次作品。')
        before=self.h.store.draft(self.h.pid,self.h.bid,job['payload']['draft_id'])
        with self.assertRaises(AppError):recover_saved_review(self.h.worker,self.h.pid,self.h.bid,job['id'])
        self.assertEqual(self.h.store.draft(self.h.pid,self.h.bid,job['payload']['draft_id']),before)


if __name__=='__main__':unittest.main()
