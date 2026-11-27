"""Book-field isolation, fixed preferences, genre alignment, and stale-plan guards."""
import copy,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from novel_app.logic import AppError
from novel_app.store import Store
from novel_app.provider import Provider
from novel_app.ideas import IdeaService
from novel_app.ideation import constraints,genre_tags

ROOT=Path(__file__).resolve().parents[1]
CACHE=ROOT/'.cache/tests';CACHE.mkdir(parents=True,exist_ok=True)
PREFS={'title':'担山','genre':'修仙','audience':'长篇修仙小说读者','theme':'守护凡人的尊严','conflict':'底层修士争取修行资格','pov':'第三人称限知','style':'具体克制','volume_count':1}
OUTPUT={**{k:v for k,v in PREFS.items() if k!='volume_count'},'characters':[{'name':'陆山','role':'主角','goal':'守住灵脉'}],'volumes':[{'title':'山门','event_title':'灵脉试炼','cause':'宗门封山','core_event':'修士争取修行资格'}],'world_rules':['灵脉滋养修行。'],'opening':{'title':'山门之外','goal':'争取入门资格','scenes':[]}}

class IdeationFlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=CACHE);self.root=Path(self.tmp.name)
        self.store=Store(self.root);self.provider=Provider(self.root)
        self.provider.save({'base_url':'https://example.invalid/v1','model':'test','api_key':'fake','input_price':1,'output_price':1,'max_output_tokens':100000})
        self.ideas=IdeaService(self.store,self.provider)
    def tearDown(self):self.tmp.cleanup()
    def request(self,field,output,prefs=None):
        sent=[]
        class Response:
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def read(self,_):return json.dumps({'choices':[{'finish_reason':'stop','message':{'content':json.dumps(output,ensure_ascii=False)}}],'usage':{'prompt_tokens':100,'completion_tokens':200}}).encode()
        with patch('urllib.request.build_opener') as opener:
            def opened(req,**kwargs):sent.append(json.loads(req.data));return Response()
            opener.return_value.open.side_effect=opened
            result=self.provider.ideate(PREFS if prefs is None else prefs,field,'seed')
        return sent[0],result
    def start(self,field,prefs=None,key='request'):
        with patch('novel_app.ideas.threading.Thread.start'):
            return self.ideas.start({'field':field,'preferences':PREFS if prefs is None else prefs,'budget':1,'idempotency_key':key})
    def complete(self,output=OUTPUT,prefs=PREFS):
        job=self.start('all',prefs)
        with patch.object(self.provider,'ideate',return_value=(copy.deepcopy(output),{'cost':.001})):
            self.ideas._run(job['id'])
        return job
    def test_all_four_individual_targets_keep_other_preferences(self):
        for field,value in [('title','山外长生'),('genre','修仙 · 宗门悬疑'),('theme','有限生命与长生代价的取舍'),('conflict','修士争夺即将枯竭的灵脉')]:
            with self.subTest(field=field):
                body,(output,_)=self.request(field,{field:value})
                data=json.loads(body['messages'][1]['content'])
                self.assertEqual(data['field'],field);self.assertEqual(data['preferences'],PREFS)
                self.assertNotIn(field,data['constraints']['fixed_fields'])
                self.assertEqual(data['constraints']['required_genres'],['修仙'])
                self.assertEqual(output,{field:value})
    def test_missing_target_does_not_fall_back_to_full_generation(self):
        with self.assertRaises(AppError) as caught:
            self.ideas.start({'preferences':PREFS,'budget':1,'idempotency_key':'missing-target'})
        self.assertEqual(caught.exception.code,'INVALID_FIELD')
        with self.store.connect() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM idea_jobs').fetchone()[0],0)
    def test_theme_and_conflict_are_durable_field_jobs(self):
        for field in ('theme','conflict'):
            job=self.start(field,key=field)
            with patch.object(self.provider,'ideate',return_value=({field:'修士为凡人争取修行资格'}, {'cost':.001})):
                self.ideas._run(job['id'])
            saved=self.ideas.get(job['id']);self.assertEqual(saved['field'],field);self.assertEqual(list(saved['output']),[field])
    def test_title_cannot_return_an_entire_outline(self):
        with self.assertRaises(AppError) as caught:self.request('title',OUTPUT)
        self.assertEqual(caught.exception.code,'INVALID_MODEL_OUTPUT')
        self.assertEqual(caught.exception.details['usage']['output_tokens'],200)
    def test_full_idea_echoes_existing_text_without_replacing_it(self):
        _,(output,_)=self.request('all',OUTPUT)
        for key in ('title','genre','theme','conflict','audience','pov','style'):self.assertEqual(output[key],PREFS[key])
    def test_full_idea_planning_is_saved_and_read_by_later_planners(self):
        from novel_app.planning_policy import DEFAULT_PLANNING_PROMPT
        output=copy.deepcopy(OUTPUT)
        output.update(story_outline='离开矿村，重建宗门，百年后面对旧弟子的选择。',ending='由争取个人修行到建立不同族群的共生规则。')
        output['volumes'][0].update(summary='矿村生计与宗门封山冲突。',opening='矿脉断裂，主角主动寻找共用灵脉的办法。',turning_point='主角公开灵脉地图，守旧者转而追责。',character_arc='从等待资格到承担共同开山的风险。',ending='矿民取得部分灵脉控制权。',handoff='新规则吸引山外修士，也暴露宗门资源危机。',unit={'title':'矿村共修','goal':'争取灵脉使用权'})
        job=self.complete(output)
        created=self.store.create_project({'title':'担山','idea_id':job['id'],'volume_count':1,'target_chars':3120000})
        state=self.store.snapshot(created['project_id'],created['branch_id'])['state']
        self.assertEqual(state['contract']['story_outline'],output['story_outline'])
        self.assertEqual(state['contract']['ending'],output['ending'])
        for key in ('summary','opening','turning_point','character_arc','ending','handoff'):
            self.assertEqual(state['volumes'][0][key],output['volumes'][0][key])
        context=self.store.context(created['project_id'],created['branch_id'])
        self.assertEqual(context['story_planning']['book']['story_outline'],output['story_outline'])
        self.assertEqual(self.provider.system_prompt(context,'planning').count(DEFAULT_PLANNING_PROMPT),1)
    def test_full_idea_changing_audience_is_rejected(self):
        output=copy.deepcopy(OUTPUT);output['audience']='历史小说读者'
        with self.assertRaises(AppError) as caught:self.request('all',output)
        self.assertEqual(caught.exception.code,'IDEA_PREFERENCE_CHANGED')

    def test_full_idea_chapter_ranges_are_validated_and_saved_without_bulk_chapter_plans(self):
        from test_chapter_segments import segment_output
        output=copy.deepcopy(OUTPUT)
        units=segment_output({'chapter_count':90,'existing_units':[]})['chapter_segments']
        output['volumes'][0].update(chapter_count_estimate=90,units=units)
        self.request('all',output)
        job=self.complete(output)
        created=self.store.create_project({'title':'担山','idea_id':job['id'],'volume_count':1})
        state=self.store.snapshot(created['project_id'],created['branch_id'])['state']
        self.assertEqual(state['volumes'][0]['chapter_count_estimate'],90)
        self.assertEqual([u['chapter_start'] for u in state['units']],[1,31,61])
        self.assertTrue(all(u['range_scope']=='volume' for u in state['units']))
        self.assertLessEqual(len(state['plans']),1)
        bad=copy.deepcopy(output);bad['volumes'][0]['units'][1]['chapter_start']=29
        with self.assertRaises(AppError):self.request('all',bad)
    def test_cultivation_audience_can_correct_old_historical_genre(self):
        prefs={**PREFS,'genre':'历史官场悬疑'}
        spec=constraints(prefs,'all')
        self.assertTrue(spec['adapt_genre_to_audience']);self.assertNotIn('genre',spec['fixed_fields'])
        self.assertIn('genre',spec['generation_fields'])
        self.request('all',OUTPUT,prefs)
    def test_cultivation_audience_rejects_pure_historical_result(self):
        prefs={**PREFS,'genre':'历史官场悬疑'};output=copy.deepcopy(OUTPUT);output['genre']='历史官场悬疑'
        with self.assertRaises(AppError) as caught:self.request('all',output,prefs)
        self.assertEqual(caught.exception.code,'IDEA_GENRE_MISMATCH')
    def test_genre_label_alone_cannot_hide_a_pure_secular_plot(self):
        prefs={'audience':'修仙小说读者','volume_count':1}
        output=copy.deepcopy(OUTPUT);output.update({'audience':'修仙小说读者','conflict':'县令清查税册','characters':[{'name':'县令','goal':'核对盐税'}],'volumes':[{'title':'旧账','event_title':'账册交付','cause':'财政亏空'}],'world_rules':['税银按年缴纳。'],'opening':{'title':'账簿','goal':'核对账册'}})
        with self.assertRaises(AppError) as caught:self.request('all',output,prefs)
        self.assertEqual(caught.exception.code,'IDEA_GENRE_MISMATCH')
    def test_negative_reader_preferences_do_not_become_required_genres(self):
        self.assertNotIn('修仙',genre_tags('不喜欢修仙，偏好科幻小说'))
        self.assertIn('科幻',genre_tags('不喜欢修仙，偏好科幻小说'))
    def test_seeded_book_fills_missing_metadata_and_allows_new_title(self):
        job=self.complete();p=self.store.create_project({'title':'作者改名','idea_id':job['id'],'volume_count':1})
        s=self.store.snapshot(p['project_id'],p['branch_id'])['state']
        self.assertEqual(s['contract']['title'],'作者改名');self.assertEqual(s['contract']['audience'],PREFS['audience']);self.assertEqual(s['contract']['genre'],'修仙')
    def test_changed_genre_cannot_reuse_an_old_outline(self):
        job=self.complete()
        with self.assertRaises(AppError) as caught:self.store.create_project({'title':'新题材','idea_id':job['id'],'genre':'科幻','volume_count':1})
        self.assertEqual(caught.exception.code,'STALE_IDEA');self.assertEqual(self.store.projects(),[])
    def test_changed_volume_count_cannot_silently_truncate_an_outline(self):
        job=self.complete()
        with self.assertRaises(AppError) as caught:self.store.create_project({'title':'新作品','idea_id':job['id'],'volume_count':2})
        self.assertEqual(caught.exception.code,'STALE_IDEA')
    def test_cache_input_price_enables_correct_cost_without_double_counting(self):
        self.provider.save({'input_price':2,'cached_input_price':.2,'output_price':3})
        usage=self.provider._usage({'usage':{'prompt_tokens':1000,'completion_tokens':100,'prompt_tokens_details':{'cached_tokens':800}}},self.provider.config(),'writing')
        self.assertAlmostEqual(usage['cost'],(200*2+800*.2+100*3)/1000000)
        self.assertEqual(usage['input_tokens'],1000)
    def test_contract_rejects_invalid_chapter_target_and_foreign_protagonist(self):
        p=self.store.create_project({'title':'作品'})
        for data in ({'chapter_target':-10},{'protagonist_id':'foreign-character'}):
            with self.assertRaises(AppError):self.store.mutate(p['project_id'],p['branch_id'],p['head'],'contract',data)

    def test_deleting_a_draft_cancels_all_remaining_jobs_in_its_batch(self):
        from novel_app.jobs import Worker
        p=self.store.create_project({},demo=True);worker=Worker(self.store,self.provider)
        worker.create_run(p['project_id'],p['branch_id'],{'idempotency_key':'trash-batch','expected_head':p['head'],'engine':'demo','mode':'collaborative','max_chapters':3,'plan_id':'plan_next'})
        worker.tick();run=worker.list_runs(p['project_id'],p['branch_id'])[0]
        did=run['jobs'][0]['payload']['draft_id'];d=self.store.draft(p['project_id'],p['branch_id'],did)
        self.store.trash_draft(p['project_id'],p['branch_id'],did,d['version'])
        saved=worker.list_runs(p['project_id'],p['branch_id'])[0]
        self.assertEqual(saved['status'],'cancelled');self.assertTrue(all(j['status']=='cancelled' for j in saved['jobs']))

    def test_moving_a_chapter_keeps_editing_copy_and_directory_numbers_consistent(self):
        p=self.store.create_project({},demo=True);pid,bid=p['project_id'],p['branch_id'];snap=self.store.snapshot(pid,bid);ch=snap['state']['chapters'][1]
        d=self.store.create_draft(pid,bid,{'chapter_id':ch['id'],'reuse':True})
        self.store.move_chapter(pid,bid,ch['id'],'up',snap['branch']['head'])
        after=self.store.snapshot(pid,bid);seq=next(c['seq'] for c in after['state']['chapters'] if c['id']==ch['id'])
        self.assertEqual(self.store.draft(pid,bid,d['id'])['seq'],seq)
        self.assertEqual(after['drafts'][0]['seq'],seq)
        self.assertEqual(self.store.create_draft(pid,bid,{'chapter_id':ch['id'],'reuse':True})['seq'],seq)
if __name__=='__main__':unittest.main()
