"""Native Codex uses account auth and the same validated model pipeline."""
import json
import unittest
from pathlib import Path
from unittest.mock import patch
import test_prose_policy as fixture
from novel_app import codex_transport as ct
from novel_app.logic import AppError
from novel_app.usage import aggregate_usage
from novel_app.task_budget import budget_summary


class CodexTransportTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.ProsePolicyTests(methodName='runTest');self.h.setUp()
        self.provider=self.h.provider
        self.runtime=ct.runtime_dir(self.provider.root);self.runtime.mkdir(parents=True)
        (self.runtime/'auth.json').write_text(json.dumps({'auth_mode':'chatgpt','tokens':{'access_token':'fake'}}))
    def tearDown(self):self.h.tearDown()
    def profile(self):
        return self.provider.manage({'action':'save_profile','profile':{'name':'Codex','transport':'codex_cli','model':'local-test'}})
    def test_routes_and_native_response_use_account_usage_without_http(self):
        result=self.profile();pid=result['saved_profile_id']
        self.provider.manage({'action':'set_routes','default_profile_id':pid,'routes':{}})
        self.provider.require_tasks(['planning','writing'])
        response=ct.result_from_events([{'type':'turn.completed','usage':{'input_tokens':100,'output_tokens':30,'cached_input_tokens':20}}],'{"title":"标题"}',0,'call')
        with patch('novel_app.codex_transport.request',return_value=response) as request, patch('urllib.request.build_opener') as http:
            value,usage=self.provider._request('只返回 JSON',{},'planning',lambda o:o)
        self.assertEqual(value,{'title':'标题'});http.assert_not_called();request.assert_called_once()
        self.assertEqual(usage['input_tokens'],100);self.assertEqual(usage['cost'],0)
        self.assertEqual(usage['billing_mode'],'chatgpt_subscription')
        self.assertIsNone(usage['requested_max_tokens'])
        totals=aggregate_usage({'attempts':[{'usage':usage},{'usage':usage}]})
        self.assertEqual(totals['billing_mode'],'chatgpt_subscription');self.assertEqual(totals['input_tokens'],200)
        budget=budget_summary({'budget':3,'attempts':[{'usage':usage},{'usage':{'cost':1,'input_tokens':5,'output_tokens':5}}]})
        self.assertTrue(budget['account_usage']);self.assertEqual(budget['spent'],1);self.assertEqual(budget['remaining'],2)
        public=self.provider.public();self.assertTrue(public['configured']);self.assertFalse(public['output_limit_supported'])
        self.assertNotIn('api_key',public);self.assertNotIn('fake',json.dumps(public))
    def test_failed_or_tool_turn_is_never_accepted_as_text(self):
        with self.assertRaises(AppError):ct.result_from_events([{'type':'turn.failed','error':{'message':'failure'}}],'old',1,'c')
        with self.assertRaises(AppError):ct.result_from_events([{'type':'turn.completed'}, {'type':'item.completed','item':{'type':'command_execution'}}],'text',0,'c')
    def test_command_disables_tools_and_uses_project_runtime(self):
        with patch('novel_app.codex_transport.locate_cli',return_value='/bin/echo'):
            cmd=ct.command(self.provider.root,{'model':'local-test'},self.runtime)
        self.assertIn('shell_tool',cmd);self.assertIn('agents.enabled=false',cmd);self.assertIn('--ephemeral',cmd)
        self.assertIn('model_providers.narra_codex.supports_websockets=false',cmd)
        self.assertEqual(cmd[cmd.index('-C')+1],str(self.runtime))
    def test_rejects_invalid_transport_and_cli_path(self):
        for data in ({'transport':'bad'},{'transport':'codex_cli','cli_path':[]}):
            with self.assertRaises(AppError):self.provider.validate_config(data)
    def test_reconnect_refreshes_only_project_login_copy(self):
        home=self.provider.root/'fixture-home';(home/'.codex').mkdir(parents=True)
        original=json.dumps({'auth_mode':'chatgpt','tokens':{'access_token':'refreshed-fake'}})
        source=home/'.codex'/'auth.json';source.write_text(original)
        with patch('novel_app.codex_transport.Path.home',return_value=home),patch('novel_app.codex_transport.locate_cli',return_value='/bin/echo'):
            ct.connect(self.provider.root,'local-test')
        self.assertEqual((self.runtime/'auth.json').read_text(),original)
        self.assertEqual(source.read_text(),original)
        self.assertEqual((self.runtime/'auth.json').stat().st_mode & 0o777,0o600)


if __name__=='__main__':unittest.main()
