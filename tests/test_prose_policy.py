from quality_fixtures import checked_report
from planning_fixtures import fake_plan, complete_plan
"""Author-editable prose prompts replace the default across all chapter tasks."""
import copy,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch, Mock
from novel_app.store import Store
from novel_app.provider import Provider,STYLE_POLICY,SYSTEM_PROMPT,REVIEW_PROMPT,WRITER_BASE_PROMPT,REVIEW_BASE_PROMPT
from novel_app.emotion_policy import emotion_guidance
from novel_app.prose import prose_guidance
from novel_app.editorial_prompts import language_guidance, review_guidance, stage_guidance
from novel_app.jobs import Worker
from novel_app.logic import AppError,digest,dump,uid

ROOT=Path(__file__).resolve().parents[1]
CUSTOM='作者自定语言规范：以市井口语叙述，允许长对白；用人物的小动作表现犹疑。\n不要替人物总结道理。'
TEXT='她把药篓放在门边，解开绳结。门外有人敲了两下，她先拨亮灯芯，才问来人是谁。'*5
CHAPTER={'title':'门边的灯','text':TEXT,'changes':[]}
GOOD={'passed':True,'summary':'符合作者语言要求。','layers':{key:{'passed':True,'summary':'本层通过。'} for key in ('language','narrative','continuity')},'issues':[],'changes':[]}
BAD={**GOOD,'changes':[{'kind':'world','text':'她走到门边','quote':'原文里不存在的句子','entity_id':'','property':'location','value':'门边','known_by':[]}]}

class ProsePolicyTests(unittest.TestCase):
    def setUp(self):
        cache=ROOT/'.cache/tests';cache.mkdir(parents=True,exist_ok=True);self.tmp=tempfile.TemporaryDirectory(dir=cache)
        self.store=Store(Path(self.tmp.name));self.provider=Provider(Path(self.tmp.name));self.worker=Worker(self.store,self.provider)
        self.provider.save({'base_url':'https://example.invalid/v1','model':'test-model','api_key':'fake','input_price':1,'output_price':2,'max_output_tokens':1000})
        self.provider.plan_next=Mock(side_effect=fake_plan)
        p=self.store.create_project({'title':'灯下','volume_count':1,'chapter_target':100,'target_chars':1000});self.pid,self.bid=p['project_id'],p['branch_id'];self.requests=[]
    def tearDown(self):self.tmp.cleanup()
    def snap(self,bid=None):return self.store.snapshot(self.pid,bid or self.bid)
    def context(self,bid=None):return self.store.context(self.pid,bid or self.bid)
    def save(self,prompt=CUSTOM,enabled=True):return self.store.mutate(self.pid,self.bid,self.snap()['branch']['head'],'prose_policy',{'prompt':prompt,'enabled':enabled})
    def invoke(self,call,outputs):
        iterator=iter(outputs)
        def opened(request,**kwargs):
            self.requests.append(json.loads(request.data));result=next(iterator);sent=json.loads(self.requests[-1]['messages'][1]['content']);result=result(sent) if callable(result) else result;result=checked_report(sent,result);data={'id':'response-'+str(len(self.requests)),'choices':[{'finish_reason':'stop','message':{'content':json.dumps(result,ensure_ascii=False)}}],'usage':{'prompt_tokens':100,'completion_tokens':100}}
            class Response:
                def __enter__(self):return self
                def __exit__(self,*args):pass
                def read(self,_):return json.dumps(data,ensure_ascii=False).encode()
            return Response()
        with patch('urllib.request.build_opener') as opener:
            opener.return_value.open.side_effect=opened;return call()

    def test_legacy_default_is_visible_without_mutating_the_project(self):
        before=self.snap();after=self.snap()
        self.assertEqual(before['branch']['head'],after['branch']['head']);self.assertNotIn('anti_ai_prompt',after['state']['contract'])
        self.assertEqual(after['prose_policy']['prompt'],STYLE_POLICY);self.assertTrue(after['prose_policy']['enabled']);self.assertFalse(after['prose_policy']['configured'])
        self.assertEqual(self.provider.system_prompt(self.context()),SYSTEM_PROMPT)
        self.assertEqual(self.provider.system_prompt(self.context(),'model_review'),REVIEW_PROMPT)

    def test_custom_prompt_is_versioned_without_changing_general_style_or_prose(self):
        before=self.snap();self.save();after=self.snap()
        self.assertEqual(after['state']['contract']['anti_ai_prompt'],CUSTOM);self.assertEqual(after['state']['contract']['style'],before['state']['contract']['style'])
        self.assertEqual(after['state']['chapters'],before['state']['chapters']);self.assertEqual(after['state']['style_version'],before['state']['style_version']+1);self.assertTrue(after['prose_policy']['configured'])
        again=self.save();self.assertTrue(again['unchanged']);self.assertEqual(self.snap()['branch']['head'],after['branch']['head'])

    def test_same_author_requirements_are_used_for_creation_and_review(self):
        self.save();context=self.context()
        self.invoke(lambda:self.provider.generate(context,None),[CHAPTER])
        self.invoke(lambda:self.provider.rewrite(context,None,CHAPTER,'补一个动作',100),[CHAPTER])
        self.invoke(lambda:self.provider.review(context,CHAPTER,100),[GOOD])
        for request in self.requests[:2]:
            system=request['messages'][0]['content'];data=json.loads(request['messages'][1]['content'])
            self.assertEqual(system.count(CUSTOM),1);self.assertNotIn(STYLE_POLICY,system);self.assertNotIn('anti_ai_prompt',data['context']['contract']);self.assertNotIn(CUSTOM,request['messages'][1]['content'])
        self.assertIn('重写任务',self.requests[1]['messages'][0]['content']);self.assertIn('issues',self.requests[2]['messages'][0]['content'])
        self.assertEqual(self.requests[2]['messages'][0]['content'].count(CUSTOM),1)
        self.assertNotIn(CUSTOM,self.requests[2]['messages'][1]['content']);self.assertNotIn(STYLE_POLICY,json.dumps(self.requests[2],ensure_ascii=False))
        self.assertEqual(context['contract']['anti_ai_prompt'],CUSTOM)

    def test_disabled_prompt_is_not_sent_and_does_not_reenable_hidden_default(self):
        self.save(enabled=False);context=self.context()
        self.invoke(lambda:self.provider.review(context,CHAPTER,100),[GOOD])
        system=self.requests[0]['messages'][0]['content'];self.assertEqual(system,REVIEW_PROMPT.replace(prose_guidance({},'model_review'),''));self.assertNotIn(CUSTOM,json.dumps(self.requests[0],ensure_ascii=False));self.assertNotIn(STYLE_POLICY,system)
        self.assertEqual(self.snap()['prose_policy']['prompt'],CUSTOM)

    def test_empty_text_means_no_prose_append_instead_of_falling_back(self):
        self.save(prompt='');context=self.context()
        self.assertEqual(self.provider.system_prompt(context),WRITER_BASE_PROMPT+language_guidance(context,'writing')+emotion_guidance(context,'writing')+stage_guidance(context,'memory','writing'))
        self.assertEqual(self.provider.system_prompt(context,'model_review'),REVIEW_PROMPT.replace(prose_guidance({},'model_review'),''))
        self.assertEqual(self.snap()['prose_policy']['prompt'],'');self.assertFalse(self.snap()['prose_policy']['using_default'])

    def test_restoring_the_default_replaces_custom_content(self):
        self.save();self.save(STYLE_POLICY)
        system=self.provider.system_prompt(self.context());self.assertEqual(system,SYSTEM_PROMPT);self.assertNotIn(CUSTOM,system)

    def test_prompt_changes_are_independent_between_branches_and_projects(self):
        self.save();fork=self.store.fork(self.pid,self.bid,self.snap()['branch']['head'],'另一稿');self.save(prompt='主线采用简短叙述。')
        self.assertEqual(self.snap(fork['branch_id'])['prose_policy']['prompt'],CUSTOM);self.assertNotEqual(self.snap()['prose_policy']['prompt'],CUSTOM)
        other=self.store.create_project({'title':'另一作品'});self.assertEqual(self.store.snapshot(other['project_id'],other['branch_id'])['prose_policy']['prompt'],STYLE_POLICY)

    def test_multiline_prompt_is_preserved_by_export_and_import(self):
        self.save();export=self.store.export(self.pid,self.bid);package=json.loads(Path(export['path']).read_text());imported=self.store.import_package(package)
        restored=self.store.snapshot(imported['project_id'],imported['branch_id'])
        self.assertEqual(restored['prose_policy']['prompt'],CUSTOM);self.assertTrue(restored['prose_policy']['enabled'])

    def test_invalid_policy_and_stale_head_do_not_change_saved_settings(self):
        before=self.snap()
        for data in ({'prompt':{}},{'enabled':'yes'},{'prompt':None}):
            with self.subTest(data=data),self.assertRaises(AppError):self.store.mutate(self.pid,self.bid,before['branch']['head'],'prose_policy',data)
            self.assertEqual(self.snap()['branch']['head'],before['branch']['head'])
        self.save()
        with self.assertRaises(AppError) as e:self.store.mutate(self.pid,self.bid,before['branch']['head'],'prose_policy',{'prompt':'旧页面的内容','enabled':True})
        self.assertEqual(e.exception.code,'STALE_HEAD');self.assertEqual(self.snap()['prose_policy']['prompt'],CUSTOM)

    def test_prompt_length_and_task_token_limit_enter_budget_and_request_unchanged(self):
        long_prompt=CUSTOM*150;self.save(prompt=long_prompt);self.provider.save({'writing_max_output_tokens':47111})
        context=self.context();system=self.provider.system_prompt(context)
        expected=((len(dump(self.provider.prompt_context(context)).encode())+len(system.encode())+2000)+47111*2)/1000000
        self.assertAlmostEqual(self.provider.estimate(context,task='writing'),expected)
        self.invoke(lambda:self.provider.generate(context,None),[CHAPTER]);self.assertEqual(self.requests[0]['max_tokens'],47111);self.assertIn(long_prompt,self.requests[0]['messages'][0]['content'])

    def test_worker_writing_review_and_budget_share_the_saved_policy(self):
        self.save();self.worker.create_run(self.pid,self.bid,{'idempotency_key':uid('run'),'expected_head':self.snap()['branch']['head'],'engine':'api','mode':'automatic','max_chapters':1,'budget':10,'use_dice':False})
        def work():
            self.worker.tick();self.worker.tick()
        self.invoke(work,[CHAPTER,GOOD])
        self.assertEqual(self.snap()['counts']['chapters'],1)
        self.assertIn(CUSTOM,self.requests[0]['messages'][0]['content']);self.assertIn(CUSTOM,self.requests[1]['messages'][0]['content'])
        run=self.worker.list_runs(self.pid,self.bid)[0];payload=run['jobs'][0]['payload']
        self.assertEqual(payload['prompt_hash'],digest(self.provider.system_prompt(self.context())))
        self.assertTrue(any(x['type']=='prose_policy' for x in payload['context_manifest']))

    def test_review_retry_preserves_custom_policy_and_original_chapter(self):
        self.save();self.worker.create_run(self.pid,self.bid,{'idempotency_key':uid('run'),'expected_head':self.snap()['branch']['head'],'engine':'api','mode':'automatic','max_chapters':1,'budget':10,'use_dice':False})
        self.invoke(lambda:(self.worker.tick(),self.worker.tick()),[CHAPTER,BAD,GOOD])
        self.assertEqual(self.snap()['counts']['chapters'],1);self.assertEqual(len(self.requests),3)
        self.assertIn(CUSTOM,self.requests[0]['messages'][0]['content'])
        for r in self.requests[1:]:self.assertEqual(r['messages'][0]['content'].count(CUSTOM),1);self.assertNotIn(STYLE_POLICY,r['messages'][0]['content'])
        self.assertIn('review_retry_feedback',json.loads(self.requests[-1]['messages'][1]['content']))

    def test_long_system_prompt_is_not_cut_off_by_the_story_context_guard(self):
        long_prompt=CUSTOM*2500;self.save(prompt=long_prompt)
        context=self.context();self.assertGreater(len(dump(context)),110000)
        self.invoke(lambda:self.provider.generate(context,None),[CHAPTER])
        self.assertIn(long_prompt,self.requests[-1]['messages'][0]['content'])
        self.assertLess(len(self.requests[-1]['messages'][1]['content']),110000)

    def test_changing_policy_during_review_keeps_the_paid_report_but_requires_new_settings_on_resume(self):
        self.save();self.worker.create_run(self.pid,self.bid,{'idempotency_key':uid('run'),'expected_head':self.snap()['branch']['head'],'engine':'api','mode':'automatic','max_chapters':1,'budget':10,'use_dice':False})
        original=self.provider.review
        def reviewing(context,chapter,minimum,**kwargs):
            self.save(prompt='新的要求：以人物对白推动场景。')
            return original(context,chapter,minimum,**kwargs)
        with patch.object(self.provider,'review',side_effect=reviewing):self.invoke(lambda:self.worker.tick(),[CHAPTER,GOOD])
        run=self.worker.list_runs(self.pid,self.bid)[0];job=run['jobs'][0]
        self.assertEqual(job['error']['code'],'STALE_HEAD');self.assertEqual(self.snap()['counts']['chapters'],0)
        self.store.rebase_draft(self.pid,self.bid,job['payload']['draft_id'],self.snap()['branch']['head']);self.worker.control(self.pid,self.bid,run['id'],'resume')
        self.invoke(lambda:(self.worker.tick(),self.worker.tick()),[GOOD])
        self.assertEqual(len(self.requests),3);self.assertIn('新的要求：以人物对白推动场景。',self.requests[-1]['messages'][0]['content']);self.assertNotIn(CUSTOM,self.requests[-1]['messages'][0]['content'])
        self.assertEqual(json.loads(self.requests[-1]['messages'][1]['content'])['context']['base_commit'],self.store.draft(self.pid,self.bid,job['payload']['draft_id'])['base_commit'])
        self.assertEqual(self.snap()['counts']['chapters'],1)

