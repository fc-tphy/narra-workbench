import unittest

import test_continuation as fixture


class VolumePlanGoalTests(unittest.TestCase):
    def setUp(self):
        self.h = fixture.ContinuationTests(methodName='runTest')
        self.h.setUp()
        self.plan_volume(self.h.volume)

    def tearDown(self):
        self.h.tearDown()

    def mutate(self, kind, data):
        return self.h.store.mutate(self.h.pid, self.h.bid, self.h.snap()['branch']['head'], kind, data)

    def plan_volume(self, volume_id):
        volume = next(v for v in self.h.snap()['state']['volumes'] if v['id'] == volume_id)
        self.mutate('volume', dict(volume, target_chars=100, chapter_count_estimate=3))
        for i, (start, end) in enumerate(((1, 2), (3, 3)), 1):
            self.mutate('unit', {'volume_id': volume_id, 'title': '剧情段%s' % i, 'seq': i,
                                'chapter_start': start, 'chapter_end': end, 'goal': '争取新的机会',
                                'turning_point': '对手改变做法', 'end_state': '取得阶段结果', 'pacing': '推进与余波'})

    def test_word_count_cannot_skip_planned_ending(self):
        rid = self.h.create(writing_scope='volume')['run_id']
        self.h.drain()
        run = self.h.getrun(rid)
        self.assertEqual(run['status'], 'completed')
        self.assertEqual(len(run['jobs']), 3)
        self.assertEqual(run['progress']['volume']['target_chapters'], 3)
        self.assertEqual(run['progress']['volume']['remaining_chapters'], 0)
        self.assertGreater(run['progress']['volume']['chars'], 100)
        self.assertEqual([c.args[1]['volume_ending'] for c in self.h.provider.plan_next.call_args_list], [False, False, True])
        for mock in (self.h.provider.generate, self.h.provider.review):
            self.assertEqual([c.args[0]['plan']['volume_ending'] for c in mock.call_args_list], [False, False, True])
        before = self.h.provider.generate.call_count
        again = self.h.create(writing_scope='volume')
        self.assertEqual(again['status'], 'completed')
        self.h.drain()
        self.assertEqual(self.h.provider.generate.call_count, before)

    def test_existing_words_do_not_prevent_continuation_and_saved_text_is_untouched(self):
        self.h.create(); self.h.drain()
        first = self.h.snap()['state']['chapters'][0].copy()
        rid = self.h.create(writing_scope='volume')['run_id']
        self.h.drain()
        self.assertEqual(len(self.h.getrun(rid)['jobs']), 2)
        self.assertEqual(self.h.snap()['state']['chapters'][0], first)
        self.assertEqual(len(self.h.snap()['state']['chapters']), 3)

    def test_custom_word_target_preserves_explicit_author_scope(self):
        rid = self.h.create(writing_scope='volume', volume_target_chars=50)['run_id']
        self.h.drain()
        run = self.h.getrun(rid)
        self.assertEqual(run['payload']['volume_goal_mode'], 'word_count')
        self.assertEqual(len(run['jobs']), 1)

    def test_manual_save_uses_same_stop_condition(self):
        rid = self.h.create(writing_scope='volume', mode='collaborative')['run_id']
        self.h.worker.tick()
        job = self.h.getrun(rid)['jobs'][0]
        draft = self.h.store.draft(self.h.pid, self.h.bid, job['payload']['draft_id'])
        self.h.store.save_manuscript(self.h.pid, self.h.bid, draft['id'],
                                    {'version': draft['version'], 'expected_head': self.h.snap()['branch']['head']})
        self.assertEqual(self.h.getrun(rid)['status'], 'paused')
        self.h.worker.control(self.h.pid, self.h.bid, rid, 'resume', options={'mode': 'automatic'})
        self.h.drain()
        self.assertEqual(self.h.getrun(rid)['status'], 'completed')
        self.assertEqual(len(self.h.snap()['state']['chapters']), 3)

    def test_volume_local_count_does_not_use_global_chapter_number(self):
        self.h.create(); self.h.drain()
        second = self.h.snap()['state']['volumes'][1]['id']
        self.plan_volume(second)
        rid = self.h.create(writing_scope='volume', volume_id=second)['run_id']
        self.h.drain()
        self.assertEqual(self.h.getrun(rid)['status'], 'completed')
        rows = [c for c in self.h.snap()['state']['chapters'] if c['volume_id'] == second]
        self.assertEqual([c['seq'] for c in rows], [2, 3, 4])

