"""Configurable waits and durable, budgeted retries of the same book idea."""
import copy
import json
import socket
import threading
import unittest
import urllib.error
from contextlib import contextmanager
from unittest.mock import Mock, patch

import test_token_settings as fixture
from novel_app.ideas import IdeaService
from novel_app.logic import AppError, dump


class RequestTimeoutTests(unittest.TestCase):
    def setUp(self):
        self.h = fixture.TokenSettingsTests(methodName='runTest'); self.h.setUp()
        self.provider, self.store = self.h.provider, self.h.store
        self.provider.save({'network_retry_limit': 2, 'network_retry_delay': 0})
        self.ideas = IdeaService(self.store, self.provider)
        self.requests = []

    def tearDown(self): self.h.tearDown()

    @contextmanager
    def responses(self, outputs):
        values = iter(outputs)
        def opened(request, **kwargs):
            self.requests.append({'body': json.loads(request.data), **kwargs})
            value = next(values)
            if isinstance(value, Exception): raise value
            raw = json.dumps({'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(value)}}],
                              'usage': {'prompt_tokens': 12, 'completion_tokens': 25}}).encode()
            class Response:
                def __enter__(self): return self
                def __exit__(self, *args): pass
                def read(self, _): return raw
            return Response()
        with patch('urllib.request.build_opener') as opener:
            opener.return_value.open.side_effect = opened
            yield

    def start(self, **fields):
        with patch('novel_app.ideas.threading.Thread.start'):
            return self.ideas.start({'field': 'title', 'preferences': {'genre': '修仙'}, 'budget': 10,
                                     'idempotency_key': 'same-idea', **fields})

    def saved(self, task): return self.ideas.get(task['id'])

    def test_default_wait_is_600_and_all_tasks_use_the_configured_wait(self):
        self.assertEqual(self.provider.config()['request_timeout_seconds'], 600)
        self.provider.save({'request_timeout_seconds': 1200})
        for _, call, output in self.h.calls():
            with self.responses([output]): _, usage = call()
            self.assertEqual(self.requests[-1]['timeout'], 1200)
            self.assertEqual(usage['request_timeout_seconds'], 1200)
            self.assertEqual(usage['requested_max_tokens'], 64000)

    def test_invalid_wait_never_changes_configuration_and_large_values_are_kept(self):
        before = self.provider.path.read_bytes()
        for value in (0, -1, True, [], None, '', 'infinite', float('inf'), float('nan')):
            with self.subTest(value=value), self.assertRaises(AppError): self.provider.save({'request_timeout_seconds': value})
            self.assertEqual(self.provider.path.read_bytes(), before)
        self.provider.save({'request_timeout_seconds': 86400})
        self.assertEqual(self.provider.config()['request_timeout_seconds'], 86400)

    def test_each_api_uses_its_own_wait(self):
        public = self.provider.manage({'action': 'save_profile', 'profile': {'name': '构思 API', 'model': 'other',
            'base_url': 'https://other.example.invalid/v1', 'api_key': 'fake-second', 'input_price': 1, 'output_price': 1, 'request_timeout_seconds': 900}})
        self.provider.manage({'action': 'set_routes', 'routes': {'book_field': public['saved_profile_id']}})
        with self.responses([{'title': '雨港'}, fixture.CHAPTER]):
            self.provider.ideate({}, 'title', 'seed'); self.provider.generate({}, None)
        self.assertEqual([r['timeout'] for r in self.requests], [900, 600])

    def test_timeout_error_reports_the_actual_connection_role_and_wait(self):
        self.provider.save({'name': '构思 GPT', 'request_timeout_seconds': 1800})
        with self.responses([socket.timeout()]), self.assertRaises(AppError) as caught:
            self.provider.ideate({}, 'title', 'seed')
        e = caught.exception
        self.assertIn('构思 GPT', e.message); self.assertIn('单项构思', e.message); self.assertIn('1800', e.message)
        self.assertEqual(e.details['transport']['timeout_seconds'], 1800)
        self.assertIn('elapsed_seconds', e.details['transport'])
        self.assertNotIn('fake-key', dump(e.as_dict()))

    def test_ideation_retries_same_payload_and_keeps_both_call_costs(self):
        task = self.start()
        with self.responses([socket.timeout(), {'title': '山外'}]): self.ideas._run(task['id'])
        p = self.saved(task)
        self.assertEqual(p['status'], 'completed', p.get('error'))
        self.assertEqual(len(self.requests), 2); self.assertEqual(self.requests[0]['body'], self.requests[1]['body'])
        self.assertEqual(p['output']['title'], '山外'); self.assertFalse(p['active_call'])
        self.assertEqual(p['network_retry']['count'], 1); self.assertEqual(p['network_retry']['status'], 'succeeded')
        self.assertEqual(len(p['attempts']), 2); self.assertEqual(p['attempts'][0]['status'], 'unknown')
        self.assertTrue(p['usage']['cost_is_estimate']); self.assertGreater(p['usage']['cost'], p['attempts'][1]['usage']['cost'])
        self.assertIsNone(p['usage']['input_tokens']); self.assertEqual(p['preferences']['genre'], '修仙')

    def test_wrapped_connection_timeout_uses_the_same_diagnostic_and_retry_path(self):
        task = self.start()
        with self.responses([urllib.error.URLError(socket.timeout()), {'title': '山外'}]): self.ideas._run(task['id'])
        p = self.saved(task)
        self.assertEqual(p['status'], 'completed'); self.assertEqual(len(self.requests), 2)
        transport = p['attempts'][0]['usage']['transport_error']
        self.assertEqual(transport['kind'], 'timeout'); self.assertEqual(transport['timeout_seconds'], 600)

    def test_wait_setting_can_change_between_retries_without_changing_the_output_cap(self):
        task = self.start()
        def wait(_): self.provider.save({'request_timeout_seconds': 1200, 'max_output_tokens': 128000}); return False
        self.ideas.stop = Mock(is_set=Mock(return_value=False), wait=Mock(side_effect=wait))
        with self.responses([socket.timeout(), {'title': '山外'}]): self.ideas._run(task['id'])
        self.assertEqual(self.saved(task)['status'], 'completed')
        self.assertEqual([r['timeout'] for r in self.requests], [600, 1200])
        self.assertEqual([r['body']['max_tokens'] for r in self.requests], [64000, 64000])

    def test_concurrent_execution_of_one_idea_does_not_duplicate_the_call(self):
        task = self.start(); started, release = threading.Event(), threading.Event()
        def call(*_, **__):
            started.set(); self.assertTrue(release.wait(5))
            return {'title': '山外'}, {'input_tokens': 12, 'output_tokens': 25, 'cost': .001}
        self.provider.ideate = Mock(side_effect=call)
        thread = threading.Thread(target=self.ideas._run, args=(task['id'],))
        thread.start()
        try:
            self.assertTrue(started.wait(5)); self.ideas._run(task['id'])
            self.provider.ideate.assert_called_once()
        finally:
            release.set(); thread.join(5)
        self.assertFalse(thread.is_alive()); self.assertEqual(self.saved(task)['status'], 'completed')

    def test_zero_retries_is_respected_and_no_partial_result_is_claimed(self):
        self.provider.save({'network_retry_limit': 0}); task = self.start()
        with self.responses([socket.timeout()]): self.ideas._run(task['id'])
        p = self.saved(task)
        self.assertEqual(p['status'], 'result_unknown'); self.assertEqual(len(self.requests), 1)
        self.assertIsNone(p['usage']['cost']); self.assertNotIn('output', p)
        self.assertEqual(len(p['attempts']), 1); self.assertEqual(p['network_retry']['limit'], 0)

    def test_retries_obey_original_budget_and_keep_previous_attempt(self):
        self.provider.estimate = Mock(return_value=.6); task = self.start(budget=1)
        with self.responses([socket.timeout()]): self.ideas._run(task['id'])
        p = self.saved(task)
        self.assertEqual(p['error']['code'], 'BUDGET_LIMIT_REACHED'); self.assertEqual(len(self.requests), 1)
        self.assertEqual(p['usage']['cost'], .6); self.assertEqual(len(p['attempts']), 1)

    def test_exhaustion_preserves_all_attempts_and_does_not_become_zero_cost(self):
        self.provider.save({'network_retry_limit': 1}); task = self.start()
        with self.responses([socket.timeout(), socket.timeout()]): self.ideas._run(task['id'])
        p = self.saved(task)
        self.assertEqual(p['error']['code'], 'NETWORK_RETRY_EXHAUSTED'); self.assertEqual(len(self.requests), 2)
        self.assertEqual(p['network_retry']['status'], 'exhausted'); self.assertGreater(p['usage']['cost'], 0)
        self.assertEqual(len(p['attempts']), 2); self.assertNotIn('output', p)

    def test_non_network_output_error_does_not_trigger_extra_generation(self):
        task = self.start()
        with self.responses([{}]): self.ideas._run(task['id'])
        p = self.saved(task)
        self.assertEqual(p['status'], 'failed'); self.assertEqual(len(self.requests), 1)
        self.assertEqual(len(p['attempts']), 1); self.assertIn('failed_output', p); self.assertGreater(p['usage']['cost'], 0)

    def test_model_change_during_wait_stops_before_another_call(self):
        task = self.start()
        def wait(_): self.provider.save({'model': 'changed-model'}); return False
        self.ideas.stop = Mock(is_set=Mock(return_value=False), wait=Mock(side_effect=wait))
        with self.responses([socket.timeout()]): self.ideas._run(task['id'])
        p = self.saved(task)
        self.assertEqual(p['error']['code'], 'MODEL_CHANGED'); self.assertEqual(len(self.requests), 1)
        self.assertEqual(len(p['attempts']), 1); self.assertGreater(p['usage']['cost'], 0)

    def test_stopping_during_backoff_prevents_a_second_call(self):
        task = self.start()
        self.ideas.stop = Mock(is_set=Mock(return_value=False), wait=Mock(return_value=True))
        with self.responses([socket.timeout()]): self.ideas._run(task['id'])
        p = self.saved(task)
        self.assertEqual(p['error']['code'], 'INTERRUPTED'); self.assertEqual(len(self.requests), 1)
        self.assertGreater(p['usage']['cost'], 0)

    def test_completed_idea_is_not_called_again(self):
        task = self.start()
        with self.responses([{'title': '山外'}]):
            self.ideas._run(task['id']); self.ideas._run(task['id'])
        self.assertEqual(self.saved(task)['status'], 'completed'); self.assertEqual(len(self.requests), 1)

    def test_recovery_distinguishes_unsent_request_and_active_call(self):
        task = self.start(); self.ideas.recover(); p = self.saved(task)
        self.assertEqual(p['status'], 'failed'); self.assertEqual(p['error']['code'], 'INTERRUPTED')
        task = self.start(idempotency_key='active')
        with self.store.transaction() as db:
            p = json.loads(db.execute('SELECT payload FROM idea_jobs WHERE id=?', (task['id'],)).fetchone()[0])
            p.update(active_call=True, active_connection=self.provider.identity(self.provider.config('book_field')),
                     active_request={'reserved_cost': .7, 'allow_estimated_retry': True})
            db.execute('UPDATE idea_jobs SET payload=? WHERE id=?', (dump(p), task['id']))
        self.ideas.recover(); self.ideas.recover(); p = self.saved(task)
        self.assertEqual(p['status'], 'result_unknown'); self.assertEqual(len(p['attempts']), 1); self.assertEqual(p['usage']['cost'], .7)

    def test_recovery_finishes_a_persisted_response_without_calling_again(self):
        task = self.start()
        with self.store.transaction() as db:
            p = json.loads(db.execute('SELECT payload FROM idea_jobs WHERE id=?', (task['id'],)).fetchone()[0])
            p.update(output={'title': '已返回的书名'}, active_call=False, network_retry={'status': 'succeeded'}, usage={'cost': .001})
            db.execute('UPDATE idea_jobs SET payload=? WHERE id=?', (dump(p), task['id']))
        self.provider.ideate = Mock(side_effect=AssertionError('Saved response must be reused'))
        self.ideas.recover(); self.assertEqual(self.saved(task)['status'], 'completed')
        self.assertEqual(self.saved(task)['output']['title'], '已返回的书名')


if __name__ == '__main__': unittest.main()
