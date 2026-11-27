"""A saved, paid edit can be recovered without a second call or stale application."""
import copy
import json
import unittest
from unittest.mock import Mock

import test_issue_repairs as fixture
from novel_app.logic import AppError, dump
from novel_app.provider import Provider


class RepairRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.h = fixture.IssueRepairTests(methodName='runTest'); self.h.setUp()
        self.store, self.worker, self.provider = self.h.store, self.h.worker, self.h.provider
        self.pid, self.bid = self.h.pid, self.h.bid
        self.original_repair = self.provider.repair.side_effect
        self.provider.review = Mock(side_effect=AssertionError('No implicit review'))
        self.patch = {'edits': [{'issue_ids': self.h.ids, 'before': fixture.BEFORE,
                                'after': fixture.AFTER, 'explanation': '用动作表现情绪'}]}
        self.response = {'id': 'paid-edit-1', 'choices': [{'finish_reason': 'stop',
                         'message': {'content': dump(self.patch)}}]}
        self.usage = {**fixture.USAGE, 'provider_response_id': 'paid-edit-1'}

    def tearDown(self): self.h.tearDown()

    def failed(self, legacy=False):
        self.provider.repair.side_effect = AppError('INVALID_REPAIR_EDIT', '旧校验拒绝关联修改。', 502,
                details={'usage': self.usage, 'response': self.response})
        job = self.h.start(delivery='editor')
        self.assertEqual(job['status'], 'failed'); self.assertEqual(self.h.source()['text'], fixture.TEXT)
        self.assertIn('failed_repair', job['payload'])
        if legacy:
            self.worker.save_payload(job['id'], {'failed_repair': None})
        self.provider.repair.reset_mock()
        self.provider.repair.side_effect = AssertionError('Recovery must not call the provider')
        return job

    def resume(self, job):
        self.worker.control(self.pid, self.bid, job['run_id'], 'resume')
        self.worker.tick()
        return next(r for r in self.worker.list_runs(self.pid, self.bid) if r['id'] == job['run_id'])['jobs'][0]

    def test_new_checkpoint_reuses_response_without_counting_usage_twice(self):
        self.check_recovery(False)

    def test_legacy_failed_record_is_recovered_on_resume(self):
        self.check_recovery(True)

    def check_recovery(self, legacy):
        source = self.h.source(); job = self.failed(legacy)
        result = self.resume(job); after = self.h.source()
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(after['text'], fixture.TEXT.replace(fixture.BEFORE, fixture.AFTER))
        self.assertEqual(after['id'], source['id']); self.assertEqual(after['chapter_id'], source['chapter_id'])
        self.assertEqual(after['version'], source['version'] + 1)
        self.assertEqual(after['rewrite_history'][-1]['text'], source['text'])
        self.assertEqual(result['payload']['usage'], job['payload']['usage'])
        self.assertEqual(len(result['payload']['attempts']), 1)
        self.assertEqual(result['payload']['recovered_repair']['response_id'], self.response['id'])
        self.assertTrue(any('复用' in e['message'] for e in result['events']))
        self.provider.repair.assert_not_called(); self.provider.review.assert_not_called()
        self.assertEqual(self.h.h.snap()['counts']['chapters'], 0)
        self.worker.tick(); self.assertEqual(self.h.source()['version'], after['version'])

    def test_later_manual_edit_blocks_recovery_without_a_paid_call(self):
        job = self.failed(); d = self.h.source()
        self.store.update_draft(self.pid, self.bid, d['id'], {'version': d['version'], 'text': d['text'] + '作者的新句子。'})
        result = self.resume(job)
        self.assertEqual(result['error']['code'], 'STALE_DRAFT')
        self.assertTrue(self.h.source()['text'].endswith('作者的新句子。')); self.provider.repair.assert_not_called()

    def test_version_change_with_identical_text_blocks_recovery(self):
        job = self.failed()
        with self.store.transaction() as db:
            db.execute('UPDATE drafts SET version=version+1 WHERE id=?', (self.h.d['id'],))
        self.assertEqual(self.resume(job)['error']['code'], 'STALE_DRAFT'); self.provider.repair.assert_not_called()

    def test_new_formal_head_blocks_recovery(self):
        job = self.failed()
        with self.store.transaction() as db:
            branch, state = self.store.read_state(db, self.pid, self.bid)
            state['contract']['theme'] = '新主题'
            self.store._commit(db, self.pid, self.bid, state, 'fixture', branch['head'])
        self.assertEqual(self.resume(job)['error']['code'], 'STALE_HEAD'); self.provider.repair.assert_not_called()

    def test_cancelled_run_cannot_apply_cached_edit(self):
        job = self.failed(); self.worker.control(self.pid, self.bid, job['run_id'], 'cancel')
        with self.assertRaises(AppError): self.resume(job)
        self.assertEqual(self.h.source()['text'], fixture.TEXT); self.provider.repair.assert_not_called()

    def test_mismatched_response_or_scope_blocks_application(self):
        for field in ('response_hash', 'scope', 'targets_hash'):
            with self.subTest(field=field):
                job = self.failed(); checkpoint = copy.deepcopy(job['payload']['failed_repair'])
                checkpoint[field] = None
                self.worker.save_payload(job['id'], {'failed_repair': checkpoint})
                result = self.resume(job)
                self.assertIn(result['error']['code'], ('STALE_DRAFT', 'REPAIR_RESPONSE_MISMATCH'))
                self.assertEqual(self.h.source()['text'], fixture.TEXT); self.provider.repair.assert_not_called()

    def test_still_invalid_response_gets_one_new_attempt_on_explicit_resume(self):
        self.response['choices'][0]['message']['content'] = dump({'edits': []})
        job = self.failed(); self.provider.repair.side_effect = self.original_repair
        result = self.resume(job)
        self.assertEqual(result['status'], 'completed'); self.provider.repair.assert_called_once()
        self.assertEqual(len(result['payload']['attempts']), 2)

    def test_saved_response_parser_rejects_truncated_or_missing_content(self):
        for response in (None, {}, {'choices': [None]},
                         {'choices': [{'finish_reason': 'length', 'message': {'content': dump(self.patch)}}]},
                         {'choices': [{'finish_reason': 'stop', 'message': None}]},
                         {'choices': [{'finish_reason': 'stop', 'message': {'content': '[]'}}]}):
            with self.subTest(response=response), self.assertRaises(AppError):
                self.provider.saved_repair(response, self.h.source(), [])

    def test_saved_response_parser_accepts_json_fence(self):
        response = copy.deepcopy(self.response)
        response['choices'][0]['message']['content'] = '```json\n' + dump(self.patch) + '\n```'
        self.assertEqual(Provider.response_object(response), self.patch)
