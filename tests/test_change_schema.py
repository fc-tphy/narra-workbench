"""Entity labels must not cause paid review loops or hide manuscript issues."""
import copy
import unittest
from unittest.mock import patch
import test_review_retry as fixture
from novel_app.change_schema import validate_changes
from novel_app.logic import AppError, dump
from novel_app.review_recovery import recover_saved_review


def candidate(**overrides):
    return {'kind':'character', 'entity_id':'', 'property':'location', 'value':'门旁',
            'text':'她停在门旁等候。', 'known_by':[], 'quote':'她扶稳药篓，停在门旁等着。', **overrides}


class ChangeSchemaTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.ReviewRetryTests(methodName='runTest'); self.h.setUp()
        self.store,self.provider,self.worker=self.h.store,self.h.provider,self.h.worker
        self.pid,self.bid=self.h.pid,self.h.bid
    def tearDown(self): self.h.tearDown()
    def report(self, must_fix=False):
        report=copy.deepcopy(fixture.GOOD); report['changes']=[candidate()]
        if must_fix:
            report['passed']=False; report['layers']['language']['passed']=False
            report['issues']=[{'category':'language','severity':'must_fix','quote':fixture.TEXT,'explanation':'处理这处语言问题。'}]
        return report
    def stopped(self, report=None):
        self.provider.save({'review_retry_limit':0}); self.h.create()
        with patch.object(self.provider,'_validate_changes',side_effect=AppError('INVALID_MODEL_OUTPUT','候选变化格式有误，请重新生成。',502)):
            with self.h.responses([report or self.report()]): self.worker.tick()
        job=self.h.job(); self.assertEqual(job['error']['code'],'REVIEW_RETRY_EXHAUSTED')
        return job

    def test_state_entity_label_is_normalized_without_changing_evidence(self):
        changes=[candidate()]; before=copy.deepcopy(changes)
        audit=validate_changes(changes)
        self.assertEqual(changes,[{**before[0],'kind':'world','entity_type':'character'}])
        self.assertEqual(audit,[{'path':'changes[0].kind','from':'character','to':'world','entity_type':'character'}])
        self.assertEqual(validate_changes(changes),[])

    def test_belief_reader_and_canonical_world_keep_their_meaning(self):
        changes=[candidate(kind=k) for k in ('world','belief','reader')]; before=copy.deepcopy(changes)
        self.assertEqual(validate_changes(changes),[]); self.assertEqual(changes,before)

    def test_unknown_subjective_or_conflicting_types_are_not_guessed(self):
        for change in (candidate(kind='unknown'),candidate(property='belief'),candidate(entity_type='place')):
            changes=[change]; before=copy.deepcopy(changes)
            with self.subTest(change=change),self.assertRaises(AppError) as caught:validate_changes(changes)
            self.assertEqual(caught.exception.details['review_validation']['path'],'changes[0].kind')
            self.assertEqual(caught.exception.details['review_validation']['allowed'],['world','belief','reader'])
            self.assertEqual(changes,before)

    def test_schema_errors_identify_the_actual_path_without_partial_mutation(self):
        for bad,path in (({'kind':'world','text':'缺少原句'},'quote'),(candidate(known_by='主角'),'known_by'),(candidate(property=[]),'property')):
            changes=[candidate(),bad]; before=copy.deepcopy(changes)
            with self.subTest(path=path),self.assertRaises(AppError) as caught:validate_changes(changes)
            self.assertEqual(caught.exception.details['review_validation']['path'],'changes[1].'+path)
            self.assertEqual(changes,before)

    def test_wrong_quote_still_retries_and_keeps_prose(self):
        report=self.report(); report['changes'][0]['quote']='不存在的原句'
        self.h.create()
        with self.h.responses([report,fixture.GOOD]):self.h.drain()
        self.assertEqual(self.h.sent_data(1)['review_retry_feedback']['previous_error']['kind'],'change_quote')
        self.assertEqual(self.h.sent_data(0)['chapter']['text'],self.h.sent_data(1)['chapter']['text'])
        self.provider.repair.assert_not_called()

    def test_compatible_report_needs_no_extra_review_or_rewrite(self):
        self.h.create()
        with self.h.responses([self.report()]):self.h.drain()
        self.assertEqual(self.h.run_data()['status'],'completed');self.assertEqual(len(self.h.requests),1)
        self.provider.repair.assert_not_called();self.provider.rewrite.assert_not_called()
        job=self.h.job();self.assertFalse(job['payload'].get('review_failures'))
        self.assertEqual(job['payload']['attempts'][-1]['usage']['change_kind_adjustments'][0]['from'],'character')

    def test_real_must_fix_enters_modification_before_the_next_review(self):
        self.h.create()
        with self.h.responses([self.report(must_fix=True),fixture.GOOD]):self.h.drain()
        self.assertEqual(self.h.run_data()['status'],'completed')
        self.provider.repair.assert_called_once();self.assertEqual(len(self.h.requests),2)
        self.assertNotEqual(self.h.sent_data(0)['chapter']['text'],self.h.sent_data(1)['chapter']['text'])
        self.assertFalse(self.h.job()['payload'].get('review_failures'))

    def test_retry_feedback_explains_bad_kind_with_allowed_values(self):
        report=self.report();report['changes'][0]['kind']='unrecognized'
        self.h.create()
        with self.h.responses([report,fixture.GOOD]):self.h.drain()
        feedback=self.h.sent_data(1)['review_retry_feedback']
        self.assertEqual(feedback['previous_error']['path'],'changes[0].kind')
        self.assertEqual(feedback['previous_error']['received'],'unrecognized')
        self.assertIn('entity_type',feedback['instruction'])

    def test_paid_exhausted_review_restores_findings_without_new_calls(self):
        job=self.stopped(self.report(must_fix=True));before=self.store.draft(self.pid,self.bid,job['payload']['draft_id'])
        requests=len(self.h.requests);head=self.h.snap()['branch']['head']
        restored=recover_saved_review(self.worker,self.pid,self.bid,job['id'])
        self.assertEqual(restored['text'],before['text']);self.assertEqual(self.h.snap()['branch']['head'],head)
        self.assertFalse(restored['model_review']['passed']);self.assertEqual(len(restored['model_review']['issues']),1)
        self.assertEqual(restored['changes'][0]['kind'],'world')
        self.assertEqual(restored['model_review']['change_adjustments'][0]['from'],'character')
        self.assertEqual(len(self.h.requests),requests)
        current=self.h.job();self.assertEqual(current['payload']['attempts'],job['payload']['attempts'])
        self.assertEqual(current['payload']['usage'],job['payload']['usage'])
        self.provider.generate.assert_called_once();self.provider.repair.assert_not_called()
        self.worker.control(self.pid,self.bid,self.h.rid,'resume')
        with self.h.responses([fixture.GOOD]):self.h.drain()
        self.assertEqual(self.h.run_data()['status'],'completed');self.provider.repair.assert_called_once()
        self.assertEqual(len(self.h.requests),requests+1)

    def test_recovery_rejects_a_changed_manuscript(self):
        job=self.stopped();draft=self.store.draft(self.pid,self.bid,job['payload']['draft_id'])
        self.store.update_draft(self.pid,self.bid,draft['id'],{'version':draft['version'],'text':draft['text']+'作者另加一句。'})
        with self.assertRaises(AppError) as caught:recover_saved_review(self.worker,self.pid,self.bid,job['id'])
        self.assertEqual(caught.exception.code,'STALE_DRAFT')

    def test_recovery_rejects_unmatched_receipt_and_inflight_call(self):
        job=self.stopped();original=copy.deepcopy(job['payload'])
        for key in ('receipt','active_call'):
            payload=copy.deepcopy(original)
            if key=='receipt':payload['review_failures'][-1]['usage']['provider_response_id']='another-response'
            else:payload['active_call']={'stage':'reviewing'}
            with self.store.transaction() as db:db.execute('UPDATE jobs SET payload=? WHERE id=?',(dump(payload),job['id']))
            with self.subTest(key=key),self.assertRaises(AppError):recover_saved_review(self.worker,self.pid,self.bid,job['id'])


if __name__=='__main__':unittest.main()
