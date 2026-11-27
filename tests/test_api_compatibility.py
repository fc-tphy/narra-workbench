"""Provider parameter compatibility and actionable, redacted HTTP failures."""
import io
import json
import unittest
import urllib.error
from unittest.mock import Mock, patch

import test_token_settings as fixture
from novel_app.ideas import IdeaService
from novel_app.logic import AppError


class APICompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.h = fixture.TokenSettingsTests(methodName='runTest'); self.h.setUp()
        self.provider = self.h.provider

    def tearDown(self): self.h.tearDown()

    def failure(self, value, status=400, headers=None, fp=None):
        if fp is None:
            raw = json.dumps(value).encode() if isinstance(value, (dict, list)) else value
            fp = io.BytesIO(raw)
        original = urllib.error.HTTPError('https://example.invalid/v1/chat/completions', status, 'failure', headers or {'Content-Type': 'application/json'}, fp)
        with patch('urllib.request.build_opener') as opener:
            opener.return_value.open.side_effect = original
            with self.assertRaises(AppError) as caught:
                self.provider.ideate({}, 'title', 'seed')
        self.assertTrue(fp.closed)
        return caught.exception

    def test_openai_all_tasks_use_completion_tokens_without_a_hidden_ceiling(self):
        self.provider.save({'base_url': 'https://api.openai.com/v1', 'model': 'gpt-6.1-sol', 'max_output_tokens': 300000})
        for task, call, output in self.h.calls():
            with self.subTest(task=task):
                body, (_, usage) = self.h.invoke(call, output)
                self.assertNotIn('max_tokens', body)
                self.assertEqual(body['max_completion_tokens'], 300000)
                self.assertEqual(usage['requested_token_parameter'], 'max_completion_tokens')

    def test_deepseek_and_existing_compatible_endpoints_keep_max_tokens(self):
        for address in ('https://api.deepseek.com', 'https://example.invalid/v1', 'https://api.openai.com.example.invalid/v1', 'http://127.0.0.1:8080/v1'):
            self.provider.save({'base_url': address})
            body, _ = self.h.invoke(lambda: self.provider.ideate({}, 'title', 'seed'), {'title': '雨港'})
            self.assertEqual(body['max_tokens'], 64000); self.assertNotIn('max_completion_tokens', body)

    def test_endpoint_parameter_can_be_overridden_and_inherited_by_a_copy(self):
        self.provider.save({'output_token_parameter': 'max_completion_tokens'})
        body, _ = self.h.invoke(lambda: self.provider.ideate({}, 'title', 'seed'), {'title': '雨港'})
        self.assertEqual(body['max_completion_tokens'], 64000)
        self.provider.save({'base_url': 'https://api.openai.com/v1', 'output_token_parameter': 'max_tokens'})
        body, _ = self.h.invoke(lambda: self.provider.ideate({}, 'title', 'seed'), {'title': '雨港'})
        self.assertEqual(body['max_tokens'], 64000)

    def test_unknown_parameter_is_rejected_without_saving(self):
        before = self.provider.path.read_bytes()
        for value in ('max_output_tokens', [], None, True):
            with self.subTest(value=value), self.assertRaises(AppError): self.provider.save({'output_token_parameter': value})
            self.assertEqual(self.provider.path.read_bytes(), before)

    def test_http400_keeps_the_specific_reason_parameter_and_request_id(self):
        error = self.failure({'error': {'message': "Unsupported parameter: 'max_tokens'. Use 'max_completion_tokens' instead.", 'type': 'invalid_request_error', 'code': 'unsupported_parameter', 'param': 'max_tokens'}}, headers={'x-request-id': 'req-fixture'})
        self.assertEqual(error.code, 'UPSTREAM_ERROR'); self.assertFalse(error.retryable)
        self.assertIn('Unsupported parameter', error.message); self.assertIn('max_completion_tokens', error.message)
        self.assertEqual(error.details['upstream']['param'], 'max_tokens')
        self.assertEqual(error.details['upstream']['request_id'], 'req-fixture')
        self.assertEqual(error.details['transport']['requested_token_parameter'], 'max_tokens')

    def test_token_ceiling_error_tells_the_user_which_connection_and_task(self):
        self.provider.save({'name': '审稿 GPT', 'max_output_tokens': 300000})
        error = self.failure({'error': {'message': 'max_completion_tokens must be less than or equal to 128000.', 'param': 'max_completion_tokens', 'code': 'invalid_value'}})
        self.assertIn('128000', error.message); self.assertIn('300000', error.message)
        self.assertIn('审稿 GPT', error.message); self.assertIn('单项构思', error.message)
        self.assertIn('模型管理', error.message)

    def test_error_credentials_are_redacted_and_unrelated_body_fields_not_returned(self):
        secret = 'sk-' + 'testvalue' * 4
        self.provider.save({'api_key': secret})
        error = self.failure({'error': {'message': f'Invalid Authorization: Bearer {secret}; api_key=another-secret', 'code': secret}, 'request_body': 'private input never display'}, headers={'x-request-id': secret})
        serialized = json.dumps(error.as_dict())
        for value in (secret, 'another-secret', 'private input never display'):
            self.assertNotIn(value, serialized)
        self.assertIn('[REDACTED]', serialized)

    def test_html_oversized_or_invalid_error_bodies_keep_a_stable_fallback(self):
        for body, headers in ((b'<html>private proxy dump</html>', {'Content-Type': 'text/html'}), (b'{"error":', {}), (b'x' * 20000, {}), (b'', {}), (json.dumps({'error': {'message': ['bad']}}).encode(), {})):
            with self.subTest(body=body[:20]):
                error = self.failure(body, headers=headers)
                self.assertEqual(error.code, 'UPSTREAM_ERROR'); self.assertIn('HTTP 400', error.message)
                self.assertNotIn('private proxy dump', error.message)

    def test_failure_while_reading_the_error_does_not_hide_original_http_status(self):
        class Broken(io.BytesIO):
            def read(self, _): raise ConnectionResetError()
        error = self.failure(b'', status=503, fp=Broken())
        self.assertEqual(error.code, 'UPSTREAM_ERROR'); self.assertTrue(error.retryable)
        self.assertEqual(error.details['transport']['http_status'], 503)

    def test_ideation_poll_retains_actionable_error_without_overwriting_input(self):
        service = IdeaService(self.h.store, self.provider)
        with patch('novel_app.ideas.threading.Thread.start'):
            task = service.start({'field': 'title', 'preferences': {'genre': '修仙'}, 'budget': 1, 'idempotency_key': 'http400'})
        original = urllib.error.HTTPError('https://example.invalid', 400, 'bad request', {}, io.BytesIO(json.dumps({'error': {'message': 'Requested output exceeds 128000', 'param': 'max_tokens'}}).encode()))
        with patch('urllib.request.build_opener') as opener:
            opener.return_value.open.side_effect = original
            service._run(task['id'])
        saved = service.get(task['id'])
        self.assertEqual(saved['status'], 'failed'); self.assertEqual(saved['preferences']['genre'], '修仙')
        self.assertIn('128000', saved['error']['message'])
        self.assertEqual(saved['error']['details']['upstream']['param'], 'max_tokens')


if __name__ == '__main__': unittest.main()
