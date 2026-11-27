"""A chapter revision must never replace its source with the next chapter."""
import copy,json,unittest
from unittest.mock import Mock
import test_prose_policy as fixture
from novel_app.logic import AppError,uid
from novel_app.provider import REVIEW_VERSION

TITLE='第一章 骨里有剑'
SOURCE={'title':TITLE,'text':fixture.TEXT,'changes':[]}
CONTINUATION={'title':'第二章 黑风涧','text':'天没亮，他背着药篓离开山门。'*20,'changes':[]}
USAGE={'engine':'api','model':'test-model','input_tokens':100,'output_tokens':100,'cost':.001}


class RewriteScopeTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.ProsePolicyTests(methodName='runTest');self.h.setUp();self.store=self.h.store;self.provider=self.h.provider;self.worker=self.h.worker;self.pid=self.h.pid;self.bid=self.h.bid
        self.d=self.store.create_draft(self.pid,self.bid,{'title':TITLE,'text':fixture.TEXT,'target_chars':100})
    def tearDown(self):self.h.tearDown()
    def run_rewrite(self):
        return self.worker.create_run(self.pid,self.bid,{'expected_head':self.d['base_commit'],'idempotency_key':uid('run'),'engine':'api','operation':'rewrite','draft_id':self.d['id'],'draft_version':self.d['version'],'mode':'collaborative','max_chapters':1,'budget':10,'rewrite_note':''})

    def test_rewrite_request_calls_it_source_not_previous_and_locks_identity(self):
        self.h.invoke(lambda:self.provider.rewrite(self.h.context(),None,self.d,{},100),[SOURCE]);request=self.h.requests[0];data=json.loads(request['messages'][1]['content'])
        self.assertNotIn('previous_chapter',data);self.assertEqual(data['source_chapter']['text'],self.d['text']);self.assertEqual(data['source_chapter']['seq'],1);self.assertEqual(data['revision_task']['chapter_id'],self.d['chapter_id']);self.assertEqual(data['revision_task']['title'],TITLE)
        self.assertIn('不能续写下一章',request['messages'][0]['content'])

    def test_provider_rejects_continuation_and_retains_usage_evidence(self):
        with self.assertRaises(AppError) as raised:self.h.invoke(lambda:self.provider.rewrite(self.h.context(),None,self.d,{},100),[CONTINUATION])
        self.assertEqual(raised.exception.code,'REWRITE_SCOPE_MISMATCH');self.assertIn('usage',raised.exception.details);self.assertIn('response',raised.exception.details)
        self.assertEqual(self.store.draft(self.pid,self.bid,self.d['id'])['text'],self.d['text'])

    def test_storage_rejects_wrong_chapter_before_modifying_text_or_history(self):
        for output in (CONTINUATION,{**SOURCE,'seq':2},{**SOURCE,'chapter_id':'another-chapter'}):
            with self.subTest(output=output['title']),self.assertRaises(AppError):self.store.save_generated_output(self.pid,self.bid,self.d['id'],output,self.d['version'],'unused-job')
            now=self.store.draft(self.pid,self.bid,self.d['id']);self.assertEqual(now['version'],self.d['version']);self.assertEqual(now['text'],self.d['text']);self.assertFalse(now.get('rewrite_history'))

    def test_same_chapter_revision_preserves_original_and_metadata(self):
        revised={**SOURCE,'text':self.d['text']+'她把门打开。'};saved=self.store.save_generated_output(self.pid,self.bid,self.d['id'],revised,self.d['version'],'unit-rewrite')
        self.assertEqual(saved['title'],TITLE);self.assertEqual(saved['chapter_id'],self.d['chapter_id']);self.assertEqual(saved['seq'],1);self.assertEqual(saved['rewrite_history'][0]['text'],self.d['text']);self.assertEqual(saved['text'],revised['text'])

    def test_failed_network_scope_check_does_not_trigger_review_or_overwrite_source(self):
        run=self.run_rewrite();self.provider.review=Mock()
        self.h.invoke(lambda:self.worker.tick(),[CONTINUATION]);data=self.worker.list_runs(self.pid,self.bid)[0];job=data['jobs'][0]
        self.assertEqual(data['status'],'paused');self.assertEqual(job['error']['code'],'REWRITE_SCOPE_MISMATCH');self.assertEqual(len(job['payload']['attempts']),1);self.assertIsNotNone(job['payload']['failed_output']);self.provider.review.assert_not_called()
        now=self.store.draft(self.pid,self.bid,self.d['id']);self.assertEqual(now['text'],self.d['text']);self.assertEqual(now['title'],TITLE)

    def test_storage_guard_also_catches_a_bypassed_provider_with_a_paid_cached_result(self):
        self.run_rewrite();self.provider.rewrite=Mock(return_value=(CONTINUATION,USAGE));self.provider.review=Mock();self.worker.tick();job=self.worker.list_runs(self.pid,self.bid)[0]['jobs'][0]
        self.assertEqual(job['error']['code'],'REWRITE_SCOPE_MISMATCH');self.assertEqual(job['payload']['quality_history'][0]['output'],CONTINUATION);self.assertEqual(job['payload']['usage']['cost'],.001);self.assertEqual(self.store.draft(self.pid,self.bid,self.d['id'])['text'],self.d['text']);self.provider.review.assert_not_called()

    def test_force_rewrite_uses_existing_review_feedback_and_nonempty_instruction(self):
        output=copy.deepcopy(fixture.GOOD);output['issues']=[{'category':'language','severity':'optional','quote':'她把药篓放在门边','explanation':'保留信息，调整句法。'}]
        self.d=self.store.save_model_review(self.pid,self.bid,self.d['id'],output,self.d['version'],self.d['base_commit'],'test-model',REVIEW_VERSION)
        self.run_rewrite();self.provider.rewrite=Mock(return_value=(SOURCE,USAGE));self.provider.review=Mock(return_value=(fixture.GOOD,USAGE));self.worker.tick()
        feedback=self.provider.rewrite.call_args.args[3];self.assertTrue(feedback['instruction']);self.assertTrue(any(i['explanation']=='保留信息，调整句法。' for i in feedback['issues']));self.assertEqual(feedback['priority'],'language_first')

    def test_changed_head_prevents_applying_an_old_revision(self):
        self.h.save();before=self.store.draft(self.pid,self.bid,self.d['id'])
        with self.assertRaises(AppError) as raised:self.store.save_generated_output(self.pid,self.bid,self.d['id'],SOURCE,before['version'],'unit-rewrite')
        self.assertEqual(raised.exception.code,'STALE_HEAD');self.assertEqual(self.store.draft(self.pid,self.bid,self.d['id'])['text'],self.d['text'])

    def test_empty_draft_can_be_filled_with_its_generated_title(self):
        d=self.store.create_draft(self.pid,self.bid,{'title':'未命名章节','text':'','target_chars':100});saved=self.store.save_generated_output(self.pid,self.bid,d['id'],SOURCE,d['version'],'unit-initial')
        self.assertEqual(saved['title'],TITLE);self.assertEqual(saved['text'],SOURCE['text'])
