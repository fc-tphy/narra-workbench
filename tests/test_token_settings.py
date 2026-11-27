"""User-controlled token settings must reach every provider request unchanged."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from novel_app.provider import Provider, OUTPUT_SETTINGS, IDEA_FIELD_PROMPT, IDEA_PROMPT, idea_prompt
from novel_app.planning_policy import DEFAULT_PLANNING_PROMPT
from novel_app.prose import DEFAULT_PROSE_PROMPT
from novel_app.emotion_policy import DEFAULT_EMOTION_PROMPT
from novel_app.editorial_prompts import DEFAULT_LANGUAGE_PROMPT
from novel_app.ideas import IdeaService
from novel_app.samples import SampleService
from novel_app.store import Store
from novel_app.jobs import Worker
from novel_app.logic import AppError

ROOT=Path(__file__).resolve().parents[1]
CACHE=ROOT/'.cache'/'tests'
CACHE.mkdir(parents=True,exist_ok=True)
TEXT='她把信折好，放进外套内袋。'
CHAPTER={'title':'雨港','text':TEXT,'changes':[]}
REVIEW={'passed':True,'summary':'审核完成。','layers':{key:{'passed':True,'summary':'本层通过。'} for key in ('language','narrative','continuity')},'issues':[],'changes':[]}
IDEA={'title':'雨港','genre':'悬疑','theme':'守信','conflict':'渡船失踪','audience':'长篇读者','pov':'第三人称限知','style':'具体克制','characters':[{'name':'小雨'}],'volumes':[{'title':'渡口','event_title':'末班渡船','cause':'潮水上涨'}]}
PROFILE={'summary':'用动作表现犹疑','techniques':[{'name':'动作','description':'情绪落在动作上','application':'写细小动作','quote':'她把信折好'}],'writing_notes':'把情绪写进行动','review_points':['动作是否具体']}


class TokenSettingsTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=CACHE)
        self.root=Path(self.tmp.name)
        self.store=Store(self.root)
        self.provider=Provider(self.root)
        self.provider.save({'base_url':'https://example.invalid/v1','model':'test-model','api_key':'fake-key','input_price':1,'output_price':1,'max_output_tokens':64000})

    def tearDown(self):
        self.tmp.cleanup()

    def invoke(self, call, output, finish='stop', reasoning=0):
        captured=[]
        response={'id':'test-response','choices':[{'finish_reason':finish,'message':{'content':json.dumps(output,ensure_ascii=False)}}],'usage':{'prompt_tokens':12,'completion_tokens':25,'completion_tokens_details':{'reasoning_tokens':reasoning}}}
        class Response:
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def read(self,_):return json.dumps(response,ensure_ascii=False).encode()
        def opened(request,**kwargs):
            captured.append(json.loads(request.data))
            return Response()
        with patch('urllib.request.build_opener') as opener:
            opener.return_value.open.side_effect=opened
            result=call()
        return captured[0],result

    def calls(self):
        return [
            ('planning',lambda:self.provider.plan_next({}, {'start_day':0,'volume_progress':{},'volume_ending':False}),{'title':'雨港','goal':'查清渡船去向','pov':'','world_start':0,'world_end':1,'scenes':[{'title':'码头','purpose':'寻找渡船','setting':'码头','participants':[]}]}),
            ('writing',lambda:self.provider.generate({},None),CHAPTER),
            ('rewriting',lambda:self.provider.rewrite({},None,CHAPTER,'补足场景',100),CHAPTER),
            ('model_review',lambda:self.provider.review({},CHAPTER,10),REVIEW),
            ('book_idea',lambda:self.provider.ideate({'volume_count':1},'all','seed'),IDEA),
            ('book_field',lambda:self.provider.ideate({},'title','seed'),{'title':'雨港'}),
            ('book_field',lambda:self.provider.ideate({},'genre','seed'),{'genre':'悬疑'}),
            ('style_learning',lambda:self.provider.analyze_sample([{'text':TEXT}],'language'),PROFILE),
        ]

    def test_global_value_above_old_ceiling_is_preserved(self):
        config=self.provider.save({'max_output_tokens':1000000})
        self.assertEqual(config['max_output_tokens'],1000000)
        self.assertEqual(self.provider.config()['max_output_tokens'],1000000)
        self.assertNotIn('api_key',config)

    def test_every_task_uses_global_without_hidden_caps(self):
        for task,call,output in self.calls():
            with self.subTest(task=task):
                body,(_,usage)=self.invoke(call,output)
                self.assertEqual(body['max_tokens'],64000)
                self.assertEqual(usage['requested_max_tokens'],64000)

    def test_independent_task_settings_can_exceed_global_default(self):
        settings={'max_output_tokens':1000}
        limits={}
        for i,(task,(key,_)) in enumerate(OUTPUT_SETTINGS.items()):
            settings[key]=70001+i
            limits[task]=settings[key]
        self.provider.save(settings)
        for task,call,output in self.calls():
            with self.subTest(task=task):
                body,_=self.invoke(call,output)
                self.assertEqual(body['max_tokens'],limits[task])

    def test_independent_task_settings_can_be_lower_than_global(self):
        self.provider.save({'field_max_output_tokens':128})
        body,_=self.invoke(lambda:self.provider.ideate({},'title','seed'),{'title':'雨港'})
        self.assertEqual(body['max_tokens'],128)

    def test_blank_task_settings_follow_updated_global(self):
        values={key:'123456' for key,_ in OUTPUT_SETTINGS.values()}
        self.provider.save(values)
        self.provider.save({**{key:'' for key,_ in OUTPUT_SETTINGS.values()},'max_output_tokens':'131072'})
        for task in OUTPUT_SETTINGS:
            with self.subTest(task=task):self.assertEqual(self.provider.output_limit(task),131072)

    def test_positive_small_integer_is_not_raised_to_500(self):
        self.provider.save({'max_output_tokens':1})
        body,_=self.invoke(lambda:self.provider.ideate({},'title','seed'),{'title':'雨'})
        self.assertEqual(body['max_tokens'],1)

    def test_invalid_limits_are_rejected_without_changing_saved_settings(self):
        for bad in (0,-1,1.5,True,'1.5','abc',''):
            with self.subTest(value=bad):
                with self.assertRaises(AppError) as caught:self.provider.save({'max_output_tokens':bad})
                self.assertEqual(caught.exception.code,'INVALID_TOKEN_LIMIT')
                self.assertEqual(self.provider.config()['max_output_tokens'],64000)

    def test_invalid_task_limit_is_rejected_without_writing(self):
        with self.assertRaises(AppError):self.provider.save({'review_max_output_tokens':-1})
        self.assertNotIn('review_max_output_tokens',self.provider.config())

    def test_budget_estimate_uses_task_value_and_not_global_as_ceiling(self):
        self.provider.save({'max_output_tokens':1000,'review_max_output_tokens':128000,'input_price':0,'output_price':2})
        self.assertAlmostEqual(self.provider.estimate({},task='model_review'),.256)
        self.assertAlmostEqual(self.provider.estimate({},max_output_tokens=256000),.512)
        self.assertAlmostEqual(self.provider.estimate({},task='writing'),.002)

    def test_truncation_reports_requested_limit_and_reasoning_usage(self):
        self.provider.save({'idea_max_output_tokens':131072})
        with self.assertRaises(AppError) as caught:
            self.invoke(lambda:self.provider.ideate({'volume_count':1},'all','seed'),IDEA,'length',reasoning=15)
        error=caught.exception
        self.assertEqual(error.code,'INCOMPLETE_MODEL_OUTPUT')
        self.assertIn('131072',error.message)
        self.assertIn('15 token',error.message)
        self.assertEqual(error.details['usage']['requested_max_tokens'],131072)
        self.assertEqual(error.details['usage']['reasoning_tokens'],15)
        self.assertEqual(error.details['usage']['output_tokens'],25)

    def test_ideation_reservation_and_request_keep_the_same_saved_limit(self):
        self.provider.save({'idea_max_output_tokens':90000})
        ideas=IdeaService(self.store,self.provider)
        with patch('novel_app.ideas.threading.Thread.start'):
            job=ideas.start({'field':'all','preferences':{'volume_count':1},'budget':10,'idempotency_key':'keep-cap'})
        self.assertEqual(job['output_tokens_limit'],90000)
        self.provider.save({'idea_max_output_tokens':150000})
        body,_=self.invoke(lambda:ideas._run(job['id']),IDEA)
        self.assertEqual(body['max_tokens'],90000)
        self.assertEqual(ideas.get(job['id'])['status'],'completed')
        self.assertEqual(ideas.get(job['id'])['usage']['requested_max_tokens'],90000)

    def test_field_ideation_reserves_its_own_configured_limit(self):
        self.provider.save({'max_output_tokens':2000,'field_max_output_tokens':88000})
        ideas=IdeaService(self.store,self.provider)
        with patch('novel_app.ideas.threading.Thread.start'):
            job=ideas.start({'field':'title','preferences':{},'budget':10,'idempotency_key':'field-cap'})
        self.assertEqual(job['output_tokens_limit'],88000)
        body,_=self.invoke(lambda:ideas._run(job['id']),{'title':'雨港'})
        self.assertEqual(body['max_tokens'],88000)

    def test_short_field_prompt_does_not_include_full_outline_schema(self):
        body,_=self.invoke(lambda:self.provider.ideate({},'title','seed'),{'title':'雨港'})
        instruction=body['messages'][0]['content']
        self.assertEqual(instruction,idea_prompt('title'))
        self.assertTrue(instruction.startswith(IDEA_FIELD_PROMPT))
        self.assertLess(len(instruction),len(idea_prompt('all')))
        self.assertNotIn('"volumes"',body['messages'][0]['content'])

    def test_full_ideation_and_later_planning_share_the_default_policy(self):
        self.store.create_project({'title':'另一部作品','planning_prompt':'只属于旧作品的特殊要求','planning_prompt_enabled':True})
        body,_=self.invoke(lambda:self.provider.ideate({'volume_count':1},'all','seed'),IDEA)
        instruction=body['messages'][0]['content']
        self.assertEqual(instruction,idea_prompt('all'))
        self.assertEqual(instruction.count(DEFAULT_PLANNING_PROMPT),1)
        self.assertEqual(instruction.count(DEFAULT_PROSE_PROMPT),1)
        self.assertEqual(instruction.count(DEFAULT_EMOTION_PROMPT),1)
        self.assertNotIn('只属于旧作品的特殊要求',instruction)
        self.assertNotIn(DEFAULT_PLANNING_PROMPT,body['messages'][1]['content'])
        for later in (self.provider.system_prompt({'contract':{}},'planning'),self.provider.planning_completion_prompt({'contract':{}})):
            self.assertEqual(later.count(DEFAULT_PLANNING_PROMPT),1)
            self.assertEqual(later.count(DEFAULT_PROSE_PROMPT),1)
            self.assertEqual(later.count(DEFAULT_EMOTION_PROMPT),1)
        self.assertIn('只输出本次 JSON',instruction)

    def test_full_ideation_budget_and_wire_use_identical_planning_instructions(self):
        service=IdeaService(self.store,self.provider)
        with patch.object(self.provider,'estimate',wraps=self.provider.estimate) as estimate:
            with patch('novel_app.ideas.threading.Thread.start'):
                job=service.start({'field':'all','preferences':{'volume_count':1},'budget':10,'idempotency_key':'shared-guidance'})
            body,_=self.invoke(lambda:service._run(job['id']),IDEA)
        self.assertEqual(service.get(job['id'])['status'],'completed')
        self.assertEqual(estimate.call_count,2)
        for call in estimate.call_args_list:
            self.assertEqual(call.kwargs['system'],body['messages'][0]['content'])
            self.assertEqual(call.kwargs['system'].count(DEFAULT_PLANNING_PROMPT),1)
            self.assertEqual(call.kwargs['task'],'book_idea')

    def test_each_individual_idea_field_stays_outside_full_planning(self):
        for field,output in [('title',{'title':'山外'}),('genre',{'genre':'修仙'}),('theme',{'theme':'守信'}),('conflict',{'conflict':'修士争取灵脉'})]:
            body,_=self.invoke(lambda:self.provider.ideate({},field,'seed'),output)
            instruction=body['messages'][0]['content']
            self.assertEqual(instruction,idea_prompt(field))
            self.assertNotIn(DEFAULT_PLANNING_PROMPT,instruction)
            for requirement in (DEFAULT_PROSE_PROMPT,DEFAULT_LANGUAGE_PROMPT,DEFAULT_EMOTION_PROMPT):
                self.assertEqual(instruction.count(requirement),1)
            self.assertEqual(json.loads(body['messages'][1]['content'])['field'],field)

    def test_review_budget_reserves_review_override_before_model_call(self):
        self.provider.save({'max_output_tokens':1000,'review_max_output_tokens':1000000})
        p=self.store.create_project({'title':'雨港','volume_count':1,'chapter_target':100})
        d=self.store.create_draft(p['project_id'],p['branch_id'],{})
        d=self.store.update_draft(p['project_id'],p['branch_id'],d['id'],{'version':d['version'],'text':TEXT*10})
        worker=Worker(self.store,self.provider)
        self.provider.review=Mock()
        worker.create_run(p['project_id'],p['branch_id'],{'engine':'api','operation':'review','draft_id':d['id'],'draft_version':d['version'],'expected_head':d['base_commit'],'budget':.1,'idempotency_key':'review-budget'})
        worker.tick()
        job=worker.list_runs(p['project_id'],p['branch_id'])[0]['jobs'][0]
        self.assertEqual(job['error']['code'],'BUDGET_LIMIT_REACHED')
        self.provider.review.assert_not_called()

    def test_sample_budget_reserves_analysis_override(self):
        import base64
        self.provider.save({'max_output_tokens':1000,'analysis_max_output_tokens':1000000})
        p=self.store.create_project({'title':'雨港'})
        samples=SampleService(self.store,self.provider);samples._submit=Mock()
        self.provider.analyze_sample=Mock()
        sample=samples.upload(p['project_id'],p['branch_id'],{'name':'sample.txt','content_base64':base64.b64encode(TEXT.encode()).decode(),'analyze':True,'budget':.1})
        samples._process(p['project_id'],sample['id'],False)
        item=samples.list(p['project_id'],p['branch_id'])[0]
        self.assertEqual(item['status'],'failed')
        self.assertIn('预算不足',item['error'])
        self.provider.analyze_sample.assert_not_called()

if __name__=='__main__':unittest.main()
