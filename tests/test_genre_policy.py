"""Genre focus reaches existing workflows without changing their scope or prose."""
import copy
import json
import unittest
from unittest.mock import patch

import test_prose_policy as fixture
from novel_app.genre_policy import GENRE_PROMPT, TASK_GUIDANCE
from novel_app.provider import Provider
from novel_app.logic import uid
from planning_fixtures import fake_plan


class GenrePolicyTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.ProsePolicyTests(methodName='runTest');self.h.setUp()
        self.provider,self.store,self.worker=self.h.provider,self.h.store,self.h.worker

    def tearDown(self):self.h.tearDown()

    def test_all_generation_routes_keep_author_genre_and_receive_one_role_specific_policy(self):
        before=self.h.snap()['branch']['head']
        for genre in ('修仙','宫斗','悬疑','爱情','非战斗的种田日常'):
            context=self.h.context()
            context['contract'].update(genre=genre,audience=genre+'读者',
                anti_ai_prompt='作者自己的语言要求',planning_prompt='作者自己的规划要求',
                anti_ai_enabled=False,planning_prompt_enabled=False)
            original=copy.deepcopy(context)
            instruction={'start_day':0,'volume_progress':{},'volume_ending':False}
            calls=[('planning',lambda:Provider.plan_next(self.provider,context,instruction)),
                   ('planning',lambda:self.provider.complete_planning(context,[])),
                   ('writing',lambda:self.provider.generate(context,None)),
                   ('rewriting',lambda:self.provider.rewrite(context,None,fixture.CHAPTER,'展开原有场景',100)),
                   ('rewriting',lambda:self.provider.repair(context,None,fixture.CHAPTER,{'repair_targets':[]},100)),
                   ('model_review',lambda:self.provider.review(context,fixture.CHAPTER,100))]
            with patch.object(self.provider,'_request',return_value=({},{})) as request:
                for role,call in calls:
                    with self.subTest(genre=genre,role=role):
                        call();system,data=request.call_args.args[:2]
                        self.assertEqual(system.count(GENRE_PROMPT),1)
                        self.assertIn(TASK_GUIDANCE[role],system)
                        self.assertEqual(data['context']['contract']['genre'],genre)
                        self.assertEqual(data['context']['contract']['audience'],genre+'读者')
                        self.assertNotIn('作者自己的规划要求',system)
                        self.assertNotIn('作者自己的语言要求',system)
                        self.assertNotIn(GENRE_PROMPT,json.dumps(data,ensure_ascii=False))
                structural=copy.deepcopy(context);structural['structural_revision']={'instruction':'作者批准重构'}
                self.provider.rewrite(structural,None,fixture.CHAPTER,'依新规划重构',100)
                system,data=request.call_args.args[:2]
                self.assertEqual(system.count(GENRE_PROMPT),1)
                self.assertIn(TASK_GUIDANCE['rewriting'],system)
                self.assertEqual(data['source_chapter']['text'],fixture.CHAPTER['text'])
            self.assertEqual(context,original)
        self.assertEqual(self.h.snap()['branch']['head'],before)

    def test_full_idea_uses_genre_policy_without_turning_field_generation_into_a_full_plan(self):
        preferences={'genre':'宫斗','audience':'宫斗读者','volume_count':1,'title':'内廷'}
        with patch.object(self.provider,'_request',return_value=({},{})) as request:
            self.provider.ideate(preferences,'all','seed')
            system,data=request.call_args.args[:2]
            self.assertEqual(system.count(GENRE_PROMPT),1)
            self.assertIn(TASK_GUIDANCE['planning'],system)
            self.assertEqual(data['preferences'],preferences)
            for field in ('title','genre','theme','conflict'):
                self.provider.ideate(preferences,field,'seed')
                system,data=request.call_args.args[:2]
                self.assertNotIn(GENRE_PROMPT,system)
                self.assertEqual(data['field'],field)
                self.assertEqual(data['constraints']['generation_fields'],[field])
        self.assertNotIn(GENRE_PROMPT,self.provider.system_prompt(self.h.context(),'style_learning'))

    def test_existing_batch_workflow_reads_genre_rules_at_planning_writing_and_review(self):
        self.provider.plan_next=Provider.plan_next.__get__(self.provider)
        self.worker.create_run(self.h.pid,self.h.bid,{'idempotency_key':uid('run'),
            'expected_head':self.h.snap()['branch']['head'],'engine':'api','mode':'automatic',
            'max_chapters':2,'budget':10,'use_dice':False})
        def response(data):
            if 'next_chapter' in data:return fake_plan(data['context'],data['next_chapter'])[0]
            if 'chapter' in data:return fixture.GOOD
            return fixture.CHAPTER
        self.h.invoke(lambda:[self.worker.tick() for _ in range(6)],[response]*12)
        self.assertEqual(self.h.snap()['counts']['chapters'],2)
        roles=[]
        for request in self.h.requests:
            system=request['messages'][0]['content'];data=json.loads(request['messages'][1]['content'])
            role='planning' if 'next_chapter' in data else 'model_review' if 'chapter' in data else 'writing'
            roles.append(role)
            self.assertEqual(system.count(GENRE_PROMPT),1)
            self.assertIn(TASK_GUIDANCE[role],system)
        self.assertEqual(roles,['planning','writing','model_review']*2)

    def test_scene_omission_is_reported_separately_from_language_without_mutating_manuscript(self):
        text='双方交手，片刻后他胜了。回去以后，他依次清点器具，登记每一笔开支。'
        draft=self.store.create_draft(self.h.pid,self.h.bid,{'title':'交锋','text':text,'target_chars':1})
        head=self.h.snap()['branch']['head']
        for severity,passed in (('must_fix',False),('review',True)):
            report=copy.deepcopy(fixture.GOOD)
            report['passed']=passed;report['layers']['narrative']['passed']=passed
            report['issues']=[{'category':'structure','severity':severity,'rule_ids':[],
                'quote':'双方交手，片刻后他胜了。','reference_quote':'',
                'explanation':'本章明确安排的斗法缺少影响胜负的关键过程。' if not passed else '本段长期缺少核心事件，需要作者确认重构范围。',
                'suggested_text':''}]
            result,_=self.h.invoke(lambda:self.provider.review(self.h.context(),draft,1),[report])
            review_prompt = self.h.requests[-1]['messages'][0]['content']
            self.assertIn(GENRE_PROMPT, review_prompt)
            self.assertIn(TASK_GUIDANCE['model_review'], review_prompt)
            self.assertEqual(result['passed'],passed)
            self.assertTrue(result['layers']['language']['passed'])
            self.assertEqual(result['issues'][0]['severity'],severity)
            self.assertEqual(self.store.draft(self.h.pid,self.h.bid,draft['id'])['text'],text)
            self.assertEqual(self.h.snap()['branch']['head'],head)
        self.assertEqual(self.worker.list_runs(self.h.pid,self.h.bid),[])
