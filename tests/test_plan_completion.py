"""Scope, retained text, field isolation, current memory and real prompt plumbing."""
import copy
import unittest
from unittest.mock import Mock
import test_prose_policy as fixture
from novel_app.logic import AppError, uid
from novel_app.plan_completion import PlanningService, collect_targets, validate_completion

USAGE={'input_tokens':100,'output_tokens':100,'cost':.001}

class PlanCompletionTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.ProsePolicyTests(methodName='runTest');self.h.setUp()
        self.store,self.provider=self.h.store,self.h.provider;self.pid,self.bid=self.h.pid,self.h.bid
        self.service=PlanningService(self.store,self.provider);self.service._submit=Mock()
        self.provider.complete_planning=Mock(side_effect=lambda context,targets,*args:({'summary':'依据现有修仙剧情衔接','fills':[{'key':t['key'],'value':'2→4→2' if t['field']=='tension_curve' else '具体规划 '+t['label'],'reason':'现有人物的动机'} for t in targets]},USAGE))
        self.vol=self.snap()['state']['volumes'][0]['id']
    def tearDown(self):self.h.tearDown()
    def snap(self):return self.h.snap()
    def mutate(self,op,data):return self.store.mutate(self.pid,self.bid,self.snap()['branch']['head'],op,data)
    def start(self,**extra):
        body={'idempotency_key':uid('request'),'scope':'volume','target_id':self.vol,'expected_head':self.snap()['branch']['head'],'budget':10,**extra}
        result=self.service.start(self.pid,self.bid,body)
        if result['id']:self.service._run(self.pid,self.bid,result['id'])
        return self.service.get(self.pid,self.bid,result['id']) if result['id'] else result
    def test_auto_fills_only_empty_fields_and_never_writes_prose(self):
        v=self.snap()['state']['volumes'][0];self.mutate('volume',{**v,'opening':'作者定好的开局'})
        before=self.snap();job=self.start();after=self.snap()
        self.assertEqual(job['status'],'applied');self.assertEqual(after['state']['volumes'][0]['opening'],'作者定好的开局')
        self.assertEqual(before['state']['chapters'],after['state']['chapters']);self.assertEqual(after['state']['plan_version'],before['state']['plan_version']+1)
        self.assertEqual(self.h.worker.list_runs(self.pid,self.bid),[]);self.provider.complete_planning.assert_called_once()
    def test_single_field_reads_unsaved_form_full_memory_and_never_commits(self):
        d=self.store.create_draft(self.pid,self.bid,{'title':'第一章','text':'林舟在白塔发现铜钥匙。'})
        self.store.save_manuscript(self.pid,self.bid,d['id'],{'version':d['version'],'expected_head':d['base_commit']})
        before=self.snap();job=self.start(field='ending',form={'title':'白塔惊变','summary':'未保存的寻找铜钥匙主线','ending':'旧结尾'},auto_apply=False)
        self.assertEqual(job['status'],'completed');self.assertEqual(self.snap()['branch']['head'],before['branch']['head'])
        context,targets,*_=self.provider.complete_planning.call_args.args
        self.assertEqual(context['planning_edit']['form']['summary'],'未保存的寻找铜钥匙主线')
        self.assertIn('铜钥匙',context['all_saved_chapters'][0]['text']);self.assertEqual(len(targets),1);self.assertEqual(targets[0]['before'],'旧结尾')
        with self.assertRaises(AppError):self.service.apply(self.pid,self.bid,job['id'],job['base_head'])
    def test_new_volume_and_any_chapter_are_editable_and_sent_to_writer(self):
        self.mutate('volume',{'title':'第二卷 道争','target_chars':9000,'ending':'宗门重新立约'})
        state=self.snap()['state'];second=state['volumes'][-1];self.assertEqual(second['seq'],2)
        self.mutate('plan_batch',{'volume_id':second['id'],'count':4})
        plans=[p for p in self.snap()['state']['plans'] if p['volume_id']==second['id']];self.assertEqual(len(plans),4)
        job=self.start(scope='chapter',target_id=plans[-1]['id']);self.assertEqual(job['status'],'applied')
        context=self.store.context(self.pid,self.bid,plans[-1]['id']);self.assertEqual(context['plan']['id'],plans[-1]['id'])
        self.assertEqual(context['story_planning']['current_volume']['ending'],'宗门重新立约')
        self.assertIn('具体规划',context['plan']['goal']);self.assertEqual(len(context['story_planning']['all_chapter_plans']),len(self.snap()['state']['plans']))
    def test_new_unsaved_volume_field_is_supported_without_creating_a_record(self):
        before=self.snap();job=self.start(target_id='',field='title',form={'title':'','summary':'三大宗门争夺灵脉'},auto_apply=False)
        self.assertEqual(job['context']['planning_edit']['form']['summary'],'三大宗门争夺灵脉')
        self.assertEqual(before['state']['volumes'],self.snap()['state']['volumes'])
    def test_preview_only_can_apply_once(self):
        job=self.start(auto_apply=False);self.assertEqual(job['status'],'completed')
        result=self.service.apply(self.pid,self.bid,job['id'],job['base_head'])
        again=self.service.apply(self.pid,self.bid,job['id'],job['base_head']);self.assertTrue(again['already_applied']);self.assertEqual(result['head'],again['head'])
    def test_concurrent_changes_keep_result_without_overwrite(self):
        original=self.provider.complete_planning.side_effect
        def changed(*args):
            result=original(*args);v=self.snap()['state']['volumes'][0];self.mutate('volume',{**v,'opening':'作者的新开局'});return result
        self.provider.complete_planning.side_effect=changed
        job=self.start();self.assertEqual(job['status'],'needs_review');self.assertEqual(self.snap()['state']['volumes'][0]['opening'],'作者的新开局');self.assertTrue(job['output'])
    def test_idempotent_request_calls_once_even_after_auto_application(self):
        body={'idempotency_key':uid('request'),'scope':'volume','target_id':self.vol,'expected_head':self.snap()['branch']['head'],'budget':10}
        start=self.service.start(self.pid,self.bid,body);self.service._run(self.pid,self.bid,start['id'])
        again=self.service.start(self.pid,self.bid,body);self.assertEqual(again['id'],start['id']);self.assertTrue(again['reused']);self.provider.complete_planning.assert_called_once()
    def test_nothing_to_fill_makes_no_paid_call(self):
        self.start(scope='book');self.provider.complete_planning.reset_mock()
        job=self.start(scope='book');self.assertEqual(job['status'],'no_changes');self.provider.complete_planning.assert_not_called()
    def test_invalid_response_cannot_partially_modify_planning(self):
        before=self.snap();self.provider.complete_planning.side_effect=lambda *args:({'summary':'bad','fills':[{'key':'wrong','value':'changed'}]},USAGE)
        job=self.start();self.assertEqual(job['status'],'failed');self.assertEqual(self.snap()['state'],before['state'])
    def test_missing_duplicate_extra_and_placeholder_results_rejected(self):
        targets=[{'key':'a'},{'key':'b'}]
        for fills in ([],[{'key':'a','value':'ok'}]*2,[{'key':'a','value':'待补充'},{'key':'b','value':'ok'}],[{'key':'a','value':'ok'},{'key':'b','value':'ok'},{'key':'c','value':'ok'}]):
            with self.assertRaises(AppError):validate_completion({'summary':'ok','fills':fills},targets)
    def test_wrong_branch_and_arbitrary_fields_are_rejected(self):
        with self.assertRaises(AppError):self.start(target_id='other-project-volume')
        with self.assertRaises(AppError):self.start(field='api_key',form={},auto_apply=False)
        job=self.start(auto_apply=False);other=self.store.fork(self.pid,self.bid,self.snap()['branch']['head'],'另一分支')
        with self.assertRaises(AppError):self.service.get(self.pid,other['branch_id'],job['id'])
    def test_recovery_never_repeats_paid_call(self):
        task=self.service.start(self.pid,self.bid,{'idempotency_key':uid('request'),'scope':'book','expected_head':self.snap()['branch']['head'],'budget':10})
        self.service.recover();self.service._run(self.pid,self.bid,task['id']);self.provider.complete_planning.assert_not_called()
    def test_real_provider_payload_has_chosen_field_and_user_token_limit(self):
        self.provider.save({'planning_max_output_tokens':123456})
        prepared=self.service.prepare(self.pid,self.bid,{'scope':'volume','target_id':self.vol,'field':'ending','form':{'summary':'修仙主线'},'expected_head':self.snap()['branch']['head']})
        output={'summary':'ok','fills':[{'key':prepared['targets'][0]['key'],'value':'结束宗门之争'}]}
        actual=self.provider.__class__.complete_planning.__get__(self.provider)
        self.h.invoke(lambda:actual(prepared['context'],prepared['targets'],'保留修仙主线',prepared['output_tokens_limit']),[output])
        import json
        request=self.h.requests[-1];payload=json.loads(request['messages'][1]['content'])
        self.assertEqual(request['max_tokens'],123456);self.assertEqual(payload['context']['planning_edit']['form']['summary'],'修仙主线')
        self.assertEqual(payload['author_instruction'],'保留修仙主线');self.assertEqual(len(payload['fill_targets']),1)

    def test_saved_cross_volume_plans_reach_actual_writing_payload(self):
        self.mutate('volume',{'title':'第二卷','summary':'跨卷追查铜钥匙','target_chars':3000})
        second=self.snap()['state']['volumes'][-1]['id']
        self.mutate('plan_batch',{'volume_id':second,'count':2})
        plan=self.snap()['state']['plans'][-1];self.mutate('plan',{**plan,'goal':'找到持钥匙的证人','next_hook':'前往渡口'})
        context=self.store.context(self.pid,self.bid,plan['id'])
        self.h.invoke(lambda:self.provider.generate(context,None),[fixture.CHAPTER])
        import json
        payload=json.loads(self.h.requests[-1]['messages'][1]['content'])
        self.assertEqual(payload['context']['story_planning']['current_chapter_plan']['id'],plan['id'])
        self.assertEqual(payload['context']['story_planning']['current_volume']['summary'],'跨卷追查铜钥匙')
        self.assertEqual(payload['context']['story_planning']['current_chapter_plan']['next_hook'],'前往渡口')
        self.assertNotIn('all_chapter_plans',payload['context']['story_planning'])

    def test_single_field_memory_uses_current_branch_revisions_only(self):
        d=self.store.create_draft(self.pid,self.bid,{'title':'第一章','text':'旧分支的线索。'})
        saved=self.store.save_manuscript(self.pid,self.bid,d['id'],{'version':d['version'],'expected_head':d['base_commit']})
        fork=self.store.fork(self.pid,self.bid,self.snap()['branch']['head'],'保留旧线索')
        d=self.store.create_draft(self.pid,self.bid,{'chapter_id':d['chapter_id']})
        d=self.store.update_draft(self.pid,self.bid,d['id'],{'version':d['version'],'text':'主分支更新后的线索。'})
        self.store.save_manuscript(self.pid,self.bid,d['id'],{'version':d['version'],'expected_head':d['base_commit']})
        context=self.service.prepare(self.pid,self.bid,{'scope':'book','field':'ending','form':{},'expected_head':self.snap()['branch']['head']})['context']
        self.assertEqual(context['all_saved_chapters'][0]['text'],'主分支更新后的线索。')
        self.assertNotEqual(context['all_saved_chapters'][0]['revision_id'],saved['revision_id'])

    def test_no_duplicate_volume_order_or_wrong_volume_chapter_batch(self):
        before=self.snap()['state']
        with self.assertRaises(AppError):self.mutate('volume',{'title':'重复序号','seq':1,'target_chars':1000})
        with self.assertRaises(AppError):self.mutate('plan_batch',{'volume_id':'foreign','count':3})
        self.assertEqual(self.snap()['state'],before)
