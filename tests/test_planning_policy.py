"""Author planning instructions survive storage and reach every planner once."""
import copy
import json
import unittest
from pathlib import Path
import test_prose_policy as fixture
from novel_app.logic import AppError, dump, uid
from novel_app.provider import Provider, PLAN_PROMPT, PLAN_COMPLETION_PROMPT
from novel_app.planning_policy import DEFAULT_PLANNING_PROMPT
from novel_app.emotion_policy import emotion_guidance
from novel_app.editorial_prompts import language_guidance
from planning_fixtures import fake_plan

CUSTOM = '规划要求：每卷围绕一个人物的艰难选择展开。\n让人物随剧情登场，伏笔分阶段兑现。'


class PlanningPolicyTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.ProsePolicyTests(methodName='runTest');self.h.setUp()
        self.store,self.provider,self.worker=self.h.store,self.h.provider,self.h.worker
        self.pid,self.bid=self.h.pid,self.h.bid
    def tearDown(self):self.h.tearDown()
    def save(self,prompt=CUSTOM,enabled=True):
        return self.store.mutate(self.pid,self.bid,self.h.snap()['branch']['head'],'planning_policy',{'prompt':prompt,'enabled':enabled})

    def test_defaults_are_read_only_and_saved_policy_changes_only_planning_requirements(self):
        before=self.h.snap();self.assertFalse(before['planning_policy']['configured'])
        self.assertEqual(before['planning_policy']['prompt'],DEFAULT_PLANNING_PROMPT)
        self.assertNotIn('planning_prompt',before['state']['contract'])
        self.assertEqual(self.h.snap()['branch']['head'],before['branch']['head'])
        self.save();after=self.h.snap()
        self.assertEqual(after['planning_policy']['prompt'],CUSTOM);self.assertTrue(after['planning_policy']['configured'])
        self.assertEqual(after['state']['plan_version'],before['state']['plan_version']+1)
        for key in ('chapters','plans','volumes','characters','style_version'):
            self.assertEqual(after['state'][key],before['state'][key],key)
        self.assertEqual(after['prose_policy'],before['prose_policy'])
        self.assertTrue(self.save()['unchanged']);self.assertEqual(self.h.snap()['branch']['head'],after['branch']['head'])
        self.assertTrue(any(m['type']=='planning_policy' for m in self.h.context()['manifest']))

    def test_policy_is_scoped_versioned_and_round_trips_in_full_export(self):
        self.save();head=self.h.snap()['branch']['head']
        fork=self.store.fork(self.pid,self.bid,head,'另一条线');self.save('主线的新规划要求')
        self.assertEqual(self.h.snap(fork['branch_id'])['planning_policy']['prompt'],CUSTOM)
        self.assertEqual(self.h.snap()['planning_policy']['prompt'],'主线的新规划要求')
        other=self.store.create_project({'title':'另一本书'})
        self.assertEqual(self.store.snapshot(other['project_id'],other['branch_id'])['planning_policy']['prompt'],DEFAULT_PLANNING_PROMPT)
        package=json.loads(Path(self.store.export(self.pid,self.bid)['path']).read_text())
        imported=self.store.import_package(package)
        self.assertEqual(self.store.snapshot(imported['project_id'],imported['branch_id'])['planning_policy'],self.h.snap()['planning_policy'])
        with self.assertRaises(AppError) as caught:
            self.store.mutate(self.pid,self.bid,head,'planning_policy',{'prompt':'旧页面覆盖'})
        self.assertEqual(caught.exception.code,'STALE_HEAD')

    def test_invalid_values_do_not_change_state_and_initial_configuration_is_preserved(self):
        before=self.h.snap()['branch']['head']
        for data in ({'prompt':None},{'prompt':[]},{'enabled':'yes'},{'enabled':1}):
            with self.subTest(data=data),self.assertRaises(AppError):
                self.store.mutate(self.pid,self.bid,before,'planning_policy',data)
        self.assertEqual(self.h.snap()['branch']['head'],before)
        project=self.store.create_project({'title':'自定义规划','planning_prompt':CUSTOM,'planning_prompt_enabled':False})
        policy=self.store.snapshot(project['project_id'],project['branch_id'])['planning_policy']
        self.assertEqual(policy['prompt'],CUSTOM);self.assertFalse(policy['enabled'])

    def test_disabled_and_empty_prompts_are_not_sent_including_nested_workspace(self):
        self.h.save(prompt='',enabled=False)
        for prompt,enabled in [(CUSTOM,True),(CUSTOM,False),('',True)]:
            with self.subTest(prompt=prompt,enabled=enabled):
                self.save(prompt,enabled);context=self.h.context();context['workspace']=copy.deepcopy(self.h.snap()['state'])
                original=copy.deepcopy(context)
                expected=1 if prompt and enabled else 0
                self.assertEqual(self.provider.system_prompt(context,'planning').count(CUSTOM),expected)
                self.assertEqual(self.provider.planning_completion_prompt(context).count(CUSTOM),expected)
                if not expected:
                    self.assertEqual(self.provider.system_prompt(context,'planning'),PLAN_PROMPT+language_guidance(context,'planning')+emotion_guidance(context,'planning'))
                    self.assertEqual(self.provider.planning_completion_prompt(context),PLAN_COMPLETION_PROMPT+language_guidance(context,'planning')+emotion_guidance(context,'planning'))
                for task in ('planning','writing','rewriting','model_review','style_learning'):
                    wire=self.provider.prompt_context(context,task)
                    self.assertNotIn('planning_prompt',dump(wire));self.assertNotIn(CUSTOM,dump(wire))
                    if task!='planning':self.assertNotIn(CUSTOM,self.provider.system_prompt(context,task))
                self.assertEqual(context,original)
        self.save(DEFAULT_PLANNING_PROMPT);self.assertTrue(self.h.snap()['planning_policy']['using_default'])

    def test_long_prompt_is_budgeted_and_sent_once_without_truncation(self):
        prompt=CUSTOM*2500;self.save(prompt);context=self.h.context();context['workspace']=copy.deepcopy(self.h.snap()['state'])
        instruction={'volume_progress':{},'volume_ending':False,'start_day':0}
        output,_=fake_plan(context,instruction)
        self.provider.plan_next=Provider.plan_next.__get__(self.provider)
        estimate=self.provider.estimate({'context':context,'next_chapter':instruction},task='planning')
        self.h.invoke(lambda:self.provider.plan_next(context,instruction),[output])
        request=self.h.requests[-1]
        self.assertEqual(request['messages'][0]['content'].count(prompt),1)
        self.assertNotIn(CUSTOM,request['messages'][1]['content'])
        self.save(prompt,False);disabled=self.h.context();disabled['workspace']=copy.deepcopy(self.h.snap()['state'])
        self.assertGreater(estimate,self.provider.estimate({'context':disabled,'next_chapter':instruction},task='planning'))

    def test_batch_writing_uses_saved_prompt_in_each_chapter_plan_only(self):
        self.save();self.provider.plan_next=Provider.plan_next.__get__(self.provider)
        self.worker.create_run(self.pid,self.bid,{'idempotency_key':uid('run'),'expected_head':self.h.snap()['branch']['head'],'engine':'api','mode':'automatic','max_chapters':2,'budget':10,'use_dice':False})
        def response(data):
            if 'next_chapter' in data:return fake_plan(data['context'],data['next_chapter'])[0]
            if 'chapter' in data:return fixture.GOOD
            return fixture.CHAPTER
        self.h.invoke(lambda:[self.worker.tick() for _ in range(6)],[response]*12)
        self.assertEqual(self.h.snap()['counts']['chapters'],2,self.worker.list_runs(self.pid,self.bid)[0]['jobs'][-1].get('error'))
        planning=[]
        for r in self.h.requests:
            data=json.loads(r['messages'][1]['content'])
            if 'next_chapter' in data:
                planning.append(data);self.assertEqual(r['messages'][0]['content'].count(CUSTOM),1)
            else:self.assertNotIn(CUSTOM,r['messages'][0]['content'])
            self.assertNotIn(CUSTOM,r['messages'][1]['content'])
        self.assertEqual(len(planning),2);self.assertEqual(planning[1]['context']['memory_selection']['available_chapters'],1)

    def test_single_field_completion_sends_policy_and_keeps_author_form(self):
        import test_plan_completion as completion_fixture
        h=completion_fixture.PlanCompletionTests(methodName='runTest');h.setUp()
        try:
            h.mutate('planning_policy',{'prompt':CUSTOM,'enabled':True})
            output=h.provider.complete_planning.side_effect
            h.provider.complete_planning=Provider.complete_planning.__get__(h.provider)
            response=lambda data:output(data['context'],data['fill_targets'],data['author_instruction'])[0]
            job=h.h.invoke(lambda:h.start(field='ending',form={'title':'卷名','summary':'保留手工构思','ending':''},auto_apply=False),[response])
            self.assertEqual(job['status'],'completed',job.get('error'))
            request=h.h.requests[0];self.assertEqual(request['messages'][0]['content'].count(CUSTOM),1)
            data=json.loads(request['messages'][1]['content']);self.assertNotIn(CUSTOM,dump(data))
            self.assertEqual(data['context']['planning_edit']['form']['summary'],'保留手工构思')
        finally:h.tearDown()

    def test_whole_work_stages_send_policy_once_and_keep_frozen_settings(self):
        import test_story_workspace as story_fixture
        h=story_fixture.StoryWorkspaceTests(methodName='runTest');h.setUp()
        try:
            h.mutate('planning_policy',{'prompt':CUSTOM,'enabled':True})
            h.provider.complete_planning=Provider.complete_planning.__get__(h.provider)
            response=lambda data:h.output(data['context'],data['fill_targets'],data['author_instruction'])[0]
            job=h.h.invoke(lambda:h.start(chapters_per_volume=1,auto_apply=False),[response]*40)
            self.assertEqual(job['status'],'completed',job.get('error'));self.assertGreater(len(h.h.requests),1)
            for request in h.h.requests:
                self.assertEqual(request['messages'][0]['content'].count(CUSTOM),1)
                self.assertNotIn(CUSTOM,request['messages'][1]['content'])
            self.assertEqual(job['working_state']['contract']['planning_prompt'],CUSTOM)
        finally:h.tearDown()
