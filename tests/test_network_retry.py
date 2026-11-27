from quality_fixtures import patch_response
"""Automatic reconnect preserves the same request, source, and batch budget."""
import copy,http.client,unittest,urllib.error
from unittest.mock import Mock
from novel_app.logic import AppError
from novel_app.provider import Provider
from planning_fixtures import fake_plan
import test_review_retry as fixture


class NetworkRetryTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.ReviewRetryTests(methodName='runTest');self.h.setUp()
        self.provider,self.worker,self.store=self.h.provider,self.h.worker,self.h.store
        self.provider.save({'network_retry_limit':2,'network_retry_delay':0})
    def tearDown(self):self.h.tearDown()
    def drain(self):
        for _ in range(30):
            if not self.worker.tick():break

    def test_review_reconnects_without_rewriting_and_estimates_missing_usage(self):
        self.h.create()
        with self.h.responses([http.client.IncompleteRead(b' '),fixture.GOOD]):self.drain()
        run=self.h.run_data();p=self.h.job()['payload']
        self.assertEqual(run['status'],'completed');self.assertEqual(len(self.h.requests),2)
        self.assertEqual(self.h.sent_data(0),self.h.sent_data(1));self.provider.rewrite.assert_not_called()
        self.assertEqual(p['review_retry']['count'],0);self.assertEqual(p['network_retry']['count'],1)
        self.assertEqual(p['network_retry']['status'],'succeeded');self.assertEqual(len(p['attempts']),4)
        failed=next(a for a in p['attempts'] if a['status']=='unknown')
        self.assertGreater(failed['usage']['cost'],0);self.assertTrue(failed['usage']['cost_is_estimate'])
        self.assertEqual(failed['usage']['cost'],failed['usage']['reserved_cost'])
        self.assertTrue(p['usage']['cost_is_estimate']);self.assertIsNone(p['usage']['input_tokens'])

    def test_writing_reconnects_without_creating_another_draft(self):
        self.provider.generate=Mock(wraps=Provider.generate.__get__(self.provider));self.h.create()
        output={'title':'山路','text':fixture.TEXT,'changes':[]}
        with self.h.responses([ConnectionResetError(),output,fixture.GOOD]):self.drain()
        self.assertEqual(self.h.run_data()['status'],'completed');self.assertEqual(self.provider.generate.call_count,2)
        self.assertEqual(self.h.snap()['counts']['chapters'],1);self.assertEqual(len(self.h.run_data()['jobs']),1)
        self.assertEqual(self.h.sent_data(0),self.h.sent_data(1))

    def test_planning_reconnects_before_publishing_a_single_plan(self):
        counter=[]
        def plan(context,instruction):
            counter.append(copy.deepcopy(instruction))
            if len(counter)==1:raise AppError('UPSTREAM_RESULT_UNKNOWN','网络中断',502,details={'transport':{'kind':'connection_interrupted','task':'planning'}})
            return fake_plan(context,instruction)
        self.provider.plan_next=Mock(side_effect=plan);self.h.create()
        with self.h.responses([fixture.GOOD]):self.drain()
        self.assertEqual(self.h.run_data()['status'],'completed');self.assertEqual(counter[0],counter[1])
        self.provider.generate.assert_called_once();self.assertEqual(self.h.snap()['counts']['chapters'],1)
        self.assertEqual(sum(a['status']=='unknown' for a in self.h.job()['payload']['attempts']),1)

    def test_second_rewrite_reconnects_then_continues_all_ten_chapters(self):
        self.provider.repair=Mock(wraps=Provider.repair.__get__(self.provider))
        bad=copy.deepcopy(fixture.GOOD);bad['passed']=False;bad['layers']['language']['passed']=False
        bad['issues']=[{'category':'language','severity':'must_fix','quote':'她把信折好','explanation':'核对动作顺序。'}]
        first={'title':'山路','text':fixture.TEXT+'她迈过门槛。','changes':[]}
        second={**first,'text':first['text']+'她停下来。'}
        self.h.create(max_chapters=10,auto_plan=True)
        with self.h.responses([fixture.GOOD]*3+[bad,lambda data:patch_response(data,first['text']),bad,http.client.IncompleteRead(b' '),lambda data:patch_response(data,second['text'])]+[fixture.GOOD]*7):self.drain()
        run=self.h.run_data();self.assertEqual(run['status'],'completed',run['jobs'][-1]['error'])
        self.assertEqual(run['progress']['completed_new_chapters'],10);self.assertEqual(self.provider.generate.call_count,10)
        self.assertEqual(self.provider.repair.call_count,3);self.assertEqual(self.provider.plan_next.call_count,10)
        p=run['jobs'][3]['payload'];self.assertEqual(p['quality_round'],2)
        self.assertEqual(sum(a['status']=='unknown' for a in p['attempts']),1)
        self.assertEqual(self.h.sent_data(6),self.h.sent_data(7))
        self.assertEqual([c['seq'] for c in self.h.snap()['state']['chapters']],list(range(1,11)))

    def test_reconnect_and_quote_retries_have_separate_counts_and_no_double_billing(self):
        self.h.create()
        with self.h.responses([http.client.IncompleteRead(b' '),fixture.BAD_CHANGE,fixture.GOOD]):self.drain()
        self.assertEqual(self.h.run_data()['status'],'completed');p=self.h.job()['payload']
        self.assertEqual(len(p['attempts']),5);self.assertEqual(p['review_retry']['count'],1)
        self.assertEqual(len(p['review_failures']),1);self.assertEqual(sum(a['status']=='unknown' for a in p['attempts']),1)

    def test_exhaustion_keeps_prose_and_explicit_resume_retries_current_step(self):
        self.h.create()
        with self.h.responses([http.client.IncompleteRead(b' ')]*3):self.drain()
        job=self.h.job();self.assertEqual(len(self.h.requests),3);self.assertEqual(job['error']['code'],'NETWORK_RETRY_EXHAUSTED')
        self.assertEqual(self.h.run_data()['status'],'paused');self.assertEqual(job['payload']['network_retry']['count'],2)
        self.assertEqual(self.store.draft(self.h.pid,self.h.bid,job['payload']['draft_id'])['text'],fixture.TEXT)
        self.worker.control(self.h.pid,self.h.bid,self.h.rid,'resume')
        with self.h.responses([fixture.GOOD]):self.drain()
        self.assertEqual(self.h.run_data()['status'],'completed');self.provider.generate.assert_called_once()

    def test_reserved_unknown_cost_is_charged_against_remaining_batch_budget(self):
        self.provider.estimate=Mock(return_value=.5);self.h.create(budget=1)
        with self.h.responses([http.client.IncompleteRead(b' ')]):self.drain()
        self.assertEqual(len(self.h.requests),1);self.assertEqual(self.h.job()['error']['code'],'BUDGET_LIMIT_REACHED')
        self.assertTrue(self.h.job()['payload']['usage']['cost_is_estimate']);self.assertIsNone(self.h.job()['payload']['active_call'])

    def test_disabling_reconnect_after_budget_pause_still_allows_one_manual_attempt(self):
        self.provider.estimate=Mock(return_value=.5);self.h.create(budget=1)
        with self.h.responses([http.client.IncompleteRead(b' ')]):self.drain()
        self.assertEqual(self.h.job()['error']['code'],'BUDGET_LIMIT_REACHED')
        self.provider.save({'network_retry_limit':0})
        self.worker.control(self.h.pid,self.h.bid,self.h.rid,'resume',budget=10)
        with self.h.responses([fixture.GOOD]):self.drain()
        self.assertEqual(self.h.run_data()['status'],'completed');self.assertEqual(len(self.h.requests),2)

    def test_pause_during_backoff_prevents_the_next_call_and_resume_reuses_draft(self):
        self.h.create();self.provider.save({'network_retry_delay':3})
        def wait(*args):
            self.worker.control(self.h.pid,self.h.bid,self.h.rid,'pause');return False
        self.worker.network_wait=Mock(side_effect=wait)
        with self.h.responses([http.client.IncompleteRead(b' ')]):self.drain()
        self.assertEqual(len(self.h.requests),1);self.assertEqual(self.h.run_data()['status'],'paused')
        self.provider.rewrite.assert_not_called();self.assertIsNone(self.h.job()['payload']['active_call'])

    def test_cancel_during_interrupted_call_prevents_automatic_reconnect(self):
        self.h.create()
        with self.h.responses([http.client.IncompleteRead(b' ')],lambda *_:self.worker.control(self.h.pid,self.h.bid,self.h.rid,'cancel')):self.drain()
        self.assertEqual(len(self.h.requests),1);self.assertEqual(self.h.run_data()['status'],'cancelled')
        self.assertEqual(sum(a['status']=='unknown' for a in self.h.job()['payload']['attempts']),1)

    def test_author_edit_while_waiting_blocks_retry_with_stale_text(self):
        self.h.create()
        def edit(*_):
            d=self.store.draft(self.h.pid,self.h.bid,self.h.job()['payload']['draft_id'])
            self.store.update_draft(self.h.pid,self.h.bid,d['id'],{'version':d['version'],'text':d['text']+'作者的新段落。'})
        with self.h.responses([http.client.IncompleteRead(b' ')],edit):self.drain()
        self.assertEqual(len(self.h.requests),1);self.assertEqual(self.h.job()['error']['code'],'STALE_DRAFT')

    def test_transient_http_status_retries_but_authentication_error_does_not(self):
        self.h.create()
        with self.h.responses([urllib.error.HTTPError('https://example.invalid',503,'unavailable',{},None),fixture.GOOD]):self.drain()
        self.assertEqual(self.h.run_data()['status'],'completed');self.assertEqual(len(self.h.requests),2)

    def test_authentication_error_is_reported_without_retries(self):
        self.h.create()
        with self.h.responses([urllib.error.HTTPError('https://example.invalid',401,'unauthorized',{},None)]):self.drain()
        self.assertEqual(len(self.h.requests),1);self.assertEqual(self.h.job()['error']['code'],'UPSTREAM_ERROR')

    def test_network_settings_accept_zero_and_large_values_without_a_ceiling(self):
        for value in (0,2,1000):self.assertEqual(self.provider.save({'network_retry_limit':value})['network_retry_limit'],value)
        for value in (0,0.5,10000):self.assertEqual(self.provider.save({'network_retry_delay':value})['network_retry_delay'],value)
        for value in (-1,True,1.2,'bad'):
            with self.subTest(value=value),self.assertRaises(AppError):self.provider.save({'network_retry_limit':value})
        for value in (-1,True,'bad',float('inf')):
            with self.subTest(value=value),self.assertRaises(AppError):self.provider.save({'network_retry_delay':value})

    def test_activity_exposes_reconnect_progress_without_request_content(self):
        self.h.create();observed=[]
        def inspect(n,*_):
            if n==2:observed.append(self.worker.activity(self.h.pid,self.h.bid)['runs'][0]['current_job']['network_retry'])
        with self.h.responses([http.client.IncompleteRead(b' '),fixture.GOOD],inspect):self.drain()
        self.assertEqual(observed[0],{'count':1,'limit':2,'status':'requesting','stage':'reviewing','delay_seconds':0})
        p=self.worker.list_runs(self.h.pid,self.h.bid,compact=True)[0]['jobs'][0]['payload']
        self.assertNotIn('request_hash',p['network_retry'])

    def test_saved_reservation_survives_restart_as_an_estimate_and_not_zero_cost(self):
        self.h.create()
        def crash_wait(*_):
            self.worker.control(self.h.pid,self.h.bid,self.h.rid,'pause');return False
        self.worker.network_wait=Mock(side_effect=crash_wait)
        with self.h.responses([http.client.IncompleteRead(b' ')]):self.drain()
        job=self.h.job();previous=copy.deepcopy(job['payload'])
        # Simulate a later request interrupted by process exit before recording its response.
        import json
        from novel_app.logic import dump,now
        with self.store.transaction() as db:
            p=json.loads(db.execute('SELECT payload FROM jobs WHERE id=?',(job['id'],)).fetchone()['payload'])
            p['active_call']={'stage':'reviewing','started_at':now(),'reserved_cost':.1,'allow_estimated_retry':True}
            db.execute("UPDATE jobs SET status='reviewing',payload=? WHERE id=?",(dump(p),job['id']))
        self.worker.recover();self.worker.recover();current=self.h.job()
        self.assertEqual(current['status'],'paused');self.assertEqual(current['payload']['attempts'][:-1],previous['attempts'])
        self.assertEqual(current['payload']['attempts'][-1]['usage']['cost'],.1)
        self.assertTrue(current['payload']['attempts'][-1]['usage']['cost_is_estimate'])
        self.worker.control(self.h.pid,self.h.bid,self.h.rid,'resume')
        with self.h.responses([fixture.GOOD]):self.drain()
        self.assertEqual(self.h.run_data()['status'],'completed')
