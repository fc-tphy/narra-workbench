"""Reducing expensive legacy jobs preserves paid work, canonical text and billing."""
import copy
import json
import unittest
from unittest.mock import Mock

import test_prose_policy as fixture
from story_scope_fixtures import legacy_job
from novel_app.logic import AppError, dump
from novel_app.story_scope import use_outline_scope
from novel_app.story_workspace import StoryWorkspaceService, scaffold
from novel_app.plan_completion import collect_targets


class StoryScopeTests(unittest.TestCase):
    def setUp(self):
        self.h = fixture.ProsePolicyTests(methodName='runTest'); self.h.setUp()
        self.store, self.provider, self.pid, self.bid = self.h.store, self.h.provider, self.h.pid, self.h.bid
        self.service = StoryWorkspaceService(self.store, self.provider)
        self.service.submit = Mock()
        self.provider.complete_planning = Mock(side_effect=AssertionError('No model call expected'))

    def tearDown(self): self.h.tearDown()
    def get(self, task_id): return self.service.get(self.pid, self.bid, task_id)

    def test_completed_outline_can_be_saved_without_more_calls_or_lost_receipts(self):
        task_id, before = legacy_job(self.store, self.pid, self.bid)
        original = self.h.snap()
        result = self.service.control(self.pid, self.bid, task_id, 'outline', {})
        after = self.get(task_id)
        self.assertEqual(result['status'], 'completed'); self.assertEqual(after['step'], 1)
        self.assertEqual(len(after['stages']), 1)
        self.assertEqual(after['working_state']['plans'], before['working_state']['plans'][:1])
        for key in ('budget', 'auto_apply', 'usage', 'attempts', 'base_head'):
            self.assertEqual(after[key], before[key])
        self.assertEqual(after['scope_history'][0]['stages'], before['stages'])
        self.assertEqual(after['scope_history'][0]['attempt_offset'], 2)
        self.assertEqual(after['scope_history'][0]['empty_placeholders'], before['working_state']['plans'][1:])
        self.assertEqual(after['scope_change']['skipped_pending_stages'], 1)
        self.assertEqual(self.h.snap()['branch']['head'], original['branch']['head'])
        self.assertEqual(self.h.snap()['state'], original['state']); self.assertNotIn('error', after)
        self.service.submit.assert_not_called(); self.provider.complete_planning.assert_not_called()
        self.service.apply(self.pid, self.bid, task_id, before['base_head'])
        self.assertEqual(self.h.snap()['state']['plans'], after['working_state']['plans'])
        self.assertEqual(self.h.snap()['state']['chapters'], original['state']['chapters'])

    def test_repeat_reduction_is_a_noop_and_public_data_omits_large_archive(self):
        task_id, _ = legacy_job(self.store, self.pid, self.bid)
        self.service.control(self.pid, self.bid, task_id, 'outline', {})
        before = self.get(task_id)
        self.service.control(self.pid, self.bid, task_id, 'outline', {})
        self.assertEqual(self.get(task_id), before)
        for compact in (True, False):
            public = self.service.public(before, compact)
            self.assertNotIn('scope_history', public); self.assertFalse(public['can_reduce_scope'])
            self.assertEqual(public['planning_depth'], 'outline')
            self.assertEqual(public['scope_change']['retained_chapter_plans'], 1)

    def test_resume_of_legacy_job_finishes_outline_without_scheduling_chapters(self):
        task_id, before = legacy_job(self.store, self.pid, self.bid)
        result = self.service.control(self.pid, self.bid, task_id, 'resume', {})
        self.assertEqual(result['status'], 'completed'); self.service.submit.assert_not_called()
        self.assertEqual(self.h.snap()['branch']['head'], before['base_head'])
        self.assertEqual(self.get(task_id)['attempts'], before['attempts'])

    def test_unfinished_outline_resumes_only_remaining_outline_stages(self):
        task_id, _ = legacy_job(self.store, self.pid, self.bid, step=0)
        self.service.control(self.pid, self.bid, task_id, 'outline', {})
        self.assertEqual(self.get(task_id)['status'], 'paused'); self.service.submit.assert_not_called()
        result = self.service.control(self.pid, self.bid, task_id, 'resume', {})
        self.assertEqual(result['status'], 'running'); self.service.submit.assert_called_once()
        self.assertEqual([t['kind'] for s in self.get(task_id)['stages'] for t in s['targets']], ['book'])

    def test_author_plans_linked_plans_and_extra_metadata_survive(self):
        _, payload = legacy_job(self.store, self.pid, self.bid)
        prototype = payload['working_state']['plans'][-1]
        records = [dict(prototype, id='author-empty'), dict(prototype, id='linked', chapter_id='saved-chapter'),
                   dict(prototype, id='metadata', notes='作者要求'), dict(prototype, id='context-plan')]
        payload['working_state']['plans'].extend(records)
        for row in records:
            payload['stages'].append({'label': '未写章节', 'targets': [{'kind': 'chapter', 'target_id': row['id']}]})
        payload['context'] = {'planning_catalog': {'plans': [records[-1]]}}
        use_outline_scope(payload, records[:1])
        self.assertTrue(all(r in payload['working_state']['plans'] for r in records))
        self.assertEqual(payload['scope_change']['removed_empty_placeholders'], 1)

    def test_saved_stage_output_is_reindexed_and_removed_stage_output_is_archived(self):
        _, payload = legacy_job(self.store, self.pid, self.bid)
        first = copy.deepcopy(payload)
        first.update(last_output={'summary': '付费章节结果'}, last_output_stage=2)
        use_outline_scope(first)
        self.assertNotIn('last_output', first)
        self.assertEqual(first['scope_history'][0]['last_output']['summary'], '付费章节结果')
        second = copy.deepcopy(payload)
        second['stages'] = [second['stages'][1], second['stages'][0], second['stages'][2]]
        second.update(step=1, last_output={'summary': '总纲结果'}, last_output_stage=1)
        use_outline_scope(second)
        self.assertEqual(second['step'], 0); self.assertEqual(second['last_output_stage'], 0)
        self.assertEqual(second['last_output']['summary'], '总纲结果')

    def test_running_and_inflight_jobs_cannot_be_reduced(self):
        task_id, payload = legacy_job(self.store, self.pid, self.bid, status='running')
        with self.assertRaises(AppError) as error: self.service.control(self.pid, self.bid, task_id, 'outline', {})
        self.assertEqual(error.exception.code, 'TASK_BUSY')
        payload['active_call'] = {'stage': 2}
        with self.store.transaction() as db:
            db.execute("UPDATE story_jobs SET status='paused',payload=? WHERE id=?", (dump(payload), task_id))
        with self.assertRaises(AppError): self.service.control(self.pid, self.bid, task_id, 'outline', {})
        self.assertEqual(self.get(task_id)['stages'], payload['stages'])

    def test_reduction_remains_scoped_and_does_not_bypass_stale_save_guard(self):
        task_id, payload = legacy_job(self.store, self.pid, self.bid)
        other = self.store.create_project({'title': '另一部作品'})
        with self.assertRaises(AppError) as error:
            self.service.control(other['project_id'], other['branch_id'], task_id, 'outline', {})
        self.assertEqual(error.exception.code, 'NOT_FOUND')
        self.store.mutate(self.pid, self.bid, payload['base_head'], 'book_plan', {'story_outline': '作者刚改的新主线'})
        changed = self.h.snap()['branch']['head']
        self.service.control(self.pid, self.bid, task_id, 'outline', {})
        with self.assertRaises(AppError): self.service.apply(self.pid, self.bid, task_id, changed)
        self.assertEqual(self.h.snap()['state']['contract']['story_outline'], '作者刚改的新主线')

    def test_book_length_and_legacy_switches_do_not_create_chapter_work(self):
        state = self.h.snap()['state']
        state['contract'].update(target_chars=3600000, chapter_target=3000)
        for v in state['volumes']: v['target_chars'] = 3600000
        working, stages = scaffold(state, {'location_count': 6, 'chapters_per_volume': 1200, 'all_chapters': True})
        self.assertEqual(working['plans'], state['plans'])
        self.assertLessEqual(len([s for s in stages if s.get('kind') != 'character_alignment']), 4)
        self.assertEqual(stages[-1].get('kind'), 'character_alignment')
        self.assertEqual(sum(s.get('kind') == 'chapter_segments' for s in stages), 1)
        self.assertNotIn('chapter', {t['kind'] for s in stages for t in s['targets']})

    def test_broad_fill_scopes_exclude_chapters_but_explicit_chapter_still_works(self):
        _, payload = legacy_job(self.store, self.pid, self.bid)
        state = payload['working_state']; volume = state['volumes'][0]['id']
        state['units'] = [{'id': 'unit', 'volume_id': volume, 'title': ''}]
        for scope, target in [('all', None), ('volume', volume), ('unit', 'unit')]:
            targets, _ = collect_targets(state, scope, target)
            self.assertTrue(targets); self.assertNotIn('chapter', {t['kind'] for t in targets})
        targets, _ = collect_targets(state, 'chapter', state['plans'][0]['id'])
        self.assertTrue(targets); self.assertEqual({t['kind'] for t in targets}, {'chapter'})


if __name__ == '__main__': unittest.main()
