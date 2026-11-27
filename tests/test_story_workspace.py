"""Coherent planning, complete state projection, deletion races and full-text coverage."""
import base64
import copy
import json
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import test_prose_policy as fixture
from novel_app.logic import AppError, uid
from novel_app.story_workspace import StoryWorkspaceService
from novel_app.samples import SampleService
from novel_app.online_books import safe_url, download_book, search_books
from novel_app.online_books import SourceRedirect
import urllib.request
from novel_app.world import validate_world
from novel_app.seed import blank_state

USAGE = {'input_tokens': 100, 'output_tokens': 50, 'cost': .001}


class StoryWorkspaceTests(unittest.TestCase):
    def test_legacy_temporary_observation_does_not_reject_saved_planning(self):
        from novel_app.story_workspace import apply_fills, planning_observations, reuse_stage_output
        state = copy.deepcopy(self.snap()['state'])
        state['characters'] = [{'id':'char_owner','name':'许茂'}]
        legacy = {'id':'new_xu_mao','name':'许茂','derived_from_text':True}
        state['_observed_characters'] = [legacy]
        volume = state['volumes'][0]
        target = {'key':'volume:'+volume['id']+':summary','kind':'volume','target_id':volume['id'],'field':'summary'}
        output = {'summary':'已完成','fills':[{'key':target['key'],'value':'新卷故事'}],'new_characters':[]}
        payload = {'step':0,'stages':[{'targets':[target]}],'working_state':state,'context':{},'config':{},
                   'summaries':[],'attempts':[],'last_output':output,'last_output_stage':0}
        original = copy.deepcopy(state)
        self.assertTrue(reuse_stage_output(payload))
        self.assertEqual(payload['step'],1)
        self.assertFalse(payload['working_state']['_observed_characters'])
        self.assertEqual(payload['working_state']['characters'],original['characters'])
        self.assertEqual(payload['working_state']['chapters'],original['chapters'])
        self.assertEqual(state,original)
        # An unrelated stable identity or ambiguous author name is not merged.
        independent = dict(legacy,id='char_another')
        self.assertEqual(planning_observations(state,[independent]),[independent])
        state['characters'].append({'id':'char_same_name','name':'许茂'})
        self.assertEqual(planning_observations(state,[legacy]),[legacy])

    def setUp(self):
        self.h=fixture.ProsePolicyTests(methodName='runTest'); self.h.setUp()
        self.store,self.provider=self.h.store,self.h.provider;self.pid,self.bid=self.h.pid,self.h.bid
        self.service=StoryWorkspaceService(self.store,self.provider);self.service.submit=Mock()
        self.provider.estimate=Mock(return_value=.01)
        self.provider.complete_planning=Mock(side_effect=self.output)
    def tearDown(self): self.h.tearDown()
    def snap(self): return self.store.snapshot(self.pid,self.bid)
    def test_reuses_original_numeric_date_response_after_schema_fix_without_call(self):
        from novel_app.story_workspace import reuse_stage_output
        state=copy.deepcopy(self.snap()['state']);state['milestones']=[{'id':'m','day':10}]
        target={'key':'milestone:m:day','kind':'milestone','target_id':'m','field':'day'}
        output={'summary':'按新时期对齐','fills':[{'key':target['key'],'value':365}]}
        response={'choices':[{'finish_reason':'stop','message':{'content':json.dumps(output)}}]}
        payload={'step':0,'stages':[{'targets':[target]}],'working_state':state,'context':{},'config':{},'summaries':[],
                 'attempts':[{'stage':0,'error':{'details':{'response':response}}}]}
        self.assertTrue(reuse_stage_output(payload));self.assertEqual(payload['step'],1)
        self.assertEqual(payload['working_state']['milestones'][0]['day'],365)
        self.provider.complete_planning.assert_not_called()
    def test_full_replan_includes_existing_fields_and_preserves_locked_events(self):
        from novel_app.story_workspace import scaffold,apply_fills
        state=copy.deepcopy(self.snap()['state']);v=state['volumes'][0]
        v['summary']='旧故事';state['contract']['story_outline']='旧全书'
        state['milestones']=[{'id':'anchor','volume_id':v['id'],'title':'旧事件','day':10,'locks':{'time':True,'core_event':True},'core_event':'锁定事实'}]
        working,stages=scaffold(state,{'location_count':2,'replace_planning':True})
        targets=[t for s in stages for t in s['targets']]
        self.assertTrue(any(t['field']=='story_outline' and t['before']=='旧全书' for t in targets))
        self.assertFalse(any(t['target_id']=='anchor' and t['field'] in ('day','core_event') for t in targets))
        self.assertTrue(any(s.get('kind')=='chapter_segments' and s.get('replace') for s in stages))
        normal=scaffold(state,{'location_count':2})[1]
        self.assertFalse(any(t['field']=='story_outline' for s in normal for t in s['targets']))

    def test_from_start_replan_excludes_published_outcomes_without_editing_text(self):
        quote = '甲到了北城，决定在这里守城。'
        self.publish(quote, [{'kind':'world','text':'甲到了北城','entity_id':'person_a',
                             'property':'location','value':'北城','quote':quote,'known_by':[]}])
        before = self.snap()
        captured = []
        def capture(context, targets, notes='', *args):
            captured.append(self.provider.prompt_context(context, 'planning'))
            return self.output(context, targets, notes, *args)
        self.provider.complete_planning.side_effect = capture
        job = self.start(replace_planning=True, restart_from_beginning=True, notes='从开篇重新构思')
        self.assertEqual(job['status'], 'applied', job.get('error'))
        self.assertTrue(captured)
        for wire in captured:
            self.assertEqual(wire['memory_selection']['available_chapters'], 1)
            self.assertFalse(wire['story_memory']['recent_chapters'])
            self.assertFalse(wire['story_memory']['relevant_history'])
            self.assertNotIn('北城', json.dumps(wire['story_memory'], ensure_ascii=False))
            self.assertEqual(wire['structural_revision']['scope'], 'whole_book_from_start')
            self.assertIsNone(wire['story_planning']['next_chapter_plan'])
        after = self.snap()
        self.assertEqual(after['state']['chapters'], before['state']['chapters'])
        self.assertEqual(after['state']['facts'], before['state']['facts'])
        self.assertEqual(after['state']['world_day'], before['state']['world_day'])

    def test_from_start_requires_explicit_whole_book_replacement(self):
        base = {'expected_head': self.snap()['branch']['head']}
        for fields in ({'restart_from_beginning':'yes'}, {'restart_from_beginning':True},
                       {'restart_from_beginning':True,'replace_planning':True,'scope':'volume_segments'}):
            with self.subTest(fields=fields), self.assertRaises(AppError):
                self.service.prepare(self.pid, self.bid, dict(base, **fields))
        self.assertEqual(self.snap()['branch']['head'], base['expected_head'])
    def mutate(self,op,data): return self.store.mutate(self.pid,self.bid,self.snap()['branch']['head'],op,data)
    def output(self,context,targets,notes='',*args):
        if context.get('chapter_segment_request'):
            from test_chapter_segments import segment_output
            return segment_output(context['chapter_segment_request']), dict(USAGE)
        profiles = context.get('workspace', {}).get('characters', context.get('story_memory', {}).get('characters', []))
        observed = context.get('workspace', {}).get('_observed_characters', [])
        names=[c.get('name') for c in profiles if c.get('name')]
        def value(t):
            if t['field'] in ('day','target_chars','chapter_count_estimate'):return 100
            if t['field']=='tension_curve':return '2→4→2'
            if t['field']=='scene_lines':return '进城 | 接续上一章后果 | 城门 | '+','.join(names[:1])
            if t['field'] in ('name','title'):return '名称'+t['target_id'][-5:]
            return '具体规划：人物因已有事件作出选择，承担后果。'
        new = [] if profiles else [dict(name='守门人',role='守门',entrance_reason='城门冲突需要守门人决定放行',goal='核对来客身份',first_appearance='首卷城门场景')]
        if not profiles and not observed:
            new.append(dict(name='来客',role='主线行动者',entrance_reason='进城寻找失联亲人',goal='寻找亲人',first_appearance='开篇'))
        from novel_app.world import CHARACTER_FIELDS
        new = [{**{k:'本阶段所需的具体设定' for k in CHARACTER_FIELDS},**c} for c in new]
        return {'summary':'世界、人物和剧情相互承接。','fills':[{'key':t['key'],'value':value(t)} for t in targets],'new_characters':new},dict(USAGE)
    def start(self,**options):
        data={'idempotency_key':uid('req'),'expected_head':self.snap()['branch']['head'],'budget':100,'chapters_per_volume':3,'character_count':2,'location_count':3,**options}
        result=self.service.start(self.pid,self.bid,data)
        self.service.run(self.pid,self.bid,result['id'])
        return self.service.get(self.pid,self.bid,result['id'])
    def publish(self,text,changes,day=1):
        with self.store.transaction() as db:
            branch,state=self.store.read_state(db,self.pid,self.bid)
            chapter_id=uid('chapter');seq=len(state['chapters'])+1
            revision=self.store._revision(db,self.pid,{'chapter_id':chapter_id,'id':chapter_id,'title':'已写章节','seq':seq,'text':text,'changes':changes,'volume_id':state['volumes'][0]['id'],'unit_id':'','world_start':day,'world_end':day,'pov':'','scenes':[]})
            state['chapters'].append(self.store.chapter_meta(revision));state['world_day']=day
            self.store._commit(db,self.pid,self.bid,state,'测试正文',branch['head'])
        return revision

    def test_existing_blank_book_can_build_and_fill_all_sections(self):
        job=self.start();self.assertEqual(job['status'],'applied',job.get('error'))
        state=self.snap()['state'];self.assertEqual(len(state['plans']),0);self.assertEqual(len(state['characters']),2)
        self.assertEqual(len(state['world_map']['locations']),3);self.assertTrue(state['world_bible']['overview'])
        self.assertTrue(state['volumes'][0]['handoff']);self.assertTrue(state['contract']['ending'])
        self.assertFalse(any(t['kind']=='chapter' for stage in job['stages'] for t in stage['targets']));self.assertEqual(job['usage']['attempt_count'],len(job['stages']))
        context=self.store.context(self.pid,self.bid)
        self.assertEqual(context['world_bible'],state['world_bible']);self.assertEqual(context['world_map'],state['world_map'])
        self.assertIn('world_hash',context['reference_status'])
        second=self.start();self.assertEqual(second['status'],'applied');self.assertEqual(len(self.snap()['state']['plans']),0)
        self.assertEqual(len(second['stages']),0)

    def test_compact_task_listing_preserves_progress_without_full_results(self):
        job=self.start();summary=self.service.list(self.pid,self.bid,compact=True)[0]
        self.assertEqual(summary['id'],job['id']);self.assertEqual(summary['stage_count'],len(job['stages']))
        self.assertTrue(summary['has_result']);self.assertEqual(summary['step'],job['step'])
        for key in ('working_state','context','model_routes','last_output','stages','result'):
            self.assertNotIn(key,summary)
        detail=self.service.public(self.service.get(self.pid,self.bid,job['id']))
        self.assertTrue(detail['result']['volumes']);self.assertEqual(detail['result']['plans'],[]);self.assertEqual(detail['status'],'applied')

    def test_preserves_existing_author_data_and_formal_text(self):
        self.mutate('book_plan',{'story_outline':'我已确定的主线','ending':'我已确定的结尾'})
        rev=self.publish('甲走到城门。\n\n乙留下守城。',[])
        job=self.start();self.assertEqual(job['status'],'applied',job.get('error'))
        state=self.snap()['state'];self.assertEqual(state['contract']['story_outline'],'我已确定的主线')
        self.assertEqual(self.store.revision(self.pid,self.bid,rev['revision_id'])['text'],rev['text'])
        for call in self.provider.complete_planning.call_args_list:
            self.assertEqual(call.args[0]['all_saved_chapters'][0]['text'],rev['text'])

    def test_old_chapter_count_options_cannot_expand_the_whole_book_job(self):
        self.mutate('volume',{'title':'第二卷','target_chars':1000})
        job=self.start(all_chapters=True);self.assertEqual(job['status'],'applied',job.get('error'))
        labels=[s['label'] for s in job['stages']]
        self.assertIn('第 2 卷的因果与衔接',labels);self.assertFalse(any('章节安排' in x for x in labels))
        self.assertEqual(self.snap()['state']['plans'],[]);self.assertEqual(job['config']['planning_depth'],'outline')

    def test_pause_budget_resume_preserves_completed_stages(self):
        job=self.start(budget=.0105);self.assertEqual(job['status'],'paused');self.assertEqual(job['step'],1)
        first=copy.deepcopy(job['working_state']['characters'])
        self.service.control(self.pid,self.bid,job['id'],'resume',{'budget':100})
        self.service.run(self.pid,self.bid,job['id']);done=self.service.get(self.pid,self.bid,job['id'])
        self.assertEqual(done['status'],'applied');self.assertEqual([c['id'] for c in done['working_state']['characters']],[c['id'] for c in first])
        self.assertEqual(self.provider.complete_planning.call_count,len(done['stages']))

    def test_changed_head_cannot_overwrite_new_author_data(self):
        def changing(*args):
            result=self.output(*args)
            if self.provider.complete_planning.call_count==1:self.mutate('book_plan',{'story_outline':'刚刚修改的主线','ending':'新结局'})
            return result
        self.provider.complete_planning.side_effect=changing
        job=self.start();self.assertEqual(job['status'],'paused');self.assertEqual(job['error']['code'],'STALE_PLANNING_CONTEXT')
        self.assertEqual(self.snap()['state']['contract']['story_outline'],'刚刚修改的主线')

    def test_cancel_during_model_response_cannot_save_result(self):
        def cancel(context,targets,notes='',*args):
            with self.store.transaction() as db:db.execute("UPDATE story_jobs SET status='cancelled'")
            return self.output(context,targets,notes)
        self.provider.complete_planning.side_effect=cancel;before=self.snap()['branch']['head']
        job=self.start();self.assertEqual(job['status'],'cancelled');self.assertEqual(self.snap()['branch']['head'],before)

    def test_current_character_not_limited_to_latest_40_memory_rows(self):
        self.mutate('character',{'id':'person_a','name':'甲','location':'旧城','goal':'寻人','relations':[]})
        quote='甲来到北城，决定留下守门。'
        self.publish(quote,[{'kind':'world','text':'甲到了北城','entity_id':'person_a','property':'location','value':'北城','quote':quote,'known_by':['person_a']}])
        self.publish('\n\n'.join('后续场景 %s。'%i for i in range(60)),[],2)
        snap=self.snap();self.assertEqual(snap['current_characters'][0]['location'],'北城')
        self.assertEqual(self.snap()['current_characters'][0]['location'],'北城')
        self.assertEqual(snap['state']['world_status']['entities'][0]['fields']['location']['value'],'北城')
        self.assertEqual(self.store.context(self.pid,self.bid)['author_characters'][0]['location'],'北城')

    def test_distinct_properties_on_one_quote_keep_distinct_memory_ids(self):
        quote='陈九来到北城，决意留下守城。'
        common={'kind':'world','text':'陈九进城并决定留下','quote':quote,'entity_name':'陈九','entity_type':'人物','entity_id':'"bad-id','known_by':[]}
        self.publish(quote,[{**common,'property':'location','value':'北城'},{**common,'property':'goal','value':'守城'}])
        context=self.store.context(self.pid,self.bid)
        facts=context['all_automatic_facts'];self.assertEqual(len(facts),2);self.assertEqual(len({f['id'] for f in facts}),2)
        person=self.snap()['current_characters'][0]
        self.assertEqual(person['location'],'北城');self.assertEqual(person['goal'],'守城');self.assertTrue(person['id'].startswith('entity_'))

    def test_new_named_entities_are_projected_with_evidence_not_beliefs(self):
        quote='商人陈九走进北城。'
        self.publish(quote,[{'kind':'world','text':'陈九到了北城','entity_name':'陈九','entity_type':'character','property':'location','value':'北城','quote':quote,'known_by':[]},
                            {'kind':'belief','text':'城可能陷落','entity_name':'北城','entity_type':'place','property':'status','value':'陷落','quote':quote,'known_by':[]}])
        snap=self.snap();self.assertEqual(snap['current_characters'][0]['name'],'陈九')
        self.assertEqual(snap['current_characters'][0]['location'],'北城');self.assertEqual(len(snap['state']['world_status']['entities']),1)

    def test_observed_people_are_reused_in_planning_and_next_chapter_context(self):
        quote='商人陈九走进北城。'
        self.publish(quote,[{'kind':'world','text':'陈九抵达','entity_name':'陈九','entity_type':'character','property':'location','value':'北城','quote':quote,'known_by':[]}])
        person=self.snap()['current_characters'][0]
        job=self.start();self.assertEqual(job['status'],'applied',job.get('error'))
        state=self.snap()['state'];self.assertNotIn('_observed_characters',state)
        self.assertEqual(len(self.snap()['current_characters']),2)
        self.assertNotIn('陈九',[c['name'] for c in state['characters']])
        context=self.store.context(self.pid,self.bid)
        self.assertEqual(context['pov_character']['id'],person['id'])
        plan={'title':'再入北城','goal':'接续前章','pov':person['id'],'world_start':1,'world_end':2,
              'scenes':[{'title':'城门','purpose':'确认来意','setting':'北城','participants':[person['id']]}]}
        self.provider.plan_validator(context,{'start_day':1})(plan)

    def test_whole_project_delete_and_restore_keeps_other_books(self):
        other=self.store.create_project({'title':'另一部','volume_count':1})
        with self.assertRaises(AppError):self.store.delete_project(self.pid,'错误书名')
        self.store.delete_project(self.pid,'灯下')
        self.assertEqual([p['id'] for p in self.store.projects()],[other['project_id']])
        with self.assertRaises(AppError) as error:self.snap()
        self.assertEqual(error.exception.code,'PROJECT_DELETED')
        self.store.restore_project(self.pid);self.assertEqual(len(self.store.projects()),2);self.assertEqual(self.snap()['state']['contract']['title'],'灯下')

    def test_delete_during_planning_response_never_commits(self):
        def deleting(*args):
            result=self.output(*args);self.store.delete_project(self.pid,'灯下');return result
        self.provider.complete_planning.side_effect=deleting
        data={'idempotency_key':uid('req'),'expected_head':self.snap()['branch']['head'],'budget':100,'chapters_per_volume':2}
        before=data['expected_head'];task=self.service.start(self.pid,self.bid,data)
        self.service.run(self.pid,self.bid,task['id']);self.store.restore_project(self.pid)
        self.assertEqual(self.snap()['branch']['head'],before);self.assertEqual(self.service.get(self.pid,self.bid,task['id'])['status'],'cancelled')

    def test_map_reference_validation(self):
        with self.assertRaises(AppError):validate_world({}, {'locations':[{'id':'p','name':'城','x':float('nan'),'y':0}],'routes':[]})
        with self.assertRaises(AppError):validate_world({}, {'locations':[{'id':'p','name':'城','x':50,'y':50}],'routes':[{'id':'r','from_id':'p','to_id':'elsewhere'}]})

    def sample_analysis(self,passages,category,context=None):
        return {'summary':'自然叙事','techniques':[{'name':'动作','description':'动作推动','application':'按处境组织动作','quote':passages[0]['text'][:15]}],
                'writing_notes':'用人物行动表现处境','review_points':['动作是否具体']},dict(USAGE)

    def test_full_book_learning_covers_all_text_and_synthesizes(self):
        samples=SampleService(self.store,self.provider);samples._submit=Mock()
        self.provider.analyze_sample=Mock(side_effect=self.sample_analysis)
        text='春山如海，商人陈九走进城门。'*180
        result=samples.upload(self.pid,self.bid,{'name':'整书.txt','content_base64':base64.b64encode(text.encode()).decode(),'analysis_mode':'full','segment_chars':1000,'analyze':True,'apply':True,'budget':100})
        samples._process(self.pid,result['id'],False)
        sample=samples.list(self.pid,self.bid)[0]
        self.assertEqual(sample['status'],'ready',sample.get('error'));self.assertEqual(sample['learning_progress']['read_chars'],len(text))
        calls=self.provider.analyze_sample.call_args_list
        read_calls=[c.args[0] for c in calls if 'segment_methods' not in c.kwargs['context']]
        self.assertEqual(''.join(p[0]['text'] for p in read_calls),text);self.assertGreater(len(calls),len(read_calls))
        self.assertTrue(sample['active']);self.assertEqual(sample['usage']['attempt_count'],len(calls))

    def test_full_book_resume_reuses_read_segments(self):
        samples=SampleService(self.store,self.provider);samples._submit=Mock()
        self.provider.analyze_sample=Mock(side_effect=self.sample_analysis)
        text='每一段都应读到。'*300
        task=samples.upload(self.pid,self.bid,{'name':'全书.txt','content_base64':base64.b64encode(text.encode()).decode(),'analysis_mode':'full','segment_chars':1000,'analyze':True,'apply':False,'budget':.0105})
        samples._process(self.pid,task['id'],False)
        self.assertEqual(samples.list(self.pid,self.bid)[0]['learning_progress']['completed'],1)
        samples.analyze(self.pid,self.bid,task['id'],{'budget':100,'apply':False});samples._process(self.pid,task['id'],True)
        row=samples.list(self.pid,self.bid)[0];self.assertEqual(row['status'],'ready',row.get('error'))
        self.assertEqual(row['learning_progress']['read_chars'],len(text));self.assertEqual(self.provider.analyze_sample.call_count,4)

    def test_book_sources_block_untrusted_urls_and_preserve_provenance(self):
        for url in ('http://www.gutenberg.org/a','https://127.0.0.1/a','https://evil.invalid/a','https://www.gutenberg.org@evil.invalid/a','https://www.gutenberg.org:444/a'):
            with self.assertRaises(AppError):safe_url(url)
        data={'id':12,'title':'公开小说','copyright':False,'authors':[{'name':'作者'}],'formats':{'text/plain; charset=utf-8':'https://www.gutenberg.org/files/12/12.txt'}}
        with patch('novel_app.online_books.fetch',side_effect=[data,b'full book']):
            name,raw,source=download_book({'source':'gutenberg','book_id':12})
        self.assertTrue(name.endswith('.txt'));self.assertEqual(raw,b'full book');self.assertEqual(source['author'],'作者')
        with patch('novel_app.online_books.wiki_search',return_value=[{'title':'一部书'}]),patch('novel_app.online_books.gutenberg_search',side_effect=AppError('OFFLINE','来源离线')):
            result=search_books('一部书')
        self.assertEqual(len(result['results']),1);self.assertEqual(len(result['warnings']),1)

    def test_gutenberg_redirect_is_upgraded_and_wiki_uses_page_parameter(self):
        request=urllib.request.Request('https://www.gutenberg.org/ebooks/11.txt.utf-8')
        redirect=SourceRedirect().redirect_request(request,None,302,'Found',{},'http://www.gutenberg.org/cache/epub/11/pg11.txt')
        self.assertEqual(redirect.full_url,'https://www.gutenberg.org/cache/epub/11/pg11.txt')
        with self.assertRaises(AppError):
            SourceRedirect().redirect_request(request,None,302,'Found',{},'http://localhost/private')
        with patch('novel_app.online_books.fetch',return_value=b'PK-epub') as fetch:
            download_book({'source':'wikisource','language':'zh','title':'社戲'})
        self.assertIn('page=',fetch.call_args.args[0]);self.assertNotIn('title=',fetch.call_args.args[0])

    def test_late_sample_after_delete_restore_cannot_replace_new_analysis(self):
        samples=SampleService(self.store,self.provider);samples._submit=Mock()
        task=samples.upload(self.pid,self.bid,{'name':'样本.txt','content_base64':base64.b64encode(('原文描写。'*300).encode()).decode(),'analysis_mode':'full','segment_chars':1000,'analyze':True,'apply':True,'budget':100})
        def late(passages,category,context=None):
            self.store.delete_project(self.pid,'灯下');self.store.restore_project(self.pid)
            samples.analyze(self.pid,self.bid,task['id'],{'budget':100,'apply':False})
            return self.sample_analysis(passages,category,context)
        self.provider.analyze_sample=Mock(side_effect=late)
        samples._process(self.pid,task['id'],False)
        row=samples.list(self.pid,self.bid)[0]
        self.assertEqual(row['status'],'analyzing');self.assertIsNone(row['analysis'])
        self.assertFalse(self.snap()['state'].get('style_examples'))

    def test_world_and_map_survive_project_export_import(self):
        self.start()
        package=self.store.export(self.pid,self.bid,'project')
        with self.store.connect() as db:
            before=self.store.read_state(db,self.pid,self.bid)[1]
        imported=self.store.import_package(json.loads(Path(package['path']).read_text()))
        after=self.store.snapshot(imported['project_id'],imported['branch_id'])['state']
        self.assertEqual(before['world_bible'],after['world_bible'])
        self.assertEqual(before['world_map'],after['world_map'])
        self.assertEqual(after['plans'],before['plans'])

    def test_new_book_idea_keeps_world_volume_unit_and_opening_fields(self):
        state=blank_state({'title':'城门','volume_count':1})
        idea={'characters':[{'name':'甲','location':'北城'}],'world_bible':{'overview':'边地世界'},
              'world_map':{'summary':'边城','locations':[{'id':'place_north','name':'北城','x':20,'y':30}],'routes':[]},
              'story_outline':'甲守城','ending':'城门重开',
              'volumes':[{'title':'守城','summary':'守住城门','opening':'入城','ending':'打开城门','handoff':'上京',
                          'unit':{'title':'城门','goal':'查清来客','start_state':'封闭','end_state':'开放','handoff':'来客留下信'}}],
              'opening':{'title':'来客','goal':'见到来客','pacing':'平缓转紧张','tension_curve':'2→4→2','release':'炉边对话','payoff':'确认来意','next_rhythm':'短暂平静','scenes':[]}}
        self.store._apply_idea(state,idea)
        self.assertEqual(state['world_bible']['overview'],'边地世界')
        self.assertEqual(state['volumes'][0]['handoff'],'上京')
        self.assertEqual(len(state['units']),1);self.assertEqual(state['plans'][0]['unit_id'],state['units'][0]['id'])
        self.assertEqual(state['plans'][0]['release'],'炉边对话')
        self.assertEqual(state['contract']['story_outline'],'甲守城')

    def test_outline_planning_leaves_existing_chapter_plans_and_order_alone(self):
        volume=self.snap()['state']['volumes'][0]['id']
        self.mutate('plan',{'title':'已有计划','volume_id':volume,'order':10,'pov':'','world_start':0,'world_end':1,'scenes':[]})
        with self.store.transaction() as db:
            branch,state=self.store.read_state(db,self.pid,self.bid)
            state['plans'][0]['order']=10
            self.store._commit(db,self.pid,self.bid,state,'保留旧工程中的顺序',branch['head'])
        plans=copy.deepcopy(self.snap()['state']['plans'])
        job=self.start();self.assertEqual(job['status'],'applied',job.get('error'))
        self.assertEqual(self.snap()['state']['plans'],plans)


if __name__=='__main__':unittest.main()
