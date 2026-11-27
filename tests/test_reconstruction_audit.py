"""Replanning existing chapters keeps the same scope across every App stage."""
import copy
import unittest
from unittest.mock import Mock

import test_volume_revision as fixture
from novel_app.logic import AppError
from novel_app.model_connections import workflow_tasks
from novel_app.prose import model_context
from novel_app.provider import Provider


class ReconstructionAuditTests(unittest.TestCase):
    def setUp(self):
        self.h = fixture.VolumeRevisionTests(methodName='runTest')
        self.h.setUp()
        self.base = self.h.h
        self.store, self.provider, self.worker = self.h.store, self.h.provider, self.h.worker

    def tearDown(self):
        self.h.tearDown()

    def test_replanned_chapter_stays_in_order_and_never_reads_later_plan_as_previous(self):
        original = copy.deepcopy(self.base.snap()['state']['plans'])
        run = self.h.start(revision_only=True)
        self.worker.tick()
        plans = self.base.snap()['state']['plans']
        self.assertEqual([p['id'] for p in plans], [p['id'] for p in original])
        first = model_context(self.provider.rewrite.call_args_list[0].args[0], 'rewriting')
        self.assertIsNone(first['story_planning']['previous_chapter_plan'])
        self.base.drain()
        result = self.base.getrun(run['run_id'])
        self.assertEqual(result['status'], 'completed', [(j['status'], j['error']) for j in result['jobs']])
        second = model_context(self.provider.plan_next.call_args_list[1].args[0], 'planning')
        self.assertEqual(second['story_planning']['previous_chapter_plan']['id'], original[0]['id'])
        self.assertEqual(second['story_memory']['recent_chapters'][0]['revision_id'],
                         self.base.snap()['state']['chapters'][0]['revision_id'])

    def test_replanned_chapter_is_visible_in_task_details(self):
        run = self.h.start(revision_only=True)
        self.worker.tick()
        job = self.base.getrun(run['run_id'])['jobs'][0]
        plan = next(p for p in self.base.snap()['state']['plans'] if p.get('chapter_id') == self.h.original[0]['id'])
        self.assertEqual(job['payload'].get('generated_plan'), plan)
        self.assertTrue(plan.get('preparation', {}).get('source_head'))
        self.assertEqual(plan['preparation']['operation'], 'restructure_existing_chapter')

    def test_old_plan_history_is_retained_locally_but_never_sent_as_current_plan(self):
        marker = '旧细纲的过期结果不能重新约束本章'
        with self.store.transaction() as db:
            branch, state = self.store.read_state(db, self.base.pid, self.base.bid)
            state['plans'][0]['result'] = marker
            self.store._commit(db, self.base.pid, self.base.bid, state, '设置旧细纲', branch['head'])
        self.h.start(revision_only=True)
        self.worker.tick()
        saved = self.base.snap()['state']['plans'][0]
        self.assertEqual(saved['preparation_history'][-1]['result'], marker)
        raw = self.provider.rewrite.call_args_list[0].args[0]
        projected = model_context(raw, 'rewriting')
        self.assertNotIn(marker, str(projected))
        for plan in (projected['plan'], projected['story_planning']['current_chapter_plan']):
            self.assertNotIn('preparation_history', plan)
            self.assertNotIn('preparation', plan)
            self.assertEqual(plan['goal'], saved['goal'])
            self.assertEqual(plan['scenes'], saved['scenes'])
        self.assertIn(marker, str(raw['plan']['preparation_history']))
        checkpoint = copy.deepcopy(projected)
        for plan in (checkpoint['plan'], checkpoint['story_planning']['current_chapter_plan']):
            plan['preparation_history'] = [{'goal': marker}]
        self.assertNotIn(marker, str(model_context(checkpoint, 'rewriting')))

    def test_run_word_target_reaches_plan_rewrite_review_and_saved_chapter(self):
        run = self.h.start(revision_only=True, plan_overrides={'target_chars': 120})
        self.base.drain()
        self.assertEqual(self.base.getrun(run['run_id'])['status'], 'completed')
        for call in self.provider.plan_next.call_args_list:
            self.assertEqual(call.args[1]['minimum_chars'], 120)
        for call in self.provider.rewrite.call_args_list:
            self.assertEqual(call.args[4], 120)
        for call in self.provider.review.call_args_list:
            self.assertEqual(call.args[2], 120)
        for chapter in self.base.snap()['state']['chapters']:
            saved = self.store.revision(self.base.pid, self.base.bid, chapter['revision_id'])
            self.assertEqual(saved['target_chars'], 120)

    def test_shorter_reconstructed_timeline_is_used_for_next_continuation(self):
        def shorter(context, instruction):
            output, usage = self.base.plan(context, instruction)
            output['world_end'] = instruction['start_day'] + .25
            return output, usage
        self.provider.plan_next.side_effect = shorter
        run = self.h.start(revision_only=True)
        self.base.drain()
        state = self.base.snap()['state']
        self.assertEqual(self.base.getrun(run['run_id'])['status'], 'completed')
        self.assertEqual(state['world_day'], .5)
        self.base.create()
        self.base.drain()
        self.assertEqual(self.provider.plan_next.call_args.args[1]['start_day'], .5)

    def test_reconstruction_keeps_explicit_author_clock_floor(self):
        with self.store.transaction() as db:
            branch, state = self.store.read_state(db, self.base.pid, self.base.bid)
            state['clock_floor'] = 10
            state['world_day'] = 10
            self.store._commit(db, self.base.pid, self.base.bid, state, '更新世界时间', branch['head'])
        self.h.start(revision_only=True)
        self.base.drain()
        self.assertEqual(self.base.snap()['state']['world_day'], 10)

    def test_pause_after_replan_reuses_paid_plan_and_preserves_old_manuscript(self):
        run = self.h.start(revision_only=True)
        def pause_once(context, instruction):
            if instruction['chapter_seq'] == 1:
                self.worker.control(self.base.pid, self.base.bid, run['run_id'], 'pause')
            return self.base.plan(context, instruction)
        self.provider.plan_next.side_effect = pause_once
        self.worker.tick()
        self.assertEqual(self.base.snap()['state']['chapters'], self.h.original)
        self.provider.rewrite.assert_not_called()
        self.provider.plan_next.side_effect = self.base.plan
        self.worker.control(self.base.pid, self.base.bid, run['run_id'], 'resume')
        self.base.drain()
        self.assertEqual(self.base.getrun(run['run_id'])['status'], 'completed')
        self.assertEqual(self.provider.plan_next.call_count, 2)
        self.assertEqual(self.provider.rewrite.call_count, 2)

    def test_reconstruction_always_checks_rewrite_route_and_does_not_require_unused_writer(self):
        config = {'operation': 'generate', 'revise_existing': True, 'revision_only': True,
                  'quality_limits': {'expansions': 0, 'repairs': 0}}
        state = {'contract': {'quality_policy': {'enforce_length': False, 'model_review': True}}}
        tasks = workflow_tasks(config, state)
        self.assertIn('planning', tasks)
        self.assertIn('rewriting', tasks)
        self.assertIn('model_review', tasks)
        self.assertNotIn('writing', tasks)

    def test_reconstruction_planning_prompt_has_explicit_operation(self):
        run = self.h.start(revision_only=True)
        self.worker.tick()
        context = self.provider.plan_next.call_args_list[0].args[0]
        prompt = self.provider.system_prompt(context, 'planning')
        self.assertTrue('重构章节规划' in prompt)
        self.assertNotIn('这是下一章，不重写或复述第一章', prompt)

    def test_explicit_end_bounds_only_those_existing_chapters(self):
        run = self.h.start(revision_only=True, revision_end_seq=1)
        self.base.drain()
        state = self.base.snap()['state']
        self.assertEqual(self.base.getrun(run['run_id'])['status'], 'completed')
        self.assertEqual(len(state['chapters']), 2)
        self.assertEqual(state['chapters'][1], self.h.original[1])
        self.assertEqual(self.provider.rewrite.call_count, 1)
        self.provider.generate.assert_not_called()

    def test_invalid_reconstruction_end_is_rejected_before_calls(self):
        for end in (0, True, '2', 1.5):
            with self.subTest(end=end), self.assertRaises(AppError):
                self.h.start(revision_only=True, revision_end_seq=end)
        with self.assertRaises(AppError):
            self.h.start(revision_only=True, revision_start_seq=2, revision_end_seq=1)
        self.provider.plan_next.assert_not_called()

    def test_actual_request_boundaries_use_current_prompts_plans_and_previous_new_memory(self):
        markers = {key: '当前作者要求-' + key for key in (
            'anti_ai_prompt', 'language_prompt', 'emotion_prompt', 'planning_prompt',
            'review_prompt', 'memory_prompt', 'revision_prompt')}
        with self.store.transaction() as db:
            branch, state = self.store.read_state(db, self.base.pid, self.base.bid)
            state['contract'].update(markers)
            self.store._commit(db, self.base.pid, self.base.bid, state, '测试最新作者要求', branch['head'])
        for name in ('plan_next', 'rewrite', 'review'):
            setattr(self.provider, name, getattr(Provider, name).__get__(self.provider))
        calls = []
        def request(system, data, task, validator, **kwargs):
            calls.append((task, copy.deepcopy(data)))
            allowed = {'anti_ai_prompt', 'language_prompt', 'emotion_prompt'}
            allowed |= {'planning_prompt'} if task == 'planning' else {'memory_prompt'}
            if task == 'model_review': allowed.add('review_prompt')
            if task == 'rewriting': allowed.add('revision_prompt')
            for key, marker in markers.items():
                self.assertEqual(system.count(marker), int(key in allowed), (task, key))
                self.assertNotIn(marker, str(data))
            context = data['context']
            self.assertEqual(context['memory_selection']['historical_manuscripts_sent'], 0)
            seq = context['plan']['seq']
            self.assertTrue(all(m['seq'] < seq for m in context['story_memory']['recent_chapters']))
            self.assertNotIn('later_chapter_memories', context)
            if task == 'planning':
                output, usage = self.base.plan(context, data['next_chapter'])
                output.update(title='重新规划第%s章' % seq, goal='新的本章目标%s' % seq)
            elif task == 'rewriting':
                self.assertEqual(data['source_chapter']['title'], context['plan']['title'])
                self.assertEqual(context['plan']['goal'], '新的本章目标%s' % seq)
                output, usage = self.h.rewrite(context, None, data['source_chapter'], {}, 100)
            else:
                output, usage = copy.deepcopy(fixture.fixture.REVIEW), copy.deepcopy(fixture.fixture.USAGE)
                output['layers'] = {key: {'passed': True, 'summary': '本层通过。'}
                                    for key in ('language', 'narrative', 'continuity')}
                output['story_summary'] = '本章重新建立居所并完成了约定。'
            validator(output)
            return output, usage
        self.provider._request = Mock(side_effect=request)
        run = self.h.start(revision_only=True)
        self.base.drain()
        self.assertEqual(self.base.getrun(run['run_id'])['status'], 'completed')
        self.assertEqual([task for task, _ in calls], ['planning', 'rewriting', 'model_review'] * 2)
        state = self.base.snap()['state']
        self.assertEqual(calls[3][1]['context']['story_memory']['recent_chapters'][0]['revision_id'],
                         state['chapters'][0]['revision_id'])
        self.assertEqual([state['contract'][k] for k in markers], list(markers.values()))
        self.provider.generate.assert_not_called()

    def test_request_requires_only_used_routes_for_revision_only(self):
        configured = copy.deepcopy(self.provider.config())
        for task in ('planning', 'rewriting', 'model_review'):
            self.provider.manage({'action': 'save_profile',
                                  'profile': {**configured, 'name': task, 'model': task}})
        registry = self.provider.registry()
        routes = {p['name']: p['id'] for p in registry['profiles'] if p['name'] in ('planning', 'rewriting', 'model_review')}
        self.provider.manage({'action': 'set_routes', 'routes': routes})
        self.provider.save({'clear_key': True})
        run = self.h.start(revision_only=True, quality_limits={'expansions': 0, 'repairs': 0})
        self.base.drain()
        result = self.base.getrun(run['run_id'])
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['payload']['provider_model'], 'rewriting')
        self.assertNotIn('writing', result['payload']['model_routes'])

