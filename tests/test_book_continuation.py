"""A durable book task carries existing volume boundaries across one queue."""
import copy
import unittest

import test_continuation as fixture
from novel_app.jobs import Worker
from novel_app.logic import AppError


class BookContinuationTests(unittest.TestCase):
    def setUp(self):
        self.h = fixture.ContinuationTests(methodName='runTest')
        self.h.setUp()
        self.volumes = [v['id'] for v in self.h.snap()['state']['volumes']]
        for volume in self.h.snap()['state']['volumes']:
            self.mutate('volume', dict(volume, target_chars=100, chapter_count_estimate=2))
            self.mutate('unit', {'volume_id': volume['id'], 'title': '本卷故事', 'seq': 1,
                                'chapter_start': 1, 'chapter_end': 2, 'goal': '争取机会',
                                'turning_point': '改变办法', 'end_state': '取得结果', 'pacing': '起伏与兑现'})

    def tearDown(self):
        self.h.tearDown()

    def mutate(self, kind, data):
        return self.h.store.mutate(self.h.pid, self.h.bid, self.h.snap()['branch']['head'], kind, data)

    def start(self, **options):
        return self.h.create(writing_scope='book', **options)['run_id']

    def test_all_volumes_finish_in_order_with_global_sequence_and_each_ending(self):
        rid = self.start()
        self.h.drain()
        run = self.h.getrun(rid)
        self.assertEqual(run['status'], 'completed', run['jobs'])
        chapters = self.h.snap()['state']['chapters']
        self.assertEqual([c['seq'] for c in chapters], [1, 2, 3, 4])
        self.assertEqual([c['volume_id'] for c in chapters], [self.volumes[0]] * 2 + [self.volumes[1]] * 2)
        self.assertEqual([c.args[1]['volume_ending'] for c in self.h.provider.plan_next.call_args_list], [False, True, False, True])
        for mock in (self.h.provider.generate, self.h.provider.review):
            self.assertEqual([c.args[0]['plan']['volume_ending'] for c in mock.call_args_list], [False, True, False, True])
            self.assertEqual([c.args[0]['volume_progress']['book']['is_final_volume'] for c in mock.call_args_list], [False, False, True, True])
        context, instruction = self.h.provider.plan_next.call_args_list[2].args
        self.assertEqual(instruction['chapter_seq'], 3)
        self.assertEqual(instruction['start_day'], chapters[1]['world_end'])
        self.assertEqual(context['reader_history_not_character_knowledge'][-1]['text'], fixture.TEXT + '2')
        book = run['progress']['volume']['book']
        self.assertEqual((book['completed_volumes'], book['total_volumes'], book['chapters'], book['target_chapters']), (2, 2, 4, 4))
        self.assertTrue(book['complete'])
        self.assertEqual(self.h.worker.activity(self.h.pid, self.h.bid)['runs'][0]['progress']['volume']['book'], book)
        before = self.h.provider.generate.call_count
        self.assertEqual(self.h.create(writing_scope='book')['status'], 'completed')
        self.h.drain()
        self.assertEqual(self.h.provider.generate.call_count, before)

    def test_existing_manuscript_is_preserved_and_first_incomplete_volume_is_selected(self):
        self.h.create(max_chapters=2)
        self.h.drain()
        original = copy.deepcopy(self.h.snap()['state']['chapters'])
        rid = self.start(volume_id=self.volumes[0])
        self.assertEqual(self.h.getrun(rid)['payload']['volume_id'], self.volumes[1])
        self.h.drain()
        self.assertEqual(self.h.getrun(rid)['status'], 'completed')
        self.assertEqual(self.h.snap()['state']['chapters'][:2], original)
        self.assertEqual(len(self.h.getrun(rid)['jobs']), 2)

    def test_worker_recreation_at_volume_boundary_continues_same_task(self):
        rid = self.start()
        self.h.worker.tick()
        self.h.worker.tick()
        self.h.worker.control(self.h.pid, self.h.bid, rid, 'pause')
        self.h.worker = Worker(self.h.store, self.h.provider)
        self.h.worker.recover()
        self.h.drain()
        self.assertEqual(len(self.h.snap()['state']['chapters']), 2)
        self.h.worker.control(self.h.pid, self.h.bid, rid, 'resume')
        self.h.drain()
        self.assertEqual(self.h.getrun(rid)['status'], 'completed')
        self.assertEqual(self.h.provider.generate.call_count, 4)

    def test_review_failure_in_new_volume_reuses_its_draft_on_resume(self):
        def review(context, chapter, minimum, **kwargs):
            if chapter['seq'] == 3:
                raise AppError('TEST_REVIEW_STOP', '暂停本章审核', 409)
            return copy.deepcopy(fixture.REVIEW), copy.deepcopy(fixture.USAGE)
        self.h.provider.review.side_effect = review
        rid = self.start()
        self.h.drain()
        stopped = self.h.getrun(rid)
        self.assertEqual(stopped['status'], 'paused')
        self.assertEqual(stopped['payload']['volume_id'], self.volumes[1])
        self.assertEqual(self.h.provider.generate.call_count, 3)
        self.h.provider.review.side_effect = None
        self.h.worker.control(self.h.pid, self.h.bid, rid, 'resume')
        self.h.drain()
        self.assertEqual(self.h.getrun(rid)['status'], 'completed')
        self.assertEqual(self.h.provider.generate.call_count, 4)

    def test_manual_save_at_volume_end_keeps_remaining_book_paused(self):
        rid = self.start(mode='collaborative')
        for _ in range(2):
            self.h.worker.tick()
            job = self.h.getrun(rid)['jobs'][-1]
            draft = self.h.store.draft(self.h.pid, self.h.bid, job['payload']['draft_id'])
            self.h.store.save_manuscript(self.h.pid, self.h.bid, draft['id'],
                                        {'version': draft['version'], 'expected_head': self.h.snap()['branch']['head']})
            self.assertEqual(self.h.getrun(rid)['status'], 'paused')
            if len(self.h.snap()['state']['chapters']) == 1:
                self.h.worker.control(self.h.pid, self.h.bid, rid, 'resume')
        self.h.worker.control(self.h.pid, self.h.bid, rid, 'resume', options={'mode': 'automatic'})
        self.h.drain()
        self.assertEqual(self.h.getrun(rid)['status'], 'completed')
        self.assertEqual(len(self.h.snap()['state']['chapters']), 4)

    def test_missing_later_volume_pauses_before_any_calls_for_it(self):
        rid = self.start()
        self.h.worker.tick()
        self.h.worker.tick()
        with self.h.store.transaction() as db:
            branch, state = self.h.store.read_state(db, self.h.pid, self.h.bid)
            state['volumes'] = state['volumes'][:1]
            self.h.store._commit(db, self.h.pid, self.h.bid, state, '模拟分卷移除', branch['head'])
        self.h.drain()
        run = self.h.getrun(rid)
        self.assertEqual(run['status'], 'paused')
        self.assertEqual(run['jobs'][-1]['error']['code'], 'INVALID_VOLUME')
        self.assertEqual(self.h.provider.plan_next.call_count, 2)
        self.assertFalse(run['progress']['volume']['book']['complete'])

    def test_book_does_not_rewrite_existing_or_append_before_a_later_volume(self):
        with self.assertRaises(AppError) as raised:
            self.start(revise_existing=True, rewrite_note='改写旧章')
        self.assertEqual(raised.exception.code, 'INVALID_REVISION_SCOPE')
        self.h.create(volume_id=self.volumes[1])
        self.h.drain()
        with self.assertRaises(AppError) as raised:
            self.start()
        self.assertEqual(raised.exception.code, 'BOOK_ORDER_CONFLICT')
