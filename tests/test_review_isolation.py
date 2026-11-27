"""A standalone review cannot write prose; a revision needs explicit adoption."""
import copy
import json
import unittest
from unittest.mock import Mock, patch

import test_prose_policy as fixture
from novel_app.logic import AppError, uid
from novel_app.quality import draft_signature
from novel_app.provider import REVIEW_VERSION

USAGE={'engine':'api','model':'test-model','input_tokens':100,'output_tokens':100,'cost':.001}
TITLE='第一章 骨里有剑'
REVISED=fixture.TEXT+'她把门打开，让来人进屋。'
BAD={**fixture.GOOD,'passed':False,'summary':'这段语言需要调整。','layers':{k:{'passed':k!='language','summary':'本层检查。'} for k in ('language','narrative','continuity')},'issues':[{'category':'language','severity':'must_fix','quote':'她把药篓放在门边','explanation':'需要调整句法。'}]}


class ReviewIsolationTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.ProsePolicyTests(methodName='runTest');self.h.setUp()
        self.store=self.h.store;self.provider=self.h.provider;self.worker=self.h.worker;self.pid=self.h.pid;self.bid=self.h.bid
        self.d=self.store.create_draft(self.pid,self.bid,{'title':TITLE,'text':fixture.TEXT,'target_chars':100})
        self.provider.generate=Mock();self.provider.plan_next=Mock()
        self.provider.review=Mock(return_value=(copy.deepcopy(fixture.GOOD),USAGE))
        self.provider.rewrite=Mock(return_value=({'title':TITLE,'text':REVISED,'changes':[]},USAGE))
    def tearDown(self):self.h.tearDown()
    def source_row(self):
        with self.store.connect() as db:return dict(db.execute('SELECT * FROM drafts WHERE id=?',(self.d['id'],)).fetchone())
    def start(self,op='rewrite',mode='collaborative'):
        self.rid=self.worker.create_run(self.pid,self.bid,{'expected_head':self.d['base_commit'],'idempotency_key':uid('run'),'engine':'api','operation':op,'draft_id':self.d['id'],'draft_version':self.d['version'],'mode':mode,'budget':10})['run_id']
        self.worker.tick()
        return self.job()
    def job(self):return next(r for r in self.worker.list_runs(self.pid,self.bid) if r['id']==self.rid)['jobs'][0]
    def proposal(self):return self.store.rewrite_proposal(self.pid,self.bid,self.job()['payload']['proposal_id'])
    def resolve(self,data=None,apply=True):
        view=self.proposal();p=view['proposal'];d=view['source']
        return self.store.resolve_rewrite_proposal(self.pid,self.bid,p['id'],data or {'expected_head':d['base_commit'],'source_version':d['version'],'proposal_version':p['version']},apply=apply)

    def test_standalone_review_reports_failure_and_shortness_without_any_writing(self):
        self.d=self.store.update_draft(self.pid,self.bid,self.d['id'],{'version':self.d['version'],'target_chars':9999})
        self.provider.review.return_value=(copy.deepcopy(BAD),USAGE)
        job=self.start('review');current=self.store.draft(self.pid,self.bid,self.d['id'])
        self.assertEqual(job['status'],'completed');self.assertEqual(current['text'],self.d['text']);self.assertEqual(current['title'],TITLE)
        self.assertFalse(current['review']['model_passed']);self.assertTrue(any(i['category']=='word_count' for i in current['review']['issues']))
        self.provider.rewrite.assert_not_called();self.provider.generate.assert_not_called();self.provider.plan_next.assert_not_called()
        self.assertEqual(current['rewrite_proposals'],[])

    def test_review_and_save_does_not_rewrite_or_publish_failed_manuscript(self):
        self.provider.review.return_value=(copy.deepcopy(BAD),USAGE)
        job=self.start('review','automatic');current=self.store.draft(self.pid,self.bid,self.d['id'])
        self.assertEqual(job['status'],'completed');self.assertEqual(current['text'],self.d['text']);self.assertEqual(self.h.snap()['counts']['chapters'],0)
        self.assertTrue(current['review']['issues']);self.provider.rewrite.assert_not_called()

    def test_review_quote_error_retries_only_review_and_preserves_source(self):
        # Use the real provider validator and mock only the network.
        self.provider.review=self.h.provider.__class__.review.__get__(self.provider)
        with patch.object(self.worker,'tick',wraps=self.worker.tick):
            self.h.invoke(lambda:self.start('review'),[fixture.BAD,fixture.GOOD])
        current=self.store.draft(self.pid,self.bid,self.d['id'])
        self.assertEqual(current['text'],self.d['text']);self.provider.rewrite.assert_not_called()
        self.assertEqual(self.job()['payload']['review_retry']['count'],1);self.assertEqual(len(self.h.requests),2)

    def test_correcting_a_report_flag_does_not_turn_standalone_review_into_writing(self):
        self.provider.review=self.h.provider.__class__.review.__get__(self.provider)
        report=copy.deepcopy(BAD);report['passed']=True;report['layers']['language']['passed']=True
        report['issues'][0]['category']='language/style'
        self.h.invoke(lambda:self.start('review','automatic'),[report])
        current=self.store.draft(self.pid,self.bid,self.d['id'])
        self.assertEqual(self.job()['status'],'completed');self.assertEqual(current['text'],self.d['text'])
        self.assertFalse(current['model_review']['passed']);self.assertEqual(len(current['model_review']['issues']),1)
        self.assertEqual(self.h.snap()['counts']['chapters'],0);self.assertEqual(len(self.h.requests),1)
        self.provider.rewrite.assert_not_called();self.provider.generate.assert_not_called();self.provider.plan_next.assert_not_called()

    def test_explicit_rewrite_preserves_entire_source_row_even_in_automatic_mode(self):
        before=self.source_row();head=self.h.snap()['branch']['head'];job=self.start(mode='automatic')
        self.assertEqual(self.source_row(),before);self.assertEqual(job['status'],'awaiting_accept')
        view=self.proposal();self.assertTrue(view['can_apply']);self.assertEqual(view['proposal']['text'],REVISED);self.assertTrue(view['proposal']['model_review']['passed'])
        snapshot=self.h.snap();self.assertEqual(snapshot['branch']['head'],head);self.assertEqual(snapshot['counts']['drafts'],1);self.assertEqual(snapshot['counts']['chapters'],0)
        self.assertEqual(snapshot['drafts'][0]['id'],self.d['id']);self.assertEqual(snapshot['drafts'][0]['seq'],1);self.assertEqual(len(snapshot['drafts'][0]['rewrite_proposals']),1)
        activity=self.worker.activity(self.pid,self.bid)['runs'][0]['current_job'];self.assertEqual(activity['chapter']['draft_id'],self.d['id']);self.assertEqual(activity['proposal_id'],view['proposal']['id'])

    def test_same_title_with_changed_story_is_still_only_a_proposal(self):
        self.provider.rewrite.return_value=({'title':TITLE,'text':'五年后，他已经到达另一个国家。'*30,'changes':[]},USAGE)
        before=self.source_row();self.start();self.assertEqual(self.source_row(),before)
        self.assertTrue(self.proposal()['proposal']['text'].startswith('五年后'));self.assertEqual(self.h.snap()['counts']['chapters'],0)

    def test_adoption_is_explicit_preserves_history_and_rebinds_review_evidence(self):
        review=copy.deepcopy(fixture.GOOD);review['issues']=[{**BAD['issues'][0],'severity':'optional'}]
        self.provider.review.return_value=(review,USAGE);self.start();p=self.proposal()['proposal'];old=self.source_row()
        adopted=self.resolve();self.assertEqual(adopted['text'],REVISED);self.assertEqual(adopted['chapter_id'],self.d['chapter_id']);self.assertEqual(adopted['seq'],1)
        self.assertEqual(adopted['rewrite_history'][-1]['text'],self.d['text']);self.assertEqual(adopted['version'],old['version']+1)
        self.assertEqual(adopted['model_review']['signature'],draft_signature(adopted));self.assertEqual(adopted['model_review']['issues'][0]['source_spans'][0]['revision_id'],self.d['id'])
        self.assertEqual(adopted['rewrite_proposals'],[]);self.assertEqual(self.job()['status'],'completed');self.assertEqual(self.h.snap()['counts']['chapters'],0)
        self.assertEqual(self.store.draft(self.pid,self.bid,p['id'])['status'],'proposal_applied')
        with self.assertRaises(AppError):self.resolve()
        # The audited proposal can be saved as this same chapter without a second paid review.
        self.store.accept_draft(self.pid,self.bid,adopted['id'],{'expected_head':adopted['base_commit'],'version':adopted['version']})
        self.assertEqual(self.h.snap()['counts']['chapters'],1);self.provider.review.assert_called_once()

    def test_discard_keeps_original_and_paid_records(self):
        before=self.source_row();self.start();payload=copy.deepcopy(self.job()['payload']);pid=self.proposal()['proposal']['id']
        self.resolve(apply=False);self.assertEqual(self.source_row(),before);self.assertEqual(self.job()['payload'],payload)
        self.assertEqual(self.store.draft(self.pid,self.bid,pid)['status'],'proposal_discarded');self.assertEqual(self.h.snap()['drafts'][0]['rewrite_proposals'],[])

    def test_adoption_saves_revised_summary_instead_of_original_summary(self):
        old_summary = '来人尚未进屋，药篓放在门边。'
        new_summary = '药篓放在门边，她打开门，让来人进屋。'
        with self.store.transaction() as db:
            source = json.loads(db.execute('SELECT payload FROM drafts WHERE id=?', (self.d['id'],)).fetchone()[0])
            source['story_summary'] = old_summary
            db.execute('UPDATE drafts SET payload=? WHERE id=?', (json.dumps(source, ensure_ascii=False), self.d['id']))
        self.provider.rewrite.return_value = ({'title': TITLE, 'text': REVISED, 'changes': [], 'story_summary': new_summary}, USAGE)
        self.provider.review.return_value = ({**copy.deepcopy(fixture.GOOD), 'story_summary': new_summary}, USAGE)
        self.start()
        self.assertEqual(self.store.draft(self.pid, self.bid, self.d['id'])['story_summary'], old_summary)
        adopted = self.resolve()
        self.assertEqual(adopted['story_summary'], new_summary)
        self.assertEqual(adopted['rewrite_history'][-1]['story_summary'], old_summary)
        saved = self.store.accept_draft(self.pid, self.bid, adopted['id'],
            {'expected_head': adopted['base_commit'], 'version': adopted['version']})
        revision = self.store.revision(self.pid, self.bid, saved['revision_id'])
        self.assertEqual(revision['story_summary'], new_summary)
        self.provider.review.assert_called_once()

    def test_changed_source_after_preview_rejects_old_adoption(self):
        self.start();p=self.proposal()['proposal'];d=self.proposal()['source']
        self.store.update_draft(self.pid,self.bid,d['id'],{'version':d['version'],'text':d['text']+'作者的新句子。'})
        with self.assertRaises(AppError) as error:self.resolve({'expected_head':d['base_commit'],'source_version':d['version'],'proposal_version':p['version']})
        self.assertEqual(error.exception.code,'STALE_REWRITE_SOURCE');self.assertFalse(self.proposal()['can_apply'])
        self.assertTrue(self.store.draft(self.pid,self.bid,d['id'])['text'].endswith('作者的新句子。'))

    def test_changed_source_during_call_keeps_paid_output_without_overwriting(self):
        def output(*args):
            d=self.store.draft(self.pid,self.bid,self.d['id']);self.store.update_draft(self.pid,self.bid,d['id'],{'version':d['version'],'text':d['text']+'作者的新句子。'})
            return {'title':TITLE,'text':REVISED,'changes':[]},USAGE
        self.provider.rewrite.side_effect=output;job=self.start()
        self.assertEqual(job['error']['code'],'STALE_REWRITE_SOURCE');self.assertEqual(job['payload']['quality_history'][0]['output']['text'],REVISED)
        self.assertEqual(job['payload']['usage']['cost'],.001);self.provider.review.assert_not_called()

    def test_changed_head_wrong_branch_and_stale_candidate_version_reject_adoption(self):
        self.start();p=self.proposal()['proposal'];d=self.proposal()['source']
        with self.assertRaises(AppError):self.resolve({'expected_head':d['base_commit'],'source_version':d['version'],'proposal_version':p['version']-1})
        fork=self.store.fork(self.pid,self.bid,d['base_commit'],'另一支')
        with self.assertRaises(AppError):self.store.rewrite_proposal(self.pid,fork['branch_id'],p['id'])
        self.h.save()
        with self.assertRaises(AppError):self.resolve({'expected_head':self.h.snap()['branch']['head'],'source_version':d['version'],'proposal_version':p['version']})
        self.assertEqual(self.store.draft(self.pid,self.bid,self.d['id'])['text'],self.d['text'])

    def test_candidate_cannot_use_normal_edit_or_publication_endpoints(self):
        self.start();p=self.proposal()['proposal']
        with self.assertRaises(AppError):self.store.update_draft(self.pid,self.bid,p['id'],{'version':p['version'],'text':'绕过候选保护'})
        with self.assertRaises(AppError):self.store.accept_draft(self.pid,self.bid,p['id'],{'expected_head':p['base_commit'],'version':p['version']})
        self.assertEqual(self.h.snap()['counts']['chapters'],0)

    def test_saved_paid_rewrite_is_reused_and_candidate_not_duplicated(self):
        before=self.source_row()
        with patch.object(self.store,'save_generated_output',side_effect=AppError('TEST_STOP','模拟中断',409)):self.start()
        proposal_id=self.job()['payload']['proposal_id'];self.worker.control(self.pid,self.bid,self.rid,'resume');self.worker.tick()
        self.provider.rewrite.assert_called_once();self.provider.review.assert_called_once();self.assertEqual(self.job()['payload']['proposal_id'],proposal_id)
        self.assertEqual(self.source_row(),before);self.assertEqual(len(self.h.snap()['drafts'][0]['rewrite_proposals']),1)

    def test_rewrite_review_quote_retry_stays_inside_proposal(self):
        before=self.source_row();self.provider.review=self.h.provider.__class__.review.__get__(self.provider)
        self.h.invoke(lambda:self.start(),[fixture.BAD,fixture.GOOD])
        self.assertEqual(self.source_row(),before);self.assertTrue(self.proposal()['can_apply']);self.assertEqual(self.job()['payload']['review_retry']['count'],1)
        self.provider.rewrite.assert_called_once()

    def test_failed_candidate_review_never_changes_original(self):
        before=self.source_row();self.provider.review.return_value=(copy.deepcopy(BAD),USAGE);self.start()
        self.assertEqual(self.job()['error']['code'],'MODEL_REVIEW_FAILED');self.assertEqual(self.source_row(),before)
        self.assertFalse(self.proposal()['proposal']['review']['model_passed']);self.assertEqual(self.h.snap()['counts']['chapters'],0)

    def test_processing_candidate_cannot_be_adopted_or_discarded(self):
        before=self.source_row();self.start();self.worker.event(self.job()['id'],'reviewing','模拟尚未结束的审核。')
        self.assertFalse(self.proposal()['can_apply'])
        for apply in (False,True):
            with self.subTest(apply=apply),self.assertRaises(AppError) as error:self.resolve(apply=apply)
            self.assertEqual(error.exception.code,'DRAFT_BUSY')
        self.assertEqual(self.source_row(),before)

    def test_deleting_task_preserves_candidate_and_usage_without_resurrecting_task(self):
        self.start();usage=copy.deepcopy(self.job()['payload']['usage']);proposal_id=self.proposal()['proposal']['id']
        self.worker.delete_run(self.pid,self.bid,self.rid)
        view=self.store.rewrite_proposal(self.pid,self.bid,proposal_id);self.assertTrue(view['can_apply'])
        self.assertEqual(len(self.h.snap()['drafts'][0]['rewrite_proposals']),1)
        self.store.resolve_rewrite_proposal(self.pid,self.bid,proposal_id,{'expected_head':self.d['base_commit'],'source_version':view['source']['version'],'proposal_version':view['proposal']['version']},apply=True)
        with self.store.connect() as db:
            self.assertEqual(db.execute('SELECT status FROM runs WHERE id=?',(self.rid,)).fetchone()[0],'deleted')
            payload=json.loads(db.execute('SELECT payload FROM jobs WHERE run_id=?',(self.rid,)).fetchone()[0]);self.assertEqual(payload['usage'],usage)

