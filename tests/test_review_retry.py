from quality_fixtures import checked_report, fake_repair
from planning_fixtures import fake_plan, complete_plan
"""Known quote failures retry only review, preserving prose and paid checkpoints."""
import copy,json,tempfile,unittest,urllib.error
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import Mock,patch
from novel_app.store import Store
from novel_app.provider import Provider
from novel_app.jobs import Worker
from novel_app.logic import AppError,uid

ROOT=Path(__file__).resolve().parents[1]
TEXT='她把信折好，放进衣袋。山路尽头传来脚步声，她扶稳药篓，停在门旁等着。'*5
GOOD={'passed':True,'summary':'场景连贯，人物行动清楚。','layers':{key:{'passed':True,'summary':'本层通过。'} for key in ('language','narrative','continuity')},'issues':[],'changes':[]}
BAD_ISSUE={'passed':False,'summary':'有一处要核对','issues':[{'severity':'review','category':'language','quote':'正文里没有的改写句子。','explanation':'需要检查表达。'}],'changes':[]}
BAD_CHANGE={**GOOD,'changes':[{'kind':'world','quote':'原文中不存在的变化。','text':'她抵达山门','entity_id':'','property':'location','value':'山门','known_by':[]}]}
USAGE={'engine':'api','model':'test-model','input_tokens':100,'output_tokens':100,'cost':.001}

class ReviewRetryTests(unittest.TestCase):
    def setUp(self):
        cache=ROOT/'.cache/tests';cache.mkdir(parents=True,exist_ok=True);self.tmp=tempfile.TemporaryDirectory(dir=cache)
        self.store=Store(Path(self.tmp.name));self.provider=Provider(Path(self.tmp.name));self.worker=Worker(self.store,self.provider)
        self.provider.save({'base_url':'https://example.invalid/v1','model':'test-model','api_key':'fake','input_price':1,'output_price':1,'max_output_tokens':1000,'network_retry_limit':0,'network_retry_delay':0})
        self.provider.plan_next=Mock(side_effect=fake_plan)
        p=self.store.create_project({'title':'山门','volume_count':1,'chapter_target':100,'target_chars':1000});self.pid,self.bid=p['project_id'],p['branch_id']
        self.provider.generate=Mock(return_value=({'title':'山路','text':TEXT,'changes':[]},copy.deepcopy(USAGE)))
        self.provider.rewrite=Mock(return_value=({'title':'山路','text':TEXT+'她推开院门。','changes':[]},copy.deepcopy(USAGE)))
        self.provider.repair=Mock(side_effect=fake_repair)
        self.requests=[]
    def tearDown(self):self.tmp.cleanup()
    def snap(self):return self.store.snapshot(self.pid,self.bid)
    def create(self,**extra):
        data={'idempotency_key':uid('req'),'expected_head':self.snap()['branch']['head'],'engine':'api','mode':'automatic','max_chapters':1,'budget':10,'use_dice':False};data.update(extra)
        self.rid=self.worker.create_run(self.pid,self.bid,data)['run_id'];return self.rid
    def run_data(self):return next(r for r in self.worker.list_runs(self.pid,self.bid) if r['id']==self.rid)
    def job(self):return self.run_data()['jobs'][0]
    def drain(self):
        for _ in range(10):
            if not self.worker.tick():break
    @contextmanager
    def responses(self,reports,on_call=None):
        iterator=iter(reports)
        def opened(request,**kwargs):
            body=json.loads(request.data);self.requests.append(body)
            if on_call:on_call(len(self.requests),body)
            report=next(iterator)
            if callable(report):report=report(json.loads(body['messages'][1]['content']))
            report=checked_report(json.loads(body['messages'][1]['content']),report)
            if isinstance(report,BaseException):raise report
            content=report if isinstance(report,str) else json.dumps(report,ensure_ascii=False)
            raw={'id':'response-'+str(len(self.requests)),'choices':[{'finish_reason':'stop','message':{'content':content}}],'usage':{'prompt_tokens':100,'completion_tokens':100}}
            class Response:
                def __enter__(self):return self
                def __exit__(self,*args):pass
                def read(self,_):return json.dumps(raw,ensure_ascii=False).encode()
            return Response()
        with patch('urllib.request.build_opener') as opener:
            opener.return_value.open.side_effect=opened;yield
    def sent_data(self,index):return json.loads(self.requests[index]['messages'][1]['content'])

    def test_issue_quote_retry_preserves_text_and_continues_automatic_save(self):
        self.create()
        with self.responses([BAD_ISSUE,GOOD]):self.drain()
        self.assertEqual(self.run_data()['status'],'completed',self.job()['error'])
        self.assertEqual(len(self.requests),2);self.provider.generate.assert_called_once();self.provider.rewrite.assert_not_called()
        self.assertEqual(self.sent_data(0)['chapter']['text'],TEXT);self.assertEqual(self.sent_data(1)['chapter']['text'],TEXT)
        self.assertEqual(self.sent_data(1)['review_retry_feedback']['previous_error']['kind'],'issue_quote')
        revision=self.snap()['state']['chapters'][0]['revision_id'];self.assertEqual(self.store.revision(self.pid,self.bid,revision)['text'],TEXT)
        p=self.job()['payload'];self.assertEqual(p['review_retry']['count'],1);self.assertEqual(p['review_retry']['status'],'succeeded');self.assertEqual(p.get('quality_round',0),0)
        self.assertEqual(len(p['attempts']),4);self.assertEqual(len(p['review_failures']),1);self.assertAlmostEqual(p['usage']['cost'],.0014)

    def test_state_change_quote_failure_retries_the_review(self):
        self.create()
        with self.responses([BAD_CHANGE,GOOD]):self.drain()
        self.assertEqual(self.run_data()['status'],'completed')
        feedback=self.sent_data(1)['review_retry_feedback']['previous_error']
        self.assertEqual(feedback['kind'],'change_quote');self.assertEqual(feedback['path'],'changes[0].quote')
        self.provider.rewrite.assert_not_called()

    def test_json_syntax_failure_retries_review_without_rewriting_chapter(self):
        self.create()
        with self.responses(['{"passed":',GOOD]):self.drain()
        self.assertEqual(self.run_data()['status'],'completed')
        self.assertEqual(len(self.requests),2);self.provider.rewrite.assert_not_called()
        self.assertEqual(self.sent_data(1)['chapter']['text'],TEXT)
        self.assertEqual(self.sent_data(1)['review_retry_feedback']['previous_error']['kind'],'json_syntax')
        self.assertEqual(len(self.job()['payload']['attempts']),4)

    def test_local_review_format_repair_does_not_add_a_paid_call(self):
        self.create()
        raw=json.dumps(GOOD,ensure_ascii=False,separators=(',',':')).replace('}},"issues"',',"},"issues"')
        with self.responses([raw]):self.drain()
        self.assertEqual(self.run_data()['status'],'completed');self.assertEqual(len(self.requests),1)
        attempts=self.job()['payload']['attempts'];self.assertEqual(len(attempts),3)
        self.assertEqual(attempts[-1]['usage']['format_repairs'][0]['kind'],'review_layer_boundary')
        self.provider.rewrite.assert_not_called()

    def test_inconsistent_negative_conclusion_retries_only_the_review(self):
        inconsistent=copy.deepcopy(GOOD);inconsistent['passed']=False;inconsistent['layers']['continuity']['passed']=False
        self.create()
        with self.responses([inconsistent,GOOD]):self.drain()
        self.assertEqual(self.run_data()['status'],'completed');self.assertEqual(len(self.requests),2)
        self.provider.generate.assert_called_once();self.provider.rewrite.assert_not_called()
        self.assertEqual(self.sent_data(0)['chapter']['text'],TEXT);self.assertEqual(self.sent_data(1)['chapter']['text'],TEXT)
        feedback=self.sent_data(1)['review_retry_feedback']
        self.assertEqual(feedback['previous_error']['kind'],'review_conclusion');self.assertIn('不要为凑齐',feedback['instruction'])
        self.assertEqual(len(self.job()['payload']['attempts']),4);self.assertAlmostEqual(self.job()['payload']['usage']['cost'],.0014)

    def check_conclusion_retry_limit(self,limit):
        inconsistent=copy.deepcopy(GOOD);inconsistent['passed']=False
        self.provider.save({'review_retry_limit':limit});self.create()
        with self.responses([inconsistent]*(limit+1)):self.worker.tick()
        self.assertEqual(len(self.requests),limit+1);self.assertEqual(self.run_data()['status'],'paused')
        self.assertEqual(self.job()['error']['code'],'REVIEW_RETRY_EXHAUSTED');self.assertIn('结论',self.job()['error']['message'])
        self.assertEqual(self.store.draft(self.pid,self.bid,self.job()['payload']['draft_id'])['text'],TEXT)
        self.provider.rewrite.assert_not_called()

    def test_conclusion_retry_exhaustion_preserves_the_original_draft(self):
        self.check_conclusion_retry_limit(1)

    def test_conclusion_retry_can_be_disabled(self):
        self.check_conclusion_retry_limit(0)

    def test_cancel_during_conclusion_failure_stops_retries(self):
        inconsistent=copy.deepcopy(GOOD);inconsistent['passed']=False;self.create()
        with self.responses([inconsistent],lambda *_:self.worker.control(self.pid,self.bid,self.rid,'cancel')):self.worker.tick()
        self.assertEqual(len(self.requests),1);self.assertEqual(self.run_data()['status'],'cancelled')
        self.assertEqual(self.store.draft(self.pid,self.bid,self.job()['payload']['draft_id'])['text'],TEXT)
        self.provider.rewrite.assert_not_called()

    def test_corrected_report_drives_rewrite_and_continues_requested_batch(self):
        must_fix=copy.deepcopy(GOOD);must_fix['passed']=False
        must_fix['issues']=[{'severity':'must_fix','category':'logic','quote':'她把信折好','explanation':'信在本章前后被重复收起，请统一动作。'}]
        self.create(max_chapters=2,auto_plan=True)
        with self.responses([must_fix,GOOD,GOOD]):self.drain()
        self.assertEqual(self.run_data()['status'],'completed');self.assertEqual(len(self.requests),3)
        self.assertEqual([c['seq'] for c in self.snap()['state']['chapters']],[1,2])
        self.assertEqual(self.provider.generate.call_count,2);self.provider.repair.assert_called_once()
        feedback=self.provider.repair.call_args.args[3]
        self.assertTrue(any('信在本章前后' in i['explanation'] for i in feedback['issues']))
        first=self.run_data()['jobs'][0]['payload']
        self.assertEqual(first['quality_round'],1);self.assertFalse(first.get('review_failures'))
        original=next(x for x in first['quality_history'] if x['stage']=='reviewing')
        self.assertFalse(original['output']['layers']['continuity']['passed'])
        self.assertEqual(original['usage']['review_consistency_adjustments'][0]['path'],'layers.continuity.passed')

    def test_json_retry_exhaustion_and_pause_keep_original_draft(self):
        self.provider.save({'review_retry_limit':1});self.create()
        with self.responses(['{"passed":']*2):self.worker.tick()
        self.assertEqual(len(self.requests),2);self.assertEqual(self.job()['error']['code'],'REVIEW_RETRY_EXHAUSTED')
        self.assertIn('格式',self.job()['error']['message']);self.assertEqual(self.run_data()['status'],'paused')
        self.assertEqual(self.store.draft(self.pid,self.bid,self.job()['payload']['draft_id'])['text'],TEXT)

    def test_cancel_during_invalid_json_stops_retries(self):
        self.create()
        with self.responses(['{"passed":'],lambda *_:self.worker.control(self.pid,self.bid,self.rid,'cancel')):self.worker.tick()
        self.assertEqual(len(self.requests),1);self.assertEqual(self.run_data()['status'],'cancelled')
        self.assertEqual(len(self.job()['payload']['review_failures']),1);self.provider.rewrite.assert_not_called()

    def test_limit_pauses_after_three_attempts_and_counts_all_fees_once(self):
        self.create()
        with self.responses([BAD_CHANGE]*3):self.drain()
        j=self.job();self.assertEqual(j['error']['code'],'REVIEW_RETRY_EXHAUSTED');self.assertEqual(self.run_data()['status'],'paused')
        self.assertEqual(len(self.requests),3);self.assertEqual(len(j['payload']['attempts']),5);self.assertEqual(len(j['payload']['review_failures']),3)
        self.assertAlmostEqual(j['payload']['usage']['cost'],.0016);self.assertEqual(j['payload']['review_retry']['count'],2)
        self.assertEqual(self.snap()['counts']['chapters'],0);self.assertEqual(self.store.draft(self.pid,self.bid,j['payload']['draft_id'])['text'],TEXT)
        self.provider.generate.assert_called_once();self.provider.rewrite.assert_not_called()

    def test_zero_limit_disables_automatic_retry(self):
        self.provider.save({'review_retry_limit':0});self.create()
        with self.responses([BAD_ISSUE]):self.worker.tick()
        self.assertEqual(len(self.requests),1);self.assertEqual(self.job()['error']['code'],'REVIEW_RETRY_EXHAUSTED');self.assertEqual(self.job()['payload']['review_retry']['count'],0)

    def test_manual_resume_after_exhaustion_reuses_the_original_draft(self):
        self.provider.save({'review_retry_limit':1});self.create()
        with self.responses([BAD_CHANGE,BAD_CHANGE]):self.worker.tick()
        did=self.job()['payload']['draft_id'];self.worker.control(self.pid,self.bid,self.rid,'resume')
        with self.responses([GOOD]):self.drain()
        self.assertEqual(self.run_data()['status'],'completed');self.assertEqual(self.job()['payload']['draft_id'],did);self.provider.generate.assert_called_once()
        self.assertEqual(len(self.job()['payload']['attempts']),5);self.assertTrue(self.sent_data(2).get('review_retry_feedback'))

    def test_every_retry_checks_original_budget_and_resume_keeps_feedback(self):
        self.provider.estimate=Mock(side_effect=lambda *a,**k:.002 if k.get('task')=='model_review' else .001)
        self.create(budget=.003)
        with self.responses([BAD_ISSUE]):self.worker.tick()
        self.assertEqual(len(self.requests),1);self.assertEqual(self.job()['error']['code'],'BUDGET_LIMIT_REACHED')
        self.worker.control(self.pid,self.bid,self.rid,'resume',budget=10)
        with self.responses([GOOD]):self.drain()
        self.assertEqual(self.run_data()['status'],'completed');self.assertTrue(self.sent_data(1).get('review_retry_feedback'));self.provider.generate.assert_called_once()

    def test_timeout_after_a_known_quote_failure_requires_result_check(self):
        self.create()
        with self.responses([BAD_CHANGE,urllib.error.URLError('interrupted')]):self.drain()
        self.assertEqual(len(self.requests),2);self.assertEqual(self.job()['status'],'result_unknown');self.assertEqual(self.job()['error']['code'],'UPSTREAM_RESULT_UNKNOWN')
        self.assertEqual(len(self.job()['payload']['attempts']),4);self.assertIsNone(self.job()['payload']['usage']['cost']);self.provider.rewrite.assert_not_called()

    def test_unrelated_response_format_error_is_not_mislabeled_as_quote_failure(self):
        self.create()
        with self.responses([{**GOOD,'issues':[{'severity':'invalid','quote':'她把信折好','explanation':'说明'}]},GOOD]):self.drain()
        self.assertEqual(self.run_data()['status'],'completed');self.assertEqual(len(self.requests),2)
        failure=self.job()['payload']['review_failures'][0]['error']
        self.assertEqual(failure['kind'],'review_schema');self.assertIn('字段格式',failure['message'])
        self.assertEqual(len(self.job()['payload']['attempts']),4)
        self.assertEqual(self.sent_data(0)['chapter'],self.sent_data(1)['chapter'])
        self.provider.rewrite.assert_not_called();self.provider.repair.assert_not_called()

    def test_pause_during_review_stops_before_retry(self):
        self.create()
        with self.responses([BAD_ISSUE],lambda *_:self.worker.control(self.pid,self.bid,self.rid,'pause')):self.worker.tick()
        self.assertEqual(len(self.requests),1);self.assertEqual(self.run_data()['status'],'paused');self.assertEqual(self.job()['status'],'paused');self.assertEqual(self.job()['payload']['review_retry']['count'],0)
        self.assertEqual(len(self.job()['payload']['review_failures']),1)

    def test_deletion_during_review_preserves_paid_result_without_resurrection(self):
        self.create()
        with self.responses([BAD_CHANGE],lambda *_:self.worker.delete_run(self.pid,self.bid,self.rid)):self.worker.tick()
        self.assertEqual(len(self.requests),1);self.assertEqual(self.worker.list_runs(self.pid,self.bid),[]);self.assertEqual(self.snap()['counts']['chapters'],0)
        with self.store.connect() as db:
            p=json.loads(db.execute('SELECT payload FROM jobs WHERE run_id=?',(self.rid,)).fetchone()['payload']);self.assertEqual(len(p['review_failures']),1);self.assertIsNone(p['active_call'])

    def test_text_edit_after_invalid_review_prevents_another_call_on_stale_prose(self):
        self.create()
        def edit(*args):
            d=self.store.draft(self.pid,self.bid,self.job()['payload']['draft_id']);self.store.update_draft(self.pid,self.bid,d['id'],{'version':d['version'],'text':TEXT+'作者刚改的段落。'})
        with self.responses([BAD_ISSUE],edit):self.worker.tick()
        self.assertEqual(len(self.requests),1);self.assertEqual(self.job()['error']['code'],'STALE_DRAFT');self.assertTrue(self.store.draft(self.pid,self.bid,self.job()['payload']['draft_id'])['text'].endswith('作者刚改的段落。'))

    def test_paid_successful_retry_is_reused_if_applying_report_is_interrupted(self):
        self.create()
        with self.responses([BAD_ISSUE,GOOD]),patch.object(self.store,'save_model_review',side_effect=AppError('TEST_STOP','中断报告应用',409)):self.worker.tick()
        self.assertEqual(len(self.requests),2);self.assertEqual(len(self.job()['payload']['quality_history']),1)
        self.worker.control(self.pid,self.bid,self.rid,'resume')
        with self.responses([]):self.drain()
        self.assertEqual(self.run_data()['status'],'completed');self.assertEqual(len(self.requests),2);self.assertEqual(len(self.job()['payload']['attempts']),4)

    def test_quote_retries_are_separate_from_chapter_rewrite_rounds(self):
        needs_rewrite={'passed':False,'summary':'再补一个动作','layers':{key:{'passed':key!='language','summary':'本层结论。'} for key in ('language','narrative','continuity')},'issues':[{'severity':'must_fix','category':'language','quote':'她把信折好','explanation':'需要推进选择'}],'changes':[]}
        self.create()
        with self.responses([BAD_CHANGE,needs_rewrite,BAD_ISSUE,GOOD]):self.drain()
        self.assertEqual(self.run_data()['status'],'completed');self.provider.repair.assert_called_once()
        p=self.job()['payload'];self.assertEqual(p['quality_round'],1);self.assertEqual(len(p['review_failures']),2);self.assertNotEqual(p['review_failures'][0]['input_hash'],p['review_failures'][1]['input_hash'])
        self.assertEqual(self.sent_data(0)['chapter']['text'],self.sent_data(1)['chapter']['text']);self.assertEqual(self.sent_data(2)['chapter']['text'],self.sent_data(3)['chapter']['text'])

    def test_missing_item_verification_retries_review_without_repairing_again(self):
        bad=copy.deepcopy(GOOD);bad['passed']=False;bad['layers']['language']['passed']=False
        bad['issues']=[{'severity':'must_fix','category':'language','quote':'她把信折好','explanation':'核对动作。'}]
        self.create()
        # A raw response deliberately bypasses the fixture's item-check helper.
        with self.responses([bad,json.dumps(GOOD,ensure_ascii=False),GOOD]):self.drain()
        self.assertEqual(self.run_data()['status'],'completed')
        self.provider.repair.assert_called_once();self.provider.rewrite.assert_not_called()
        self.assertEqual(self.job()['payload']['review_failures'][0]['error']['kind'],'repair_check')
        self.assertEqual(self.sent_data(1)['chapter']['text'],self.sent_data(2)['chapter']['text'])

    def test_retry_uses_the_saved_review_token_limit_without_a_new_ceiling(self):
        self.provider.save({'review_max_output_tokens':47111});self.create()
        with self.responses([BAD_CHANGE,GOOD]):self.drain()
        self.assertEqual([r['max_tokens'] for r in self.requests],[47111,47111])

    def test_activity_and_compact_list_show_retry_without_raw_failure_response(self):
        self.create();observed=[]
        def inspect(n,*args):
            if n==2:observed.append(self.worker.activity(self.pid,self.bid)['runs'][0]['current_job']['review_retry'])
        with self.responses([BAD_CHANGE,GOOD],inspect):self.worker.tick()
        self.assertEqual(observed[0],{'count':1,'limit':2,'status':'retrying','reason_kind':'change_quote'})
        compact=self.worker.list_runs(self.pid,self.bid,compact=True)[0]['jobs'][0]['payload'];self.assertIn('review_retry',compact);self.assertNotIn('review_failures',compact)

    def test_retry_count_setting_accepts_zero_and_large_integer_without_changing_tokens(self):
        for value in (0,1,1234):
            p=self.provider.save({'review_retry_limit':value});self.assertEqual(p['review_retry_limit'],value);self.assertEqual(p['max_output_tokens'],1000)
        for value in (-1,True,1.2,'bad'):
            with self.subTest(value=value),self.assertRaises(AppError) as e:self.provider.save({'review_retry_limit':value})
            self.assertEqual(e.exception.code,'INVALID_REVIEW_RETRY_LIMIT');self.assertEqual(self.provider.config()['review_retry_limit'],1234)

    def test_successful_retry_continues_the_next_chapter_of_the_same_batch(self):
        self.provider.plan_next=Mock(side_effect=lambda c,i:(complete_plan({'title':'山路%s'%i['chapter_seq'],'goal':'接续前章','pov':c['plan']['pov'],'world_start':i['start_day'],'world_end':i['start_day']+1,'scenes':[{'title':'出发','purpose':'赶路','setting':'山门','participants':[]}]}),copy.deepcopy(USAGE)))
        self.create(max_chapters=2,auto_plan=True)
        with self.responses([BAD_CHANGE,GOOD,GOOD]):self.drain()
        self.assertEqual(self.run_data()['status'],'completed');self.assertEqual([c['seq'] for c in self.snap()['state']['chapters']],[1,2]);self.assertEqual(self.provider.generate.call_count,2)
        self.assertEqual(self.run_data()['jobs'][0]['payload']['review_retry']['count'],1);self.assertEqual(self.run_data()['jobs'][1]['payload']['review_retry']['count'],0)

