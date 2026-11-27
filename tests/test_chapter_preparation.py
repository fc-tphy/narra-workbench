"""Plan publication, fresh chapter state, rhythm and paid checkpoint boundaries."""
import copy
import unittest
from unittest.mock import Mock

import test_continuation as fixture
from novel_app.logic import AppError
from novel_app.chapter_preparation import validate_preparation
from novel_app.provider import Provider
from planning_fixtures import complete_plan
from novel_app.plan_completion import validate_completion


class ChapterPreparationTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.ContinuationTests(methodName='runTest');self.h.setUp()
        self.store,self.worker,self.provider=self.h.store,self.h.worker,self.h.provider
        self.pid,self.bid=self.h.pid,self.h.bid
    def tearDown(self):self.h.tearDown()
    def mutate(self,op,data):return self.store.mutate(self.pid,self.bid,self.h.snap()['branch']['head'],op,data)

    def test_each_chapter_plan_is_visible_before_the_prose_request(self):
        original=self.provider.generate.side_effect
        def write(context,draw):
            snap=self.h.snap();plan=next(p for p in snap['state']['plans'] if p['id']==context['plan']['id'])
            validate_preparation(plan)
            self.assertEqual(snap['branch']['head'],context['base_commit'])
            self.assertEqual(plan['preparation']['chapter_seq'],context['next_chapter_seq'])
            self.assertEqual(len(snap['state']['chapters']),context['next_chapter_seq']-1)
            self.assertEqual(context['reference_status']['chapters'],context['next_chapter_seq']-1)
            self.assertEqual(context['story_planning']['current_chapter_plan']['pacing'],plan['pacing'])
            return original(context,draw)
        self.provider.generate.side_effect=write
        rid=self.h.create(max_chapters=3)['run_id'];self.h.drain()
        self.assertEqual(self.h.getrun(rid)['status'],'completed')
        self.assertEqual(len(self.h.snap()['state']['plans']),3)
        self.assertEqual(self.provider.plan_next.call_count,3)

    def test_existing_author_goal_and_id_survive_preparation(self):
        self.mutate('plan',{'id':'author-plan','volume_id':self.h.volume,'title':'作者的章名','goal':'先救伤员再追查账本','world_start':0,'world_end':1,'scenes':[]})
        self.h.create(plan_id='author-plan');self.h.drain()
        p=next(p for p in self.h.snap()['state']['plans'] if p['id']=='author-plan')
        self.assertEqual(p['goal'],'先救伤员再追查账本');self.assertEqual(p['title'],'作者的章名')
        validate_preparation(p);self.assertEqual(len(p['preparation_history']),1)
        self.assertEqual(self.provider.plan_next.call_args.args[1]['author_plan']['id'],'author-plan')

    def test_batch_enters_next_segment_using_fresh_volume_chapter_number(self):
        for i, bounds in enumerate(((1, 2), (3, 5)), 1):
            self.mutate('unit', {'id':'segment-%s'%i, 'volume_id':self.h.volume, 'title':'阶段%s'%i,
                                'seq':i, 'chapter_start':bounds[0], 'chapter_end':bounds[1],
                                'goal':'本段有独立故事', 'end_state':'本段完成目标', 'pacing':'推进与余波'})
        rid=self.h.create(max_chapters=3)['run_id'];self.h.drain()
        self.assertEqual(self.h.getrun(rid)['status'],'completed')
        for calls in (self.provider.plan_next.call_args_list,self.provider.generate.call_args_list):
            self.assertEqual([c.args[0]['story_planning']['current_unit']['id'] for c in calls],
                             ['segment-1','segment-1','segment-2'])
            self.assertEqual([c.args[0]['story_planning']['chapter_position']['volume_chapter'] for c in calls],[1,2,3])
        self.assertEqual([c['unit_id'] for c in self.h.snap()['state']['chapters']],['segment-1','segment-1','segment-2'])

    def test_planner_failure_cannot_start_prose_or_publish_half_plan(self):
        self.provider.plan_next.return_value=({'title':'只有章名'},fixture.USAGE);self.provider.plan_next.side_effect=None
        rid=self.h.create()['run_id'];self.worker.tick()
        self.assertEqual(self.h.getrun(rid)['jobs'][0]['error']['code'],'INCOMPLETE_CHAPTER_PLAN')
        self.provider.generate.assert_not_called();self.assertEqual(self.h.snap()['state']['plans'],[])

    def test_flat_or_missing_rhythm_is_rejected_before_writing(self):
        for field,value in [('title','未命名章节'),('tension_curve','3→3→3'),('tension_curve','紧张'),('release',''),('payoff','待补充')]:
            plan=complete_plan({'title':'夜路','goal':'赶路','scenes':[{'title':'山门','purpose':'出发','setting':'山门'}]});plan[field]=value
            with self.subTest(field=field,value=value),self.assertRaises(AppError):validate_preparation(plan)

    def test_single_field_generation_also_validates_the_rhythm_curve(self):
        targets=[{'key':'chapter:p:tension_curve','field':'tension_curve'}]
        for value in ('先紧后松','3→3','0→9'):
            with self.subTest(value=value),self.assertRaises(AppError):
                validate_completion({'summary':'节奏','fills':[{'key':targets[0]['key'],'value':value}]},targets)
        validate_completion({'summary':'节奏','fills':[{'key':targets[0]['key'],'value':'2→4→2'}]},targets)

    def test_author_edit_during_planning_keeps_response_without_overwriting(self):
        original=self.provider.plan_next.side_effect
        def plan(context,instruction):
            result=original(context,instruction);self.mutate('book_plan',{'story_outline':'作者刚改的主线','ending':'回乡'})
            return result
        self.provider.plan_next.side_effect=plan
        rid=self.h.create()['run_id'];self.worker.tick();job=self.h.getrun(rid)['jobs'][0]
        self.assertEqual(job['error']['code'],'STALE_HEAD');self.assertIn('planned_output',job['payload'])
        self.assertEqual(self.h.snap()['state']['contract']['story_outline'],'作者刚改的主线')
        self.provider.generate.assert_not_called();self.assertEqual(self.h.snap()['state']['plans'],[])

    def test_pause_after_planner_retains_response_and_resume_publishes_once(self):
        original=self.provider.plan_next.side_effect
        rid=self.h.create()['run_id']
        def plan(context,instruction):
            result=original(context,instruction);self.worker.control(self.pid,self.bid,rid,'pause');return result
        self.provider.plan_next.side_effect=plan;self.worker.tick()
        self.assertEqual(self.h.snap()['state']['plans'],[]);self.provider.generate.assert_not_called()
        self.worker.control(self.pid,self.bid,rid,'resume');self.h.drain()
        self.assertEqual(self.h.getrun(rid)['status'],'completed');self.provider.plan_next.assert_called_once()
        self.assertEqual(len(self.h.snap()['state']['plans']),1)

    def test_cancelled_planner_does_not_publish_or_start_prose(self):
        original=self.provider.plan_next.side_effect;rid=self.h.create()['run_id']
        def plan(context,instruction):
            result=original(context,instruction);self.worker.control(self.pid,self.bid,rid,'cancel');return result
        self.provider.plan_next.side_effect=plan;self.worker.tick()
        self.assertEqual(self.h.getrun(rid)['status'],'cancelled');self.assertEqual(self.h.snap()['state']['plans'],[])
        self.provider.generate.assert_not_called()

    def test_next_chapter_reads_saved_memory_location_time_and_unit_progress(self):
        self.mutate('character',{'id':'hero','name':'阿青','goal':'寻药','location':'山门','state_at_day':0})
        self.mutate('unit',{'id':'u','volume_id':self.h.volume,'title':'寻药','goal':'找到药草','seq':1,'status':'进行中'})
        original=self.provider.generate.side_effect
        change={'kind':'world','text':'阿青抵达渡口','entity_id':'hero','property':'location','value':'渡口','known_by':['hero'],'quote':'阿青抵达渡口。'}
        self.provider.generate.side_effect=lambda c,d:({**original(c,d)[0],'text':fixture.TEXT+'阿青抵达渡口。'},fixture.USAGE)
        self.provider.review.return_value=({**copy.deepcopy(fixture.REVIEW),'changes':[change]},fixture.USAGE)
        rid=self.h.create(max_chapters=2,plan_overrides={'pov':'hero','target_chars':100})['run_id'];self.h.drain()
        self.assertEqual(self.h.getrun(rid)['status'],'completed')
        ctx,ins=self.provider.plan_next.call_args_list[1].args
        self.assertEqual(ctx['pov_character']['location'],'渡口');self.assertEqual(ins['start_day'],1)
        self.assertEqual(ctx['reference_status']['chapters'],1);self.assertEqual(ctx['reference_status']['facts'],1)
        self.assertEqual(ctx['story_planning']['execution_progress']['units'][0]['written_chapters'],1)
        self.assertEqual(ctx['continuation_state']['latest_chapter']['seq'],1)
        self.assertEqual(self.h.snap()['current_characters'][0]['location'],'渡口')

    def test_all_generation_contexts_contain_complete_branch_information_and_rules(self):
        self.h.create(max_chapters=4);self.h.drain()
        self.mutate('style',{'id':'r','description':'对白自然','scope':'全书','priority':'review','term':''})
        context=self.store.context(self.pid,self.bid)
        for task in ('writing','planning','rewriting','model_review','style_learning'):
            with self.subTest(task=task):
                wire=Provider.prompt_context(context,task)
                self.assertNotIn('all_saved_chapters',wire)
                self.assertNotIn('planning_catalog',wire)
                self.assertEqual(wire['memory_selection']['available_chapters'],4)
                self.assertLessEqual(wire['memory_selection']['selected_chars'],wire['memory_selection']['budget_chars'])
                self.assertEqual(wire['language_rules'][0]['id'],'r')
                self.assertIn('characters',wire['story_memory']);self.assertIn('promises',wire['story_memory'])
                self.assertNotIn('reader_history_not_character_knowledge',wire)

    def test_complete_reference_does_not_mix_other_branches(self):
        original=self.h.snap();child=self.store.fork(self.pid,self.bid,original['branch']['head'],'分支')['branch_id']
        self.h.create();self.h.drain()
        context=self.store.context(self.pid,child)
        self.assertEqual(context['all_saved_chapters'],[]);self.assertEqual(context['planning_catalog']['plans'],[])

    def test_sample_learning_receives_author_method_and_language_rules(self):
        context=self.store.context(self.pid,self.bid)
        context['contract'].update(anti_ai_enabled=True,anti_ai_prompt='用船工的口吻讲故事，保留停顿。')
        context['language_rules']=[{'id':'dialogue','description':'对白写出人物身份'}]
        self.provider._request=Mock()
        self.provider.analyze_sample([{'text':'船进了港。'}],'language',context)
        system,body,task,_=self.provider._request.call_args.args
        self.assertIn(context['contract']['anti_ai_prompt'],system)
        self.assertIn('提炼可复用的写作方法',system)
        self.assertEqual(body['context']['language_rules'],context['language_rules'])
        self.assertEqual(task,'style_learning')

    def test_planning_only_changes_do_not_advance_story_time_or_facts(self):
        before=self.h.snap();self.provider.estimate=Mock(side_effect=lambda *a,**k:.001 if k.get('task')=='planning' else .1)
        rid=self.h.create(budget=.01)['run_id'];self.worker.tick();after=self.h.snap()
        self.assertEqual(self.h.getrun(rid)['jobs'][0]['error']['code'],'BUDGET_LIMIT_REACHED')
        self.assertEqual(len(after['state']['plans']),1);self.assertEqual(after['state']['world_day'],before['state']['world_day'])
        self.assertEqual(after['state']['chapters'],before['state']['chapters']);self.assertEqual(after['state']['facts'],before['state']['facts'])
