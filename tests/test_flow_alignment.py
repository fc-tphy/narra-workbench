"""Cross-step instructions, actual request budgets and paid-response provenance."""
import copy
import json
import unittest
from unittest.mock import Mock, patch

import test_prose_policy as fixture
import test_ideation_flow as idea_fixture
import test_review_category_recovery as recovery_fixture
import test_review_isolation as isolation_fixture
from novel_app.emotion_policy import DEFAULT_EMOTION_PROMPT
from novel_app.logic import uid, AppError
from novel_app.provider import Provider, REVIEW_VERSION
from novel_app.review_recovery import recover_saved_review
from planning_fixtures import fake_plan
from quality_fixtures import patch_response


class FlowAlignmentTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.ProsePolicyTests(methodName='runTest');self.h.setUp()
        self.store,self.provider,self.worker=self.h.store,self.h.provider,self.h.worker
        self.pid,self.bid=self.h.pid,self.h.bid

    def tearDown(self):self.h.tearDown()

    def test_new_book_full_idea_and_single_fields_share_emotion_requirements(self):
        h=idea_fixture.IdeationFlowTests(methodName='runTest');h.setUp()
        try:
            request,_=h.request('all',copy.deepcopy(idea_fixture.OUTPUT))
            self.assertEqual(request['messages'][0]['content'].count(DEFAULT_EMOTION_PROMPT),1)
            request,_=h.request('title',{'title':'山外长生'})
            self.assertEqual(request['messages'][0]['content'].count(DEFAULT_EMOTION_PROMPT),1)
            self.assertEqual(json.loads(request['messages'][1]['content'])['field'],'title')
        finally:h.tearDown()

    def test_batch_instruction_survives_planning_writing_review_and_targeted_repair(self):
        instruction='本批写两人合作修桥，保留争执之后逐渐信任的过程。'
        self.provider.plan_next=Provider.plan_next.__get__(self.provider)
        self.worker.create_run(self.pid,self.bid,{'expected_head':self.h.snap()['branch']['head'],'idempotency_key':uid('run'),
            'engine':'api','mode':'automatic','max_chapters':2,'budget':10,'use_dice':False,'plan_overrides':{'goal':instruction}})
        reviews=[]
        def response(data):
            if 'next_chapter' in data:return fake_plan(data['context'],data['next_chapter'])[0]
            if 'repair_targets' in data and 'source_chapter' in data:
                return patch_response(data,data['source_chapter']['text']+'她决定先听完对方的话。')
            if 'chapter' in data:
                reviews.append(data)
                if len(reviews)==1:
                    report=copy.deepcopy(fixture.GOOD);report['passed']=False;report['layers']['language']['passed']=False
                    report['issues']=[{'category':'language','severity':'must_fix','quote':'她把药篓放在门边','explanation':'调整不连贯的表达。'}]
                    return report
                return copy.deepcopy(fixture.GOOD)
            return copy.deepcopy(fixture.CHAPTER)
        self.h.invoke(lambda:[self.worker.tick() for _ in range(6)],[response]*16)
        self.assertEqual(self.h.snap()['counts']['chapters'],2)
        for request in self.h.requests:
            data=json.loads(request['messages'][1]['content'])
            if 'next_chapter' in data:self.assertEqual(data['run_instruction'],instruction)
            else:self.assertEqual(data['context'].get('batch_instruction'),instruction)
        self.assertEqual(len(reviews),3)

    def test_repair_budget_uses_the_same_prompt_as_the_actual_request(self):
        context=self.h.context();chapter={'title':'门边','text':'她仍在等回信。门外有人敲门。','changes':[]}
        targets=[{'issue_id':'selected','source_spans':[{'quote':'她仍在等回信。'}]}]
        feedback={'repair_targets':targets}
        edits={'edits':[{'issue_ids':['selected'],'before':'她仍在等回信。','after':'她仍在等回信，不肯答应新的邀约。','explanation':'让期待影响选择。'}]}
        self.h.invoke(lambda:self.provider.repair(context,None,chapter,feedback,1),[edits])
        sent=self.h.requests[-1]['messages'][0]['content']
        payload={'context':context,'draft':chapter,'feedback':feedback}
        self.assertEqual(self.provider.estimate(payload,task='rewriting'),self.provider.estimate(payload,system=sent,task='rewriting'))

    def test_recovered_old_review_does_not_claim_to_cover_new_default_rules(self):
        h=recovery_fixture.ReviewCategoryRecoveryTests(methodName='runTest');h.setUp()
        try:
            job=h.fail()
            # Simulate a paid response created by a version that did not record its review prompt.
            with h.store.transaction() as db:
                payload=json.loads(db.execute('SELECT payload FROM jobs WHERE id=?',(job['id'],)).fetchone()[0])
                payload.get('review_retry',{}).pop('review_contract',None)
                for row in payload.get('review_failures',[]):row.pop('review_contract',None)
                from novel_app.logic import dump
                db.execute('UPDATE jobs SET payload=? WHERE id=?',(dump(payload),job['id']))
            before=h.store.draft(h.pid,h.bid,job['payload']['draft_id'])
            restored=recover_saved_review(h.worker,h.pid,h.bid,job['id'])
            self.assertNotEqual(restored['model_review']['review_version'],REVIEW_VERSION)
            self.assertFalse(restored['review']['model_requirements_current'])
            self.assertEqual(restored['text'],before['text']);h.provider.review.assert_not_called()
        finally:h.tearDown()

    def test_manual_revision_intent_reaches_followup_review_without_editing_the_source(self):
        h=isolation_fixture.ReviewIsolationTests(methodName='runTest');h.setUp()
        try:
            before=h.source_row();note='保留人物的冷漠，仅补足他作决定的依据。'
            h.rid=h.worker.create_run(h.pid,h.bid,{'expected_head':h.d['base_commit'],'idempotency_key':uid('run'),
                'engine':'api','operation':'rewrite','draft_id':h.d['id'],'draft_version':h.d['version'],
                'mode':'collaborative','budget':10,'rewrite_note':note})['run_id']
            h.worker.tick()
            self.assertEqual(h.job()['status'],'awaiting_accept')
            self.assertEqual(h.provider.review.call_args.args[0].get('author_revision_instruction'),note)
            self.assertEqual(h.source_row(),before)
        finally:h.tearDown()

    def test_review_version_changes_invalidate_paid_cache_even_when_text_is_the_same(self):
        self.worker.create_run(self.pid,self.bid,{'expected_head':self.h.snap()['branch']['head'],'idempotency_key':uid('run'),
            'engine':'api','mode':'collaborative','max_chapters':1,'budget':10,'use_dice':False})
        run=self.worker.list_runs(self.pid,self.bid)[0];job=run['jobs'][0]
        payload={'context':self.h.context(),'title':fixture.CHAPTER['title'],'text':fixture.TEXT,'minimum_chars':100}
        call=Mock(return_value=(copy.deepcopy(fixture.GOOD),{'engine':'api','model':'test','input_tokens':100,'output_tokens':100,'cost':.001}))
        self.worker._quality_call(job,run,run['payload'],'reviewing',payload,call)
        self.worker._quality_call(job,run,run['payload'],'reviewing',payload,call)
        self.assertEqual(call.call_count,1)
        with patch('novel_app.provider.REVIEW_VERSION','reviewer-test-updated'):
            self.worker._quality_call(job,run,run['payload'],'reviewing',payload,call)
        self.assertEqual(call.call_count,2)

    def test_repair_prompt_changes_invalidate_the_repair_result_cache(self):
        self.worker.create_run(self.pid,self.bid,{'expected_head':self.h.snap()['branch']['head'],'idempotency_key':uid('run'),
            'engine':'api','mode':'collaborative','max_chapters':1,'budget':10,'use_dice':False})
        draft=self.store.create_draft(self.pid,self.bid,{'title':'门边','text':fixture.TEXT,'target_chars':100})
        run=self.worker.list_runs(self.pid,self.bid)[0];job=run['jobs'][0]
        payload={'context':self.h.context(),'draft':draft,'feedback':{'repair_targets':[{'issue_id':'selected'}]}}
        call=Mock(return_value=(copy.deepcopy(fixture.CHAPTER),{'engine':'api','model':'test','input_tokens':100,'output_tokens':100,'cost':.001}))
        self.worker._quality_call(job,run,run['payload'],'rewriting',payload,call)
        self.worker._quality_call(job,run,run['payload'],'rewriting',payload,call)
        self.assertEqual(call.call_count,1)
        with patch('novel_app.provider.REPAIR_BASE_PROMPT','本次定点修改有新的必要要求。'):
            self.worker._quality_call(job,run,run['payload'],'rewriting',payload,call)
        self.assertEqual(call.call_count,2)

    def test_recovery_rejects_changed_chapter_targets_even_if_prose_is_unchanged(self):
        h=recovery_fixture.ReviewCategoryRecoveryTests(methodName='runTest');h.setUp()
        try:
            job=h.fail();draft=h.store.draft(h.pid,h.bid,job['payload']['draft_id'])
            h.store.update_draft(h.pid,h.bid,draft['id'],{'version':draft['version'],'target_chars':draft['target_chars']+100})
            with self.assertRaises(AppError) as caught:recover_saved_review(h.worker,h.pid,h.bid,job['id'])
            self.assertEqual(caught.exception.code,'STALE_DRAFT')
            h.provider.review.assert_not_called()
            self.assertEqual(h.store.draft(h.pid,h.bid,draft['id'])['text'],draft['text'])
        finally:h.tearDown()

    def test_current_paid_review_keeps_provenance_and_usage_when_recovered(self):
        h=recovery_fixture.ReviewCategoryRecoveryTests(methodName='runTest');h.setUp()
        try:
            job=h.fail();before=h.store.draft(h.pid,h.bid,job['payload']['draft_id'])
            restored=recover_saved_review(h.worker,h.pid,h.bid,job['id'])
            current=h.h.getrun(job['run_id'])['jobs'][0]['payload']
            self.assertEqual(restored['model_review']['review_version'],REVIEW_VERSION)
            self.assertTrue(restored['review']['model_requirements_current'])
            self.assertTrue(current['recovered_review']['matches_current_requirements'])
            self.assertEqual(current['usage'],job['payload']['usage'])
            self.assertEqual(restored['text'],before['text']);h.provider.review.assert_not_called()
        finally:h.tearDown()

    def test_old_passing_report_cannot_auto_accept_but_author_can_save_without_a_review(self):
        h=recovery_fixture.ReviewCategoryRecoveryTests(methodName='runTest');h.setUp()
        try:
            h.report=copy.deepcopy(fixture.GOOD)
            job=h.fail()
            with patch('novel_app.provider.REVIEW_BASE_PROMPT','新增的审核要求'):
                restored=recover_saved_review(h.worker,h.pid,h.bid,job['id'])
            data={'version':restored['version'],'expected_head':restored['base_commit']}
            with self.assertRaises(AppError) as caught:h.store.accept_draft(h.pid,h.bid,restored['id'],data)
            self.assertEqual(caught.exception.code,'MODEL_REVIEW_REQUIRED')
            saved=h.store.save_manuscript(h.pid,h.bid,restored['id'],data)
            self.assertEqual(saved['save_info']['review_status'],'stale')
            self.assertEqual(h.store.revision(h.pid,h.bid,saved['revision_id'])['text'],restored['text'])
            h.provider.review.assert_not_called()
        finally:h.tearDown()

    def test_same_version_with_changed_prompt_is_not_marked_as_current_on_recovery(self):
        h=recovery_fixture.ReviewCategoryRecoveryTests(methodName='runTest');h.setUp()
        try:
            job=h.fail()
            with patch('novel_app.provider.REVIEW_BASE_PROMPT','新增的审核要求'):
                restored=recover_saved_review(h.worker,h.pid,h.bid,job['id'])
            self.assertNotEqual(restored['model_review']['review_version'],REVIEW_VERSION)
            self.assertFalse(h.h.getrun(job['run_id'])['jobs'][0]['payload']['recovered_review']['matches_current_requirements'])
            h.provider.review.assert_not_called()
        finally:h.tearDown()
