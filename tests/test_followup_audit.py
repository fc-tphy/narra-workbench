"""Failure injection for model switches, cancelled writes and durable checkpoints."""
import json
import socket
import unittest
import urllib.error
from contextlib import contextmanager
from unittest.mock import Mock, patch

import test_output_retry as output_fixture
import test_repair_retry as repair_fixture
import test_auto_quality as quality_fixture
import test_request_timeout as timeout_fixture
from planning_fixtures import fake_plan
from novel_app.provider import Provider
from novel_app.logic import AppError


def switch_model(provider, stage):
    profile=provider.manage({'action':'save_profile','profile':{'name':'新的连接','model':'replacement-model',
        'base_url':'https://replacement.example.invalid/v1','api_key':'test-only','input_price':1,'output_price':2,
        'max_output_tokens':1000}})['saved_profile_id']
    routes={**provider.public()['routes'],stage:profile}
    provider.manage({'action':'set_routes','default_profile_id':provider.public()['default_profile_id'],'routes':routes})
    return profile


class FollowupAuditTests(unittest.TestCase):
    def setUp(self):
        self.o=output_fixture.OutputRetryTests(methodName='runTest');self.o.setUp()
        self.h=self.o.h;self.worker,self.store,self.provider=self.o.worker,self.o.store,self.o.provider
        self.pid,self.bid=self.o.pid,self.o.bid

    def tearDown(self):self.o.tearDown()

    def test_explicit_model_switch_after_invalid_json_retries_same_chapter(self):
        self.provider.save({'output_retry_limit':0})
        with self.o.responses(['{"text":']):job=self.h.start()
        self.assertEqual(job['error']['code'],'OUTPUT_RETRY_EXHAUSTED')
        profile=switch_model(self.provider,'writing')
        self.worker.control(self.pid,self.bid,self.h.rid,'resume',options={'use_current_models':True})
        with self.o.responses([self.o.output]):self.worker.tick()
        result=self.h.job();self.assertEqual(result['status'],'completed',result['error'])
        self.assertEqual(result['payload']['selected_plan_id'],job['payload']['selected_plan_id'])
        self.assertEqual(self.o.receipts(result)[-1]['usage']['profile_id'],profile)
        self.assertEqual(len(self.o.receipts(result)),2)

    def test_dns_failure_never_sent_request_and_does_not_consume_budget(self):
        self.provider.save({'network_retry_limit':2,'network_retry_delay':0})
        failure=urllib.error.URLError(socket.gaierror(-2,'Name or service not known'))
        with patch('urllib.request.build_opener') as opener:
            opener.return_value.open.side_effect=failure;job=self.h.start()
        self.assertEqual(job['error']['code'],'NETWORK_RETRY_EXHAUSTED')
        failed=[a for a in job['payload']['attempts'] if a['usage'].get('task')=='writing']
        self.assertEqual(len(failed),3)
        self.assertEqual([a['usage']['cost'] for a in failed],[0,0,0])
        self.assertTrue(all(a['usage']['transport_error']['request_sent'] is False for a in failed))
        self.assertFalse(job['payload']['usage']['cost_is_estimate'])

    def test_dns_failure_with_retry_disabled_needs_no_billing_confirmation(self):
        self.provider.save({'network_retry_limit':0})
        with patch('urllib.request.build_opener') as opener:
            opener.return_value.open.side_effect=urllib.error.URLError(socket.gaierror(-2,'Name or service not known'))
            job=self.h.start()
        self.assertEqual(job['error']['code'],'UPSTREAM_CONNECTION_FAILED')
        self.worker.control(self.pid,self.bid,self.h.rid,'resume')
        with self.o.responses([self.o.output]):self.worker.tick()
        self.assertEqual(self.h.job()['status'],'completed',self.h.job()['error'])

    def test_interruption_after_manuscript_commit_keeps_draft_bound_to_job(self):
        original=self.store.transaction;fired=[]
        @contextmanager
        def interrupted():
            writes=[]
            with original() as db:
                db.set_trace_callback(lambda sql:writes.append(sql) if sql.startswith('UPDATE drafts SET payload=') else None)
                yield db
            if writes and not fired:
                fired.append(True);raise AppError('TEST_INTERRUPTED','模拟提交草稿后进程中断',409)
        with self.o.responses([self.o.output]),patch.object(self.store,'transaction',interrupted):job=self.h.start()
        self.assertTrue(fired);self.assertEqual(job['error']['code'],'TEST_INTERRUPTED')
        self.assertTrue(job['payload'].get('draft_id'),'The body and its job binding must commit together')
        original_id=job['payload']['draft_id']
        self.worker.control(self.pid,self.bid,self.h.rid,'resume')
        with self.o.responses([]):self.worker.tick()
        result=self.h.job();self.assertEqual(result['status'],'completed',result['error'])
        self.assertEqual(result['payload']['draft_id'],original_id);self.assertEqual(len(self.o.calls),1)
        self.assertEqual(self.h.h.snap()['counts']['chapters'],1)

    def test_cancel_at_edit_commit_boundary_preserves_the_original_draft(self):
        self.provider.generate=Mock(return_value=({'title':'验伤','text':quality_fixture.TEXT,'changes':[]},quality_fixture.USAGE))
        original=self.store.save_generated_output
        def cancel(*args,**kw):
            self.worker.control(self.pid,self.bid,self.h.rid,'cancel')
            return original(*args,**kw)
        with patch.object(self.store,'save_generated_output',side_effect=cancel):job=self.h.start()
        d=self.store.draft(self.pid,self.bid,job['payload']['draft_id'])
        self.assertEqual(job['status'],'cancelled');self.assertEqual(d['text'],quality_fixture.TEXT)
        self.assertFalse(d.get('rewrite_history'));self.assertTrue(job['payload']['quality_history'])

    def test_pause_at_edit_commit_keeps_paid_response_for_resume(self):
        self.provider.generate=Mock(return_value=({'title':'验伤','text':quality_fixture.TEXT,'changes':[]},quality_fixture.USAGE))
        original=self.store.save_generated_output
        def pause(*args,**kw):
            self.worker.control(self.pid,self.bid,self.h.rid,'pause')
            return original(*args,**kw)
        with patch.object(self.store,'save_generated_output',side_effect=pause):job=self.h.start()
        d=self.store.draft(self.pid,self.bid,job['payload']['draft_id']);self.assertEqual(d['text'],quality_fixture.TEXT)
        self.worker.control(self.pid,self.bid,self.h.rid,'resume');self.worker.tick()
        result=self.h.job();self.assertEqual(result['status'],'completed',result['error'])
        self.provider.repair.assert_called_once();self.assertEqual(result['payload']['draft_id'],d['id'])

    def test_cancel_after_paid_generation_retains_new_draft_without_review_or_save(self):
        with self.o.responses([self.o.output],lambda *a:self.worker.control(self.pid,self.bid,self.h.rid,'cancel')):job=self.h.start()
        self.assertEqual(job['status'],'cancelled');self.assertTrue(job['payload']['draft_id'])
        self.assertEqual(job['payload']['output'],self.o.output)
        self.assertEqual(self.h.h.snap()['counts']['chapters'],0);self.assertEqual(len(self.h.h.snap()['drafts']),1)
        self.provider.review.assert_not_called();self.assertEqual(len(self.o.calls),1)

    def test_planning_can_switch_model_after_a_rejected_response(self):
        self.provider.save({'output_retry_limit':0})
        self.provider.plan_next=lambda *a,**kw:Provider.plan_next(self.provider,*a,**kw)
        with self.o.responses(['{"title":']):job=self.h.start()
        self.assertEqual(job['error']['code'],'OUTPUT_RETRY_EXHAUSTED')
        profile=switch_model(self.provider,'planning')
        self.worker.control(self.pid,self.bid,self.h.rid,'resume',options={'use_current_models':True})
        with self.o.responses([lambda data:fake_plan(data['context'],data['next_chapter'])[0],self.o.output]):self.worker.tick()
        result=self.h.job();self.assertEqual(result['status'],'completed',result['error'])
        planned=[a for a in result['payload']['attempts'] if a['usage'].get('task')=='planning' and a['status']=='succeeded']
        self.assertEqual(planned[-1]['usage']['profile_id'],profile)
        self.assertEqual(self.h.h.snap()['counts']['chapters'],1)

    def test_changing_model_does_not_authorize_a_changed_prompt(self):
        self.provider.save({'output_retry_limit':0})
        with self.o.responses(['{"text":']):job=self.h.start()
        switch_model(self.provider,'writing');old=self.provider.system_prompt
        self.provider.system_prompt=lambda *a,**kw:old(*a,**kw)+'\nchanged source requirements'
        self.worker.control(self.pid,self.bid,self.h.rid,'resume',options={'use_current_models':True})
        with self.o.responses([]):self.worker.tick()
        self.assertEqual(self.h.job()['error']['code'],'OUTPUT_RESPONSE_MISMATCH')

    def test_dns_failure_does_not_erase_the_previous_format_error_checkpoint(self):
        self.provider.save({'output_retry_limit':0,'network_retry_limit':0})
        with self.o.responses(['{"text":']):job=self.h.start()
        checkpoint=job['payload']['failed_generation'];response=job['payload']['failed_output']
        self.provider.save({'output_retry_limit':3});self.worker.control(self.pid,self.bid,self.h.rid,'resume')
        with patch('urllib.request.build_opener') as opener:
            opener.return_value.open.side_effect=urllib.error.URLError(socket.gaierror(-2,'Name or service not known'))
            self.worker.tick()
        result=self.h.job();self.assertEqual(result['error']['code'],'UPSTREAM_CONNECTION_FAILED')
        self.assertEqual(result['payload']['failed_generation'],checkpoint);self.assertEqual(result['payload']['failed_output'],response)
        self.worker.control(self.pid,self.bid,self.h.rid,'resume')
        with self.o.responses([self.o.output]):self.worker.tick()
        self.assertEqual(self.h.job()['status'],'completed',self.h.job()['error'])

    def test_batch_resumes_after_switch_and_saves_each_chapter_once(self):
        self.provider.save({'output_retry_limit':0})
        with self.o.responses(['{"text":']):job=self.h.start(max_chapters=2)
        switch_model(self.provider,'writing')
        self.worker.control(self.pid,self.bid,self.h.rid,'resume',options={'use_current_models':True})
        with self.o.responses([self.o.output,self.o.output]):
            for _ in range(4):
                if not self.worker.tick():break
        run=next(r for r in self.worker.list_runs(self.pid,self.bid) if r['id']==self.h.rid)
        self.assertEqual(run['status'],'completed');self.assertEqual(len(run['jobs']),2)
        self.assertEqual(self.h.h.snap()['counts']['chapters'],2);self.assertEqual(self.h.h.snap()['memory_status']['chapters'],2)
        self.assertEqual(len({j['payload']['draft_id'] for j in run['jobs']}),2)


class RepairSwitchAuditTests(unittest.TestCase):
    def setUp(self):self.h=repair_fixture.RepairRetryTests(methodName='runTest');self.h.setUp()
    def tearDown(self):self.h.tearDown()

    def test_explicit_model_switch_after_rejected_patch_resumes_original_edit(self):
        h=self.h;h.provider.save({'repair_retry_limit':0})
        with h.responses([False]):job=h.h.start()
        self.assertEqual(job['error']['code'],'REPAIR_RETRY_EXHAUSTED')
        profile=switch_model(h.provider,'rewriting')
        h.worker.control(h.pid,h.bid,h.h.rid,'resume',options={'use_current_models':True})
        with h.responses([True]):h.worker.tick()
        result=h.h.job();self.assertEqual(result['status'],'completed',result['error'])
        self.assertEqual(job['payload']['draft_id'],result['payload']['draft_id'])
        self.assertEqual(h.draft()['text'],quality_fixture.TEXT.replace(quality_fixture.BAD,quality_fixture.FIXED))
        successes=[a for a in result['payload']['attempts'] if a['status']=='succeeded' and a['usage'].get('task')=='rewriting']
        self.assertEqual(successes[-1]['usage']['profile_id'],profile)

    def test_model_switch_does_not_bypass_an_author_edit(self):
        h=self.h;h.provider.save({'repair_retry_limit':0})
        with h.responses([False]):job=h.h.start()
        d=h.draft();h.store.update_draft(h.pid,h.bid,d['id'],{'version':d['version'],'text':d['text']+'作者新增段落。'})
        switch_model(h.provider,'rewriting');h.worker.control(h.pid,h.bid,h.h.rid,'resume',options={'use_current_models':True})
        with h.responses([]):h.worker.tick()
        self.assertEqual(h.h.job()['error']['code'],'STALE_DRAFT');self.assertTrue(h.draft()['text'].endswith('作者新增段落。'))


class IdeationDNSAuditTests(unittest.TestCase):
    def setUp(self):self.h=timeout_fixture.RequestTimeoutTests(methodName='runTest');self.h.setUp()
    def tearDown(self):self.h.tearDown()

    def test_ideation_dns_failure_does_not_consume_reserved_model_cost(self):
        h=self.h;h.provider.estimate=Mock(return_value=.6);task=h.start(budget=.7)
        error=urllib.error.URLError(socket.gaierror(-2,'Name or service not known'))
        with h.responses([error,error,{'title':'雨港'}]):h.ideas._run(task['id'])
        saved=h.saved(task);self.assertEqual(saved['status'],'completed',saved.get('error'))
        self.assertEqual([a['usage']['cost'] for a in saved['attempts'][:2]],[0,0])
        self.assertEqual(len(h.requests),3);self.assertFalse(saved['usage']['cost_is_estimate'])
