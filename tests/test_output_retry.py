"""Generation JSON recovery, accounting and same-chapter automatic retries."""
import json
import unittest
from contextlib import contextmanager
from unittest.mock import Mock, patch

import test_auto_quality as fixture
from planning_fixtures import fake_plan
from novel_app.logic import AppError, dump, digest
from novel_app.provider import Provider


class OutputRetryTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.AutoQualityTests(methodName='runTest');self.h.setUp()
        self.store,self.worker,self.provider=self.h.store,self.h.worker,self.h.provider
        self.pid,self.bid=self.h.pid,self.h.bid
        self.provider.generate=lambda *args,**kw:Provider.generate(self.provider,*args,**kw)
        self.output={'title':'验伤','text':fixture.TEXT.replace(fixture.BAD,fixture.FIXED),'changes':[]}
        self.calls=[]

    def tearDown(self):self.h.tearDown()

    @contextmanager
    def responses(self, values, on_call=None, usage=None):
        items=iter(values)
        def opened(request,**kwargs):
            data=json.loads(json.loads(request.data)['messages'][1]['content']);self.calls.append(data)
            value=next(items);value=value(data) if callable(value) else value
            content=value if isinstance(value,str) else dump(value)
            response={'id':'output-response-'+str(len(self.calls)),
                      'choices':[{'finish_reason':'stop','message':{'content':content}}],
                      'usage':usage if usage is not None else {'prompt_tokens':100,'completion_tokens':50}}
            if on_call:on_call(data,response)
            class Response:
                def __enter__(self):return self
                def __exit__(self,*a):pass
                def read(self,*a):return dump(response).encode()
            return Response()
        with patch('urllib.request.build_opener') as opener:
            opener.return_value.open.side_effect=opened;yield

    def receipts(self, job):
        return [a for a in job['payload']['attempts'] if a['usage'].get('provider_response_id','').startswith('output-response')]

    def test_real_multiline_response_saves_without_second_writing_call(self):
        body=self.output['text']+'\n\n保留第二段。\r\n\t末行。'
        output={**self.output,'text':body}
        raw=dump(output).replace('\\n','\n').replace('\\r','\r').replace('\\t','\t')
        with self.responses([raw]):job=self.h.start()
        self.assertEqual(job['status'],'completed',job['error']);self.assertEqual(len(self.calls),1)
        d=self.store.draft(self.pid,self.bid,job['payload']['draft_id'])
        self.assertEqual(d['text'],body);self.assertTrue(self.receipts(job)[0]['usage']['format_repairs'])

    def test_bad_json_and_schema_retry_with_error_then_batch_continues(self):
        with self.responses(['{"title":',{'title':'缺正文'},self.output,self.output]):
            self.h.start(max_chapters=2)
            for _ in range(4):
                if not self.worker.tick():break
        run=next(r for r in self.worker.list_runs(self.pid,self.bid) if r['id']==self.h.rid)
        self.assertEqual(run['status'],'completed',run['jobs'][0]['error'])
        self.assertEqual(self.h.h.snap()['counts']['chapters'],2)
        self.assertEqual(self.calls[0]['context'],self.calls[1]['context'])
        self.assertEqual(self.calls[0]['locked_draw'],self.calls[2]['locked_draw'])
        self.assertEqual(self.calls[1]['output_retry_feedback']['error']['kind'],'json_syntax')
        self.assertEqual([a['status'] for a in self.receipts(run['jobs'][0])],['failed','failed','succeeded'])
        self.assertEqual(run['jobs'][0]['payload']['output_retry']['count'],2)
        self.assertIsNone(run['jobs'][0]['payload']['failed_generation'])

    def test_planning_format_retries_before_writing(self):
        self.provider.plan_next=lambda *args,**kw:Provider.plan_next(self.provider,*args,**kw)
        def plan(data):return fake_plan(data['context'],data['next_chapter'])[0]
        with self.responses(['{"title":',plan,self.output]):job=self.h.start()
        self.assertEqual(job['status'],'completed',job['error']);self.assertEqual(len(self.calls),3)
        self.assertEqual(self.calls[0]['next_chapter'],self.calls[1]['next_chapter'])
        self.assertTrue(job['payload']['generated_plan']);self.assertEqual(len(self.receipts(job)),3)

    def test_conflicting_character_name_retries_plan_before_writing_or_merging(self):
        self.store.mutate(self.pid, self.bid, self.h.h.snap()['branch']['head'], 'character',
            {'id': 'existing_tang', 'name': '唐绮', 'role': '成年筑基修士，经营器坊', 'location': '三洞山'})
        self.provider.plan_next=lambda *args,**kw:Provider.plan_next(self.provider,*args,**kw)
        def plan(name):
            def output(data):
                result = fake_plan(data['context'], data['next_chapter'])[0]
                result['pov'] = 'existing_tang'
                result['new_characters'] = [{'id': 'new_merchant', 'name': name,
                    'role': '成年炼气女修，经营器料铺', 'location': '云岭边城',
                    'entrance_reason': '登门为自己的店铺购买材料'}]
                result['scenes'][0]['participants'].append('new_merchant')
                return result
            return output
        with self.responses([plan('唐绮'), plan('沈明月'), self.output]):
            job = self.h.start()
        self.assertEqual(job['status'], 'completed', job['error'])
        self.assertEqual(len(self.calls), 3)
        self.assertIn('已有同名人物', self.calls[1]['output_retry_feedback']['error']['message'])
        people = self.h.h.snap()['state']['characters']
        old = next(p for p in people if p['id'] == 'existing_tang')
        self.assertEqual(old['role'], '成年筑基修士，经营器坊')
        self.assertEqual(old['location'], '三洞山')
        self.assertEqual(sum(p['name'] == '唐绮' for p in people), 1)
        self.assertEqual(sum(p['name'] == '沈明月' for p in people), 1)
        self.assertEqual([a['status'] for a in self.receipts(job)], ['failed', 'succeeded', 'succeeded'])

    def test_full_rewrite_retries_without_repeating_initial_generation(self):
        self.provider.rewrite=lambda *args,**kw:Provider.rewrite(self.provider,*args,**kw)
        with self.responses([{**self.output,'text':fixture.FIXED},'{"text":',self.output]):job=self.h.start()
        self.assertEqual(job['status'],'completed',job['error']);self.assertEqual(len(self.calls),3)
        self.assertEqual(self.calls[1]['source_chapter'],self.calls[2]['source_chapter'])
        self.assertIn('output_retry_feedback',self.calls[2])
        self.assertEqual(job['payload']['automatic_quality_rounds']['expansions'],1)

    def test_zero_disables_and_exhausted_task_resumes_same_chapter(self):
        self.provider.save({'output_retry_limit':0})
        with self.responses(['{"text":']):job=self.h.start()
        self.assertEqual(job['error']['code'],'OUTPUT_RETRY_EXHAUSTED');self.assertNotIn('draft_id',job['payload'])
        self.assertIn('设为 0',job['error']['message']);self.assertEqual(len(self.calls),1)
        self.provider.save({'output_retry_limit':1})
        self.worker.control(self.pid,self.bid,self.h.rid,'resume')
        with self.responses([self.output]):self.worker.tick()
        result=self.h.job();self.assertEqual(result['status'],'completed',result['error'])
        self.assertEqual(result['payload']['selected_plan_id'],job['payload']['selected_plan_id'])
        self.assertEqual(len(self.receipts(result)),2);self.assertEqual(self.h.h.snap()['counts']['chapters'],1)

    def test_retry_limit_is_finite_and_does_not_double_count_failures(self):
        self.provider.save({'output_retry_limit':1})
        with self.responses(['{"text":','{"text":']):job=self.h.start()
        self.assertEqual(job['error']['code'],'OUTPUT_RETRY_EXHAUSTED')
        self.assertEqual(len(self.receipts(job)),2);self.assertEqual(job['payload']['output_retry']['count'],1)
        self.assertEqual(len(job['payload']['output_failures']),2)

    def test_cancel_after_failed_response_prevents_retry(self):
        with self.responses(['{"text":'],lambda *a:self.worker.control(self.pid,self.bid,self.h.rid,'cancel')):job=self.h.start()
        self.assertEqual(job['status'],'cancelled');self.assertEqual(len(self.calls),1)
        self.assertTrue(job['payload']['failed_output']);self.assertFalse(self.h.h.snap()['state']['chapters'])

    def test_head_change_prevents_retry_against_old_context(self):
        def update(*a):self.h.h.save(prompt='作者新增的写作要求。')
        with self.responses(['{"text":'],update):job=self.h.start()
        self.assertEqual(job['error']['code'],'STALE_HEAD');self.assertEqual(len(self.calls),1)
        self.assertTrue(job['payload']['failed_output'])

    def test_each_retry_checks_budget_and_resume_keeps_checkpoint(self):
        original=self.worker._budget_check;checks=[]
        def budget(run,config,payload,system=None,task='writing'):
            if task=='writing':
                checks.append(1)
                if len(checks)>1:raise AppError('BUDGET_LIMIT_REACHED','测试预算不足',409)
            return original(run,config,payload,system,task)
        self.worker._budget_check=budget
        with self.responses(['{"text":']):job=self.h.start()
        self.assertEqual(job['error']['code'],'BUDGET_LIMIT_REACHED');self.assertEqual(len(self.calls),1)
        self.worker._budget_check=original;self.worker.control(self.pid,self.bid,self.h.rid,'resume')
        with self.responses([self.output]):self.worker.tick()
        self.assertEqual(self.h.job()['status'],'completed',self.h.job()['error'])
        self.assertEqual(len(self.receipts(self.h.job())),2)

    def test_unknown_cost_prevents_additional_paid_calls(self):
        with self.responses(['{"text":'],usage={}):job=self.h.start()
        self.assertEqual(job['error']['code'],'UNKNOWN_COST');self.assertEqual(len(self.calls),1)
        self.assertTrue(job['payload']['failed_output'])

    def legacy_failure(self):
        def failed(context,draw):
            response={'id':'legacy-paid-body','choices':[{'finish_reason':'stop','message':{'content':dump(self.output).replace('\\n','\n')}}]}
            usage={**fixture.USAGE,**self.provider.identity(self.provider.config('writing')),
                   'task':'writing','provider_response_id':response['id']}
            raise AppError('INVALID_MODEL_OUTPUT','旧版拒绝换行。',502,details={'response':response,'usage':usage})
        self.provider.generate=Mock(side_effect=failed);return self.h.start()

    def test_legacy_paid_body_recovers_without_extra_generation_or_usage(self):
        job=self.legacy_failure();self.assertEqual(job['status'],'failed');before=len(job['payload']['attempts'])
        self.provider.generate=Mock(side_effect=AssertionError('Paid writing must not repeat'))
        self.worker.control(self.pid,self.bid,self.h.rid,'resume');self.worker.tick();result=self.h.job()
        self.assertEqual(result['status'],'completed',result['error']);self.provider.generate.assert_not_called()
        self.assertEqual(result['payload']['recovered_output']['response_id'],'legacy-paid-body')
        self.assertEqual(len(result['payload']['attempts']),before+1) # Only the following review.
        self.assertEqual(result['payload']['output'],self.output)

    def test_legacy_recovery_rejects_changed_prompt_and_preserves_raw_response(self):
        job=self.legacy_failure();raw_hash=digest(job['payload']['failed_output'])
        original=self.provider.system_prompt
        self.provider.system_prompt=lambda *a,**kw:original(*a,**kw)+'\nChanged prompt'
        self.provider.generate=Mock(side_effect=AssertionError('Do not replace old paid result'))
        self.worker.control(self.pid,self.bid,self.h.rid,'resume');self.worker.tick();result=self.h.job()
        self.assertEqual(result['error']['code'],'OUTPUT_RESPONSE_MISMATCH');self.provider.generate.assert_not_called()
        self.assertEqual(digest(result['payload']['failed_output']),raw_hash)

    def test_configurable_limit_has_no_fixed_ceiling(self):
        self.assertEqual(self.provider.config('writing')['output_retry_limit'],3)
        self.provider.save({'output_retry_limit':1000});self.assertEqual(self.provider.public()['output_retry_limit'],1000)
        for invalid in (-1,True,1.5,'many'):
            with self.subTest(invalid=invalid),self.assertRaises(AppError):self.provider.save({'output_retry_limit':invalid})

    def test_activity_and_compact_listing_expose_retry_without_raw_outputs(self):
        seen=[]
        def observe(*a):
            if len(self.calls)==2:
                current=next(r for r in self.worker.activity(self.pid,self.bid)['runs'] if r['id']==self.h.rid)['current_job']
                seen.append(current['output_retry'])
                compact=next(r for r in self.worker.list_runs(self.pid,self.bid,compact=True) if r['id']==self.h.rid)['jobs'][0]['payload']
                for key in ('failed_output','output_failures','output_history','quality_history'):self.assertNotIn(key,compact)
                self.assertNotIn('feedback',compact['output_retry'])
        with self.responses(['{"text":',self.output],observe):job=self.h.start()
        self.assertEqual(job['status'],'completed',job['error'])
        self.assertEqual(seen,[{'stage':'writing','count':1,'limit':3,'status':'retrying'}])

    def test_success_checkpoint_survives_interruption_before_draft_creation(self):
        with self.responses([self.output]),patch.object(self.store,'create_draft',side_effect=AppError('TEST_STOP','中断草稿保存',409)):
            job=self.h.start()
        self.assertEqual(len(self.receipts(job)),1);self.assertTrue(job['payload']['output'])
        self.worker.control(self.pid,self.bid,self.h.rid,'resume')
        with self.responses([]):self.worker.tick()
        self.assertEqual(self.h.job()['status'],'completed',self.h.job()['error'])
        self.assertEqual(len(self.calls),1);self.assertEqual(len(self.receipts(self.h.job())),1)

    def test_restart_after_recorded_bad_response_does_not_invent_unknown_usage(self):
        with self.responses(['{"text":'],lambda *a:self.worker.stop.set()):job=self.h.start()
        self.assertTrue(job['payload']['failed_generation']);before=len(job['payload']['attempts'])
        self.worker.stop.clear();self.worker.recover();job=self.h.job()
        self.assertEqual(job['status'],'paused');self.assertEqual(len(job['payload']['attempts']),before)
        self.worker.control(self.pid,self.bid,self.h.rid,'resume')
        with self.responses([self.output]):self.worker.tick()
        self.assertEqual(self.h.job()['status'],'completed',self.h.job()['error'])
        self.assertEqual(len(self.receipts(self.h.job())),2)
