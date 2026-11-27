"""Multi-API routing, immutable task choices and per-attempt cost ownership."""
import copy
import json
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock, patch

import test_token_settings as fixture
import test_features as features
from planning_fixtures import fake_plan
from novel_app.ideas import IdeaService
from novel_app.jobs import Worker
from novel_app.logic import AppError, digest, dump, uid
from novel_app.model_connections import OUTPUT_SETTINGS, assert_connection_idle
from novel_app.plan_completion import PlanningService
from novel_app.samples import SampleService


class ModelRoutingTests(unittest.TestCase):
    def setUp(self):
        self.h = fixture.TokenSettingsTests(methodName='runTest'); self.h.setUp()
        self.provider, self.store = self.h.provider, self.h.store
        project = self.store.create_project({'title': '分工', 'volume_count': 1, 'chapter_target': 100, 'target_chars': 1000})
        self.pid, self.bid = project['project_id'], project['branch_id']
        self.worker = Worker(self.store, self.provider)
        self.requests = []

    def tearDown(self): self.h.tearDown()
    def snap(self): return self.store.snapshot(self.pid, self.bid)

    def add(self, name, **fields):
        result = self.provider.manage({'action': 'save_profile', 'profile': {
            'name': name, 'model': name, 'base_url': 'https://' + name + '.example.invalid/v1',
            'api_key': 'secret-' + name, 'input_price': 2, 'output_price': 3, 'max_output_tokens': 2000, **fields}})
        return result['saved_profile_id']

    def assign(self, routes, default='default'):
        return self.provider.manage({'action': 'set_routes', 'default_profile_id': default, 'routes': routes})

    def invoke(self, call, output):
        def opened(request, **kwargs):
            body = json.loads(request.data); data = json.loads(body['messages'][1]['content'])
            self.requests.append({'body': body, 'url': request.full_url, 'authorization': request.get_header('Authorization')})
            value = output(body, data) if callable(output) else output
            response = {'id': uid('response'), 'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(value, ensure_ascii=False)}}],
                        'usage': {'prompt_tokens': 12, 'completion_tokens': 25}}
            class Response:
                def __enter__(self): return self
                def __exit__(self, *args): pass
                def read(self, _): return json.dumps(response, ensure_ascii=False).encode()
            return Response()
        with patch('urllib.request.build_opener') as opener:
            opener.return_value.open.side_effect = opened
            return call()

    def start_run(self, **fields):
        return self.worker.create_run(self.pid, self.bid, {'idempotency_key': uid('request'),
            'expected_head': self.snap()['branch']['head'], 'engine': 'api', 'budget': 10,
            'mode': 'automatic', 'max_chapters': 1, 'use_dice': False, **fields})

    def drain(self):
        for _ in range(8):
            if not self.worker.tick(): break

    def test_legacy_config_is_read_without_writing_and_keys_are_private(self):
        original = {'base_url': 'https://legacy.example/v1', 'model': 'legacy', 'api_key': 'legacy-secret',
                    'input_price': 1, 'output_price': 2, 'max_output_tokens': 90000, 'review_max_output_tokens': 120000}
        self.provider.path.write_text(json.dumps(original))
        before = self.provider.path.read_bytes(); public = self.provider.public()
        self.assertEqual(public['profiles'][0]['id'], 'default')
        self.assertEqual(self.provider.output_limit('model_review'), 120000)
        self.assertEqual(before, self.provider.path.read_bytes())
        self.assertNotIn('legacy-secret', json.dumps(public)); self.assertNotIn('api_key', json.dumps(public))
        self.provider.manage({'action': 'save_profile', 'id': 'default', 'profile': {'name': '保留原配置'}})
        self.assertEqual(self.provider.config()['api_key'], original['api_key'])
        self.assertEqual(self.provider.registry()['schema_version'], 2)

    def test_many_profiles_can_be_saved_and_one_key_edit_does_not_touch_another(self):
        ids = [self.add('api' + str(i)) for i in range(25)]
        self.assertEqual(len(self.provider.public()['profiles']), 26)
        self.provider.manage({'action': 'save_profile', 'id': ids[0], 'profile': {'api_key': '', 'name': '改名'}})
        before = self.provider.registry()['profiles'][2]
        self.provider.manage({'action': 'save_profile', 'id': ids[0], 'profile': {'clear_key': True}})
        self.assertEqual(before, self.provider.registry()['profiles'][2])
        self.assertFalse(next(p for p in self.provider.public()['profiles'] if p['id'] == ids[0])['has_key'])

    def test_stale_profile_form_cannot_overwrite_new_settings(self):
        revision = self.provider.public()['revision']; self.add('new')
        before = self.provider.path.read_bytes()
        with self.assertRaises(AppError) as caught:
            self.provider.manage({'action': 'set_routes', 'expected_revision': revision, 'routes': {}})
        self.assertEqual(caught.exception.code, 'STALE_MODEL_CONFIG'); self.assertEqual(before, self.provider.path.read_bytes())

    def test_switch_default_keeps_explicit_roles_and_clearing_a_role_inherits_default(self):
        writer, reviewer = self.add('writer'), self.add('reviewer')
        self.assign({'model_review': reviewer}, writer)
        self.assertEqual(self.provider.config('model_review')['model'], 'reviewer')
        self.assertEqual(self.provider.config('planning')['model'], 'writer')
        self.assign({'model_review': None}, writer)
        self.assertEqual(self.provider.config('model_review')['model'], 'writer')

    def test_all_seven_tasks_send_their_own_url_key_model_and_token_limit(self):
        routes = {task: self.add(task, max_output_tokens=70000 + i, input_price=i + 1, output_price=i + 2) for i, task in enumerate(OUTPUT_SETTINGS)}
        self.assign(routes)
        for task, call, output in self.h.calls():
            with self.subTest(task=task):
                _, usage = self.invoke(call, output); sent = self.requests[-1]
                self.assertEqual(sent['body']['model'], task)
                self.assertEqual(sent['url'], 'https://' + task + '.example.invalid/v1/chat/completions')
                self.assertEqual(sent['authorization'], 'Bearer secret-' + task)
                cfg = self.provider.config(task)
                self.assertEqual(sent['body']['max_tokens'], cfg['max_output_tokens'])
                self.assertEqual(usage['profile_id'], routes[task]); self.assertEqual(usage['model'], task)
                self.assertAlmostEqual(usage['cost'], (12 * cfg['input_price'] + 25 * cfg['output_price']) / 1000000)

    def test_task_reservation_uses_the_same_connection_as_the_request(self):
        high = self.add('expensive', input_price=900, output_price=800, max_output_tokens=100000)
        self.assign({'model_review': high})
        self.assertGreater(self.provider.estimate({}, task='model_review'), self.provider.estimate({}, task='writing') * 100)

    def test_new_request_can_use_a_task_api_without_a_configured_default(self):
        reviewer = self.add('reviewer'); self.assign({'model_review': reviewer}); self.provider.save({'clear_key': True})
        d = self.store.create_draft(self.pid, self.bid, {'text': features.LONG})
        task = self.start_run(operation='review', draft_id=d['id'], draft_version=d['version'])
        self.invoke(self.drain, fixture.REVIEW)
        run = next(r for r in self.worker.list_runs(self.pid, self.bid) if r['id'] == task['run_id'])
        self.assertEqual(run['status'], 'completed'); self.assertEqual(self.requests[0]['body']['model'], 'reviewer')

    def test_batch_uses_planner_writer_and_reviewer_and_preserves_pinned_routes(self):
        routes = {task: self.add(model) for task, model in [('planning', 'planner'), ('writing', 'writer'), ('model_review', 'reviewer')]}
        self.assign(routes); task = self.start_run()
        self.assign({}, self.add('new-default'))
        def output(body, data):
            if body['model'] == 'planner': return fake_plan(data['context'], data['next_chapter'])[0]
            if body['model'] == 'writer': return {'title': '出发', 'text': features.LONG, 'changes': []}
            self.assertEqual(body['model'], 'reviewer'); return copy.deepcopy(fixture.REVIEW)
        self.invoke(self.drain, output)
        run = next(r for r in self.worker.list_runs(self.pid, self.bid) if r['id'] == task['run_id'])
        self.assertEqual(run['status'], 'completed', run['jobs'][0]['error'])
        self.assertEqual([r['body']['model'] for r in self.requests], ['planner', 'writer', 'reviewer'])
        attempts = run['jobs'][0]['payload']['attempts']
        self.assertEqual([a['usage']['profile_name'] for a in attempts], ['planner', 'writer', 'reviewer'])
        self.assertAlmostEqual(run['jobs'][0]['payload']['usage']['cost'], sum(a['usage']['cost'] for a in attempts))
        self.assertEqual(len(self.snap()['state']['chapters']), 1)

    def test_profile_identity_edit_pauses_before_call_and_explicit_resume_switches(self):
        writer = self.add('writer'); self.assign({'writing': writer})
        task = self.start_run()
        self.provider.manage({'action': 'save_profile', 'id': writer, 'profile': {'model': 'writer-v2'}})
        self.provider.generate = Mock(side_effect=AssertionError('Must stop before changed model'))
        self.provider.plan_next = Mock(side_effect=fake_plan)
        self.worker.tick()
        run = next(r for r in self.worker.list_runs(self.pid, self.bid) if r['id'] == task['run_id'])
        self.assertEqual(run['status'], 'paused'); self.assertEqual(run['jobs'][0]['error']['code'], 'MODEL_CHANGED')
        self.provider.generate = Mock(return_value=({'title': '出发', 'text': features.LONG, 'changes': []}, features.USAGE))
        self.provider.review = Mock(return_value=(copy.deepcopy(fixture.REVIEW), features.USAGE))
        self.worker.control(self.pid, self.bid, task['run_id'], 'resume', options={'use_current_models': True})
        self.drain()
        run = next(r for r in self.worker.list_runs(self.pid, self.bid) if r['id'] == task['run_id'])
        self.assertEqual(run['status'], 'completed', run['jobs'][0]['error'])
        self.assertEqual(run['payload']['model_routes']['writing']['model'], 'writer-v2')

    def test_deleting_connection_used_by_pending_task_is_rejected(self):
        task = self.start_run(); replacement = self.add('spare')
        before = self.provider.path.read_bytes()
        with self.assertRaises(AppError) as caught:
            self.provider.manage({'action': 'delete_profile', 'id': 'default', 'replacement_id': replacement}, lambda pid: assert_connection_idle(self.store, self.provider, pid))
        self.assertEqual(caught.exception.code, 'MODEL_CONNECTION_BUSY'); self.assertEqual(self.provider.path.read_bytes(), before)
        self.worker.control(self.pid, self.bid, task['run_id'], 'cancel')
        self.provider.manage({'action': 'delete_profile', 'id': 'default', 'replacement_id': replacement}, lambda pid: assert_connection_idle(self.store, self.provider, pid))
        self.assertEqual(self.provider.config()['model'], 'spare')

    def test_enabling_repairs_on_resume_preserves_initial_rewriter_assignment(self):
        editor = self.add('editor'); self.assign({'rewriting': editor})
        task = self.start_run(quality_limits={'expansions': 0, 'repairs': 0})
        self.worker.control(self.pid, self.bid, task['run_id'], 'pause')
        self.assign({'rewriting': self.add('different-editor')})
        self.worker.control(self.pid, self.bid, task['run_id'], 'resume', options={'quality_limits': {'expansions': 2, 'repairs': 2}})
        run = next(r for r in self.worker.list_runs(self.pid, self.bid) if r['id'] == task['run_id'])
        self.assertEqual(run['payload']['model_routes']['rewriting']['profile_id'], editor)

    def test_historical_usage_is_not_repriced_with_a_new_default(self):
        a = self.add('old', input_price=3, output_price=4); self.assign({}, a)
        _, usage = self.invoke(lambda: self.provider.generate({}, None), fixture.CHAPTER)
        usage['cost'] = None
        self.assign({}, self.add('new', input_price=500, output_price=600))
        self.assertAlmostEqual(self.provider.price_usage(usage)['cost'], (12 * 3 + 25 * 4) / 1000000)
        self.provider.manage({'action': 'save_profile', 'id': a, 'profile': {'input_price': 900, 'output_price': 1000}})
        self.assertAlmostEqual(self.provider.price_usage(usage)['cost'], (12 * 3 + 25 * 4) / 1000000)
        self.provider.manage({'action': 'delete_profile', 'id': a})
        self.assertAlmostEqual(self.provider.price_usage(usage)['cost'], (12 * 3 + 25 * 4) / 1000000)

    def test_invalid_routes_and_types_never_change_saved_configuration(self):
        self.add('existing'); before = self.provider.path.read_bytes()
        invalid = [
            {'action': 'set_routes', 'routes': {'writing': []}},
            {'action': 'set_routes', 'routes': {'writing': False}},
            {'action': 'set_routes', 'default_profile_id': {}},
            {'action': 'delete_profile', 'id': []},
            {'action': 'delete_profile', 'id': 'default', 'replacement_id': {}},
            {'action': 'save_profile', 'id': [], 'profile': {'name': 'bad'}},
            {'action': 'set_routes', 'expected_revision': True},
        ]
        for body in invalid:
            with self.subTest(body=body), self.assertRaises(AppError): self.provider.manage(body)
            self.assertEqual(self.provider.path.read_bytes(), before)

    def test_network_retry_rechecks_connection_and_preserves_paid_attempt(self):
        reviewer = self.add('reviewer', network_retry_delay=0)
        self.assign({'model_review': reviewer})
        d = self.store.create_draft(self.pid, self.bid, {'text': features.LONG})
        task = self.start_run(operation='review', draft_id=d['id'], draft_version=d['version'])
        def interrupted():
            self.provider.manage({'action': 'save_profile', 'id': reviewer, 'profile': {'model': 'changed'}})
            raise AppError('UPSTREAM_RESULT_UNKNOWN', '网络中断', 502, details={'transport': {'kind': 'connection_interrupted'}})
        self.provider.review = Mock(side_effect=lambda *args: interrupted())
        self.drain()
        run = next(r for r in self.worker.list_runs(self.pid, self.bid) if r['id'] == task['run_id'])
        self.assertEqual(run['status'], 'paused'); self.assertEqual(run['jobs'][0]['error']['code'], 'MODEL_CHANGED')
        self.provider.review.assert_called_once()
        attempts = run['jobs'][0]['payload']['attempts']
        self.assertEqual(len(attempts), 1); self.assertEqual(attempts[0]['usage']['profile_id'], reviewer)
        self.assertEqual(attempts[0]['usage']['model'], 'reviewer')
        self.assertEqual(self.store.draft(self.pid, self.bid, d['id'])['text'], d['text'])

    def test_automatic_fix_uses_rewriter_and_then_returns_to_reviewer(self):
        from quality_fixtures import patch_response, checked_report
        routes = {task: self.add(task) for task in ('planning', 'writing', 'rewriting', 'model_review')}
        self.assign(routes); task = self.start_run(); reviews = []
        def output(body, data):
            task = body['model']
            if task == 'planning': return fake_plan(data['context'], data['next_chapter'])[0]
            if task == 'writing': return {'title': '出发', 'text': features.LONG, 'changes': []}
            if task == 'rewriting': return patch_response(data, features.LONG + '她放下信封，推开门。')
            reviews.append(1); result = copy.deepcopy(fixture.REVIEW)
            if len(reviews) == 1:
                result['passed'] = result['layers']['language']['passed'] = False
                result['issues'] = [{'category': 'language', 'severity': 'must_fix', 'quote': features.LONG[:12], 'explanation': '补清收信后的具体动作。'}]
            return checked_report(data, result)
        self.invoke(self.drain, output)
        run = next(r for r in self.worker.list_runs(self.pid, self.bid) if r['id'] == task['run_id'])
        self.assertEqual(run['status'], 'completed', run['jobs'][0]['error'])
        self.assertIn('rewriting', [r['body']['model'] for r in self.requests])
        self.assertEqual(self.requests[-1]['body']['model'], 'model_review')

    def test_mixed_model_costs_share_original_batch_budget(self):
        routes = {task: self.add(task, max_output_tokens=100, input_price=0, output_price=100) for task in ('planning', 'writing', 'model_review')}
        self.assign(routes); task = self.start_run(budget=.014)
        def output(body, data):
            if body['model'] == 'planning': return fake_plan(data['context'], data['next_chapter'])[0]
            if body['model'] == 'writing': return {'title': '出发', 'text': features.LONG, 'changes': []}
            raise AssertionError('Review must stop before it exceeds the shared budget')
        self.invoke(self.drain, output)
        run = next(r for r in self.worker.list_runs(self.pid, self.bid) if r['id'] == task['run_id'])
        self.assertEqual([r['body']['model'] for r in self.requests], ['planning', 'writing'])
        self.assertEqual(run['jobs'][0]['error']['code'], 'BUDGET_LIMIT_REACHED')
        self.assertAlmostEqual(run['jobs'][0]['payload']['usage']['cost'], .005)
        self.assertTrue(run['jobs'][0]['payload']['draft_id'])

    def test_connection_context_is_thread_local_and_resets_after_exception(self):
        a, b = self.add('thread-a'), self.add('thread-b'); self.assign({'writing': a, 'model_review': b})
        routes = self.provider.route_snapshot(); barrier = threading.Barrier(2)
        def selected(task):
            with self.provider.using_routes({task: routes[task]}):
                barrier.wait(); return self.provider.config(task)['model']
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(selected, 'writing'); second = pool.submit(selected, 'model_review')
            self.assertEqual(first.result(), 'thread-a'); self.assertEqual(second.result(), 'thread-b')
        with self.assertRaises(ValueError), self.provider.using_routes({'writing': routes['model_review']}): raise ValueError()
        self.assertEqual(self.provider.config('writing')['model'], 'thread-a')

    def test_estimate_and_transport_keep_one_config_when_settings_change_mid_attempt(self):
        a = self.add('snapshot'); self.assign({'writing': a}); cfg = self.provider.config('writing')
        with self.provider.using_config('writing', cfg):
            before = self.provider.estimate({}, task='writing')
            self.provider.manage({'action': 'save_profile', 'id': a, 'profile': {'model': 'changed', 'output_price': 99}})
            _, usage = self.invoke(lambda: self.provider.generate({}, None), fixture.CHAPTER)
            self.assertEqual(self.provider.estimate({}, task='writing'), before)
        self.assertEqual(self.requests[0]['body']['model'], 'snapshot'); self.assertEqual(usage['price_snapshot']['output_price'], 3)

    def test_idea_and_sample_jobs_keep_their_own_apis_after_route_switch(self):
        idea_api, style_api = self.add('idea'), self.add('style')
        self.assign({'book_field': idea_api, 'style_learning': style_api})
        ideas = IdeaService(self.store, self.provider)
        with patch('novel_app.ideas.threading.Thread.start'):
            idea = ideas.start({'field': 'title', 'preferences': {}, 'idempotency_key': 'idea', 'budget': 1})
        samples = SampleService(self.store, self.provider); samples._submit = Mock()
        import base64
        sample = samples.upload(self.pid, self.bid, {'name': 'a.txt', 'content_base64': base64.b64encode(fixture.TEXT.encode()).decode(), 'analyze': True, 'apply': False, 'budget': 1})
        self.assign({}, self.add('new'))
        self.invoke(lambda: ideas._run(idea['id']), {'title': '渡口'})
        self.invoke(lambda: samples._process(self.pid, sample['id'], False), fixture.PROFILE)
        self.assertEqual([r['body']['model'] for r in self.requests], ['idea', 'style'])
        self.assertEqual(ideas.get(idea['id'])['status'], 'completed')
        self.assertEqual(samples.list(self.pid, self.bid)[0]['status'], 'ready')

    def test_planning_service_uses_assigned_api_after_default_changes(self):
        planner = self.add('planner'); self.assign({'planning': planner})
        service = PlanningService(self.store, self.provider); service._submit = Mock()
        task = service.start(self.pid, self.bid, {'scope': 'book', 'expected_head': self.snap()['branch']['head'], 'idempotency_key': 'plan', 'budget': 10, 'auto_apply': False})
        self.assign({}, self.add('new'))
        self.invoke(lambda: service._run(self.pid, self.bid, task['id']), lambda body, data: {'summary': '方向已明确', 'fills': [{'key': t['key'], 'value': '以归还信件为主线，终章回到渡口。', 'reason': '接续已有设定'} for t in data['fill_targets']]})
        self.assertEqual(self.requests[0]['body']['model'], 'planner')
        self.assertEqual(service.get(self.pid, self.bid, task['id'])['status'], 'completed')


if __name__ == '__main__': unittest.main()
