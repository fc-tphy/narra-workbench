"""Invalid patch recovery retries the same edit, never a whole chapter generation."""
import copy
import json
import unittest
from contextlib import contextmanager
from unittest.mock import Mock, patch

import test_auto_quality as fixture
from novel_app.logic import AppError, dump
from novel_app.provider import Provider


class RepairRetryTests(unittest.TestCase):
    def setUp(self):
        self.h = fixture.AutoQualityTests(methodName='runTest'); self.h.setUp()
        self.store,self.worker,self.provider = self.h.store,self.h.worker,self.h.provider
        self.pid,self.bid = self.h.pid,self.h.bid
        self.provider.repair = lambda *args,**kw:Provider.repair(self.provider,*args,**kw)
        self.calls=[]

    def tearDown(self):self.h.tearDown()

    @staticmethod
    def output(data, valid):
        return {'edits':[{'issue_ids':[t['issue_id'] for t in data['repair_targets']],
                         'before':fixture.BAD if valid else '原文中不存在的句子。', 'after':fixture.FIXED, 'explanation':'修改器物动作。'}]}

    @contextmanager
    def responses(self, values, on_call=None, usage=None):
        items=iter(values)
        def opened(request,**kwargs):
            data=json.loads(json.loads(request.data)['messages'][1]['content']);self.calls.append(data)
            value=next(items)
            content=value if isinstance(value,str) else dump(self.output(data,value))
            response={'id':'repair-response-'+str(len(self.calls)),'choices':[{'finish_reason':'stop','message':{'content':content}}],
                      'usage':usage if usage is not None else {'prompt_tokens':100,'completion_tokens':50}}
            if on_call:on_call(data,response)
            class Response:
                def __enter__(self):return self
                def __exit__(self,*a):pass
                def read(self,*a):return dump(response).encode()
            return Response()
        with patch('urllib.request.build_opener') as opener:
            opener.return_value.open.side_effect=opened;yield

    def draft(self):return self.store.draft(self.pid,self.bid,self.h.job()['payload']['draft_id'])

    def test_rejected_patch_retries_then_reviews_and_saves_same_chapter(self):
        with self.responses([False,True]):job=self.h.start()
        self.assertEqual(job['status'],'completed',job['error']);self.assertEqual(len(self.calls),2)
        self.assertEqual(self.calls[0]['source_chapter'],self.calls[1]['source_chapter'])
        self.assertEqual(self.calls[0]['repair_targets'],self.calls[1]['repair_targets'])
        self.assertEqual(self.calls[1]['feedback']['repair_retry_feedback']['code'],'INVALID_REPAIR_EDIT')
        self.assertEqual(job['payload']['repair_retry']['count'],1);self.assertEqual(job['payload']['repair_retry']['status'],'succeeded')
        self.assertEqual(job['payload']['automatic_quality_rounds']['repairs'],1)
        self.assertEqual(self.draft()['text'],fixture.TEXT.replace(fixture.BAD,fixture.FIXED))
        self.h.provider.generate.assert_called_once();self.h.provider.rewrite.assert_not_called()
        receipts=[a for a in job['payload']['attempts'] if a['usage'].get('provider_response_id','').startswith('repair-response')]
        self.assertEqual([r['status'] for r in receipts],['failed','succeeded'])
        self.assertEqual(self.h.h.snap()['counts']['chapters'],1)

    def test_invalid_json_is_corrected_in_same_edit_task(self):
        with self.responses(['{"edits":',True]):job=self.h.start()
        self.assertEqual(job['status'],'completed');self.assertEqual(len(self.calls),2)
        self.assertEqual(self.calls[1]['feedback']['repair_retry_feedback']['code'],'INVALID_MODEL_OUTPUT')

    def test_batch_continues_next_chapter_after_each_local_retry(self):
        with self.responses([False,True,False,True]):
            self.h.start(max_chapters=2)
            for _ in range(4):
                if not self.worker.tick():break
        run=next(r for r in self.worker.list_runs(self.pid,self.bid) if r['id']==self.h.rid)
        self.assertEqual(run['status'],'completed')
        self.assertEqual([j['status'] for j in run['jobs']],['completed','completed'])
        self.assertEqual(self.provider.generate.call_count,2);self.assertEqual(len(self.calls),4)
        self.assertEqual(self.h.h.snap()['counts']['chapters'],2)
        self.assertEqual(self.h.h.snap()['memory_status']['chapters'],2)
        self.assertEqual([j['payload']['repair_retry']['count'] for j in run['jobs']],[1,1])

    def test_zero_disables_retry_and_preserves_source(self):
        self.provider.save({'repair_retry_limit':0})
        with self.responses([False]):job=self.h.start()
        self.assertEqual(job['error']['code'],'REPAIR_RETRY_EXHAUSTED');self.assertEqual(len(self.calls),1)
        self.assertEqual(self.draft()['text'],fixture.TEXT);self.assertIn('设为 0',job['error']['message'])

    def test_limit_exhaustion_has_no_duplicate_usage_and_resumes_same_step(self):
        self.provider.save({'repair_retry_limit':1})
        with self.responses([False,False]):job=self.h.start()
        self.assertEqual(job['error']['code'],'REPAIR_RETRY_EXHAUSTED');self.assertEqual(len(self.calls),2)
        self.assertEqual(self.draft()['text'],fixture.TEXT)
        self.worker.control(self.pid,self.bid,self.h.rid,'resume')
        with self.responses([True]):self.worker.tick()
        result=self.h.job();self.assertEqual(result['status'],'completed',result['error'])
        self.assertEqual(result['payload']['draft_id'],job['payload']['draft_id']);self.provider.generate.assert_called_once()
        self.assertEqual(len([a for a in result['payload']['attempts'] if a['usage'].get('provider_response_id','').startswith('repair-response')]),3)

    def test_cancel_during_failed_result_stops_before_next_paid_attempt(self):
        def cancel(*a):self.worker.control(self.pid,self.bid,self.h.rid,'cancel')
        with self.responses([False],cancel):job=self.h.start()
        self.assertEqual(job['status'],'cancelled');self.assertEqual(len(self.calls),1);self.assertEqual(self.draft()['text'],fixture.TEXT)

    def test_manual_edit_during_response_prevents_retry_against_old_text(self):
        def edit(*a):
            d=self.draft();self.store.update_draft(self.pid,self.bid,d['id'],{'version':d['version'],'text':d['text']+'作者新增。'})
        with self.responses([False],edit):job=self.h.start()
        self.assertEqual(job['error']['code'],'STALE_DRAFT');self.assertEqual(len(self.calls),1)
        self.assertTrue(self.draft()['text'].endswith('作者新增。'))

    def test_unknown_cost_stops_retry_without_losing_rejected_result(self):
        with self.responses([False],usage={}):job=self.h.start()
        self.assertEqual(job['error']['code'],'UNKNOWN_COST');self.assertEqual(len(self.calls),1)
        self.assertTrue(job['payload']['failed_output']);self.assertEqual(self.draft()['text'],fixture.TEXT)

    def test_budget_is_checked_for_each_retry(self):
        original=self.worker._budget_check;repairs=[]
        def budget(run,config,payload,system=None,task='writing'):
            if task=='rewriting':
                repairs.append(1)
                if len(repairs)>1:raise AppError('BUDGET_LIMIT_REACHED','测试预算不足',409)
            return original(run,config,payload,system,task)
        self.worker._budget_check=budget
        with self.responses([False]):job=self.h.start()
        self.assertEqual(job['error']['code'],'BUDGET_LIMIT_REACHED');self.assertEqual(len(self.calls),1)
        self.assertEqual(self.draft()['text'],fixture.TEXT)
        self.worker._budget_check=original
        self.worker.control(self.pid,self.bid,self.h.rid,'resume')
        with self.responses([True]):self.worker.tick()
        self.assertEqual(self.h.job()['status'],'completed',self.h.job()['error'])

    def test_free_recovery_for_automatic_jobs_including_legacy_checkpoint(self):
        for legacy in (False,True):
            with self.subTest(legacy=legacy):
                if legacy:self.tearDown();self.setUp()
                def fail(context,draw,chapter,feedback,minimum):
                    output=self.output({'repair_targets':feedback['repair_targets']},True)
                    response={'id':'paid-valid-edit','choices':[{'finish_reason':'stop','message':{'content':dump(output)}}]}
                    raise AppError('INVALID_REPAIR_EDIT','旧定位校验拒绝。',502,details={'response':response,
                        'usage':{**fixture.USAGE,'task':'rewriting','provider_response_id':'paid-valid-edit'}})
                self.provider.repair=Mock(side_effect=fail);job=self.h.start()
                self.assertEqual(job['status'],'failed');before=len(job['payload']['attempts'])
                if legacy:self.worker.save_payload(job['id'],{'failed_repair':None})
                self.provider.repair=Mock(side_effect=AssertionError('Do not request the paid patch again'))
                self.worker.control(self.pid,self.bid,self.h.rid,'resume');self.worker.tick();result=self.h.job()
                self.assertEqual(result['status'],'completed',result['error'])
                self.assertEqual(result['payload']['recovered_repair']['response_id'],'paid-valid-edit')
                self.assertEqual(len(result['payload']['attempts']),before+1) # Only the final review is new.
                self.provider.generate.assert_called_once();self.provider.repair.assert_not_called()

    def test_automatic_recovery_rejects_manually_changed_version(self):
        self.provider.save({'repair_retry_limit':0})
        with self.responses([False]):job=self.h.start()
        d=self.draft();self.store.update_draft(self.pid,self.bid,d['id'],{'version':d['version'],'text':d['text']+'新的正文。'})
        self.worker.control(self.pid,self.bid,self.h.rid,'resume');self.worker.tick()
        self.assertEqual(self.h.job()['error']['code'],'STALE_DRAFT');self.assertEqual(len(self.calls),1)

    def test_repair_retry_setting_is_configurable_without_fixed_ceiling(self):
        self.assertEqual(self.provider.config('rewriting')['repair_retry_limit'],3)
        self.provider.save({'repair_retry_limit':1000});self.assertEqual(self.provider.public()['repair_retry_limit'],1000)
        for invalid in (-1,True,1.5,'many'):
            with self.subTest(invalid=invalid),self.assertRaises(AppError):self.provider.save({'repair_retry_limit':invalid})
