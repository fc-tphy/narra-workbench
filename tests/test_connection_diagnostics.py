"""A stopped model request retains its actual connection and useful diagnostics."""
import copy
import json
import socket
import unittest
import urllib.error
from unittest.mock import Mock, patch

from novel_app.logic import AppError, dump
from novel_app.jobs import Worker
import test_review_retry as fixture


class ConnectionDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.h = fixture.ReviewRetryTests(methodName='runTest'); self.h.setUp()
        self.provider, self.worker, self.store = self.h.provider, self.h.worker, self.h.store

    def tearDown(self): self.h.tearDown()

    def request_error(self, error):
        with patch('urllib.request.build_opener') as opener:
            opener.return_value.open.side_effect = error
            with self.assertRaises(AppError) as caught:
                self.provider._request('system', {}, 'model_review', Mock())
        return caught.exception

    def test_wrapped_dns_failure_keeps_reason_connection_and_elapsed_time(self):
        error = self.request_error(urllib.error.URLError(socket.gaierror(-2, 'Name or service not known')))
        t = error.details['transport']
        self.assertEqual(t['kind'], 'dns_resolution'); self.assertEqual(t['exception_type'], 'gaierror')
        self.assertIs(t['request_sent'],False);self.assertEqual(error.details['usage']['cost'],0)
        self.assertEqual(t['errno'], -2); self.assertIn('Name or service not known', t['reason'])
        self.assertEqual(t['timeout_seconds'], 600); self.assertGreaterEqual(t['elapsed_seconds'], 0)
        self.assertEqual(error.details['connection']['model'], 'test-model')
        self.assertIn('连接原因', error.message)

    def test_connection_reason_is_short_and_hides_keys_and_proxy_credentials(self):
        reason = 'proxy https://user:proxy-password@proxy.invalid failed; fake Bearer sk-another-secret api_key=extra-secret token=opaque-secret ' + 'x' * 1000
        error = self.request_error(urllib.error.URLError(reason)); serialized = dump(error.as_dict())
        for secret in ('user:proxy-password', 'fake', 'sk-another-secret', 'extra-secret', 'opaque-secret'):
            self.assertNotIn(secret, serialized)
        self.assertLessEqual(len(error.details['transport']['reason']), 500)
        self.assertIn('proxy.invalid', serialized)

    def test_zero_retry_failure_keeps_review_api_identity_and_frozen_pricing(self):
        result = self.provider.manage({'action':'save_profile','profile':{'name':'审稿 API','base_url':'https://review.example.invalid/v1','model':'review-model','api_key':'private-review-key','input_price':2,'output_price':10,'max_output_tokens':128000,'request_timeout_seconds':900,'network_retry_limit':0}})
        pid = result['saved_profile_id']
        self.provider.manage({'action':'set_routes','routes':{'model_review':pid}})
        self.h.create()
        def change_config(*_):
            self.provider.manage({'action':'save_profile','id':pid,'profile':{'model':'changed-model','input_price':99}})
        with self.h.responses([urllib.error.URLError(ConnectionResetError(54, 'Connection reset by peer'))], change_config): self.h.drain()
        job = self.h.job(); p = job['payload']; u = p['attempts'][-1]['usage']
        self.assertEqual(job['status'], 'result_unknown'); self.assertEqual(len(self.h.requests), 1)
        self.assertEqual(p['network_retry']['status'], 'disabled'); self.assertIn('设为 0 次', job['error']['message'])
        self.assertEqual(u['profile_id'], pid); self.assertEqual(u['model'], 'review-model')
        self.assertEqual(u['price_snapshot']['input_price'], 2); self.assertEqual(u['requested_max_tokens'], 128000)
        self.assertEqual(u['request_timeout_seconds'], 900); self.assertGreater(u['reserved_cost'], 0)
        self.assertIsNone(u['cost']); self.assertIsNone(p['usage']['cost']); self.assertIsNone(p['active_call'])
        self.assertNotIn('private-review-key', dump(p))
        self.assertEqual(self.store.draft(self.h.pid,self.h.bid,p['draft_id'])['text'], fixture.TEXT)
        self.provider.rewrite.assert_not_called()

    def test_interrupted_call_keeps_reservation_but_never_assumes_approval_to_retry(self):
        call = {'stage':'reviewing','started_at':'2026-11-11T00:00:00Z','connection':{'profile_id':'review','model':'review-model'},
                'reserved_cost':.5,'allow_estimated_retry':False,'price_snapshot':{'input_price':2,'output_price':10},
                'requested_max_tokens':128000,'request_timeout_seconds':900}
        payload = {'active_call':copy.deepcopy(call)}
        self.assertTrue(Worker.close_interrupted_call(payload, call))
        self.assertTrue(Worker.close_interrupted_call(payload, call))
        self.assertEqual(len(payload['attempts']), 1)
        u = payload['attempts'][0]['usage']
        self.assertEqual(u['reserved_cost'], .5); self.assertIsNone(u['cost']); self.assertIsNone(payload['usage']['cost'])
        self.assertEqual(u['profile_id'], 'review'); self.assertEqual(u['request_timeout_seconds'], 900)


if __name__ == '__main__': unittest.main()
