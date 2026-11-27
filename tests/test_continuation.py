from planning_fixtures import complete_plan
"""Sequential writing, saved drafts, volume goals, deletion and cached billing."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from novel_app.store import Store
from novel_app.provider import Provider
from novel_app.jobs import Worker
from novel_app.logic import AppError,count_chars,dump,uid

ROOT=Path(__file__).resolve().parents[1]
CACHE=ROOT/'.cache'/'tests'
TEXT='她将纸折好，放进衣袋。雨水淌过石阶，她沿着河岸走向山门。'*5
USAGE={'engine':'api','model':'test-model','input_tokens':100,'output_tokens':100,'cached_input_tokens':0,'cost':.001}
REVIEW={'passed':True,'summary':'场景完整，人物行动与既有剧情衔接。','issues':[],'changes':[]}

class ContinuationTests(unittest.TestCase):
    def setUp(self):
        CACHE.mkdir(parents=True,exist_ok=True)
        self.tmp=tempfile.TemporaryDirectory(dir=CACHE)
        self.store=Store(Path(self.tmp.name));self.provider=Provider(Path(self.tmp.name))
        self.provider.save({'base_url':'https://example.invalid/v1','model':'test-model','api_key':'fake','input_price':1,'output_price':1,'max_output_tokens':1000})
        self.worker=Worker(self.store,self.provider)
        p=self.store.create_project({'title':'山门','genre':'修仙','volume_count':2,'chapter_target':100,'target_chars':1000})
        self.pid,self.bid=p['project_id'],p['branch_id']
        self.volume=self.snap()['state']['volumes'][0]['id']
        self.provider.plan_next=Mock(side_effect=self.plan)
        self.provider.generate=Mock(side_effect=lambda context,dice:({'title':context['plan']['title'],'text':TEXT+str(context.get('next_chapter_seq',1)),'changes':[]},copy.deepcopy(USAGE)))
        self.provider.review=Mock(return_value=(copy.deepcopy(REVIEW),copy.deepcopy(USAGE)))
        self.provider.rewrite=Mock(return_value=({'title':'修订','text':TEXT,'changes':[]},copy.deepcopy(USAGE)))

    def tearDown(self):self.tmp.cleanup()
    def snap(self):return self.store.snapshot(self.pid,self.bid)
    def plan(self,context,instruction):
        n=instruction['chapter_seq'];day=instruction['start_day']
        return complete_plan({'title':'山门第%s章'%n,'goal':'顺着前章推进调查%s'%n,'pov':context['plan']['pov'],'world_start':day,'world_end':day+1,'scenes':[{'title':'见面%s'%n,'purpose':'寻找药草','setting':'山门','participants':[]}]}),copy.deepcopy(USAGE)
    def create(self,**extra):
        body={'idempotency_key':uid('req'),'expected_head':self.snap()['branch']['head'],'engine':'api','mode':'automatic','max_chapters':1,'budget':20,'volume_id':self.volume,'auto_plan':True,'use_dice':False}
        body.update(extra)
        return self.worker.create_run(self.pid,self.bid,body)
    def getrun(self,rid):return next(r for r in self.worker.list_runs(self.pid,self.bid) if r['id']==rid)
    def drain(self,n=40):
        for _ in range(n):
            if not self.worker.tick():break
    def draft(self):
        d=self.store.create_draft(self.pid,self.bid,{'expected_head':self.snap()['branch']['head'],'volume_id':self.volume,'title':'山门旧稿'})
        return self.store.update_draft(self.pid,self.bid,d['id'],{'version':d['version'],'text':TEXT})

    def test_large_counts_create_only_one_job_without_a_five_chapter_cap(self):
        for count in (17,1000000):
            r=self.create(max_chapters=count)
            run=self.getrun(r['run_id'])
            self.assertEqual(len(run['jobs']),1)
            self.assertEqual(run['payload']['max_chapters'],count)
            self.worker.control(self.pid,self.bid,r['run_id'],'cancel')
    def test_invalid_counts_have_clear_errors(self):
        for value in (0,-1,1.5,True,'no',float('inf')):
            with self.subTest(value=value),self.assertRaises(AppError) as e:self.create(max_chapters=value)
            self.assertEqual(e.exception.code,'INVALID_BATCH')
    def test_automatic_continuation_uses_each_preceding_formal_chapter(self):
        r=self.create(max_chapters=3);self.drain()
        run=self.getrun(r['run_id']);chapters=self.snap()['state']['chapters']
        self.assertEqual(run['status'],'completed',run['jobs'])
        self.assertEqual([c['seq'] for c in chapters],[1,2,3])
        self.assertEqual([c['title'] for c in chapters],['山门第1章','山门第2章','山门第3章'])
        self.assertEqual(len({c['id'] for c in chapters}),3)
        self.assertEqual(self.provider.plan_next.call_count,3)
        for i,args in enumerate(self.provider.plan_next.call_args_list):
            context,instruction=args.args
            self.assertEqual(instruction['chapter_seq'],i+1)
            self.assertEqual(len(context['reader_history_not_character_knowledge']),i)
            if i:self.assertIn(str(i),context['reader_history_not_character_knowledge'][-1]['text'])
        self.assertEqual(self.provider.review.call_count,3)
        self.assertEqual([len(j['payload']['attempts']) for j in run['jobs']],[3,3,3])
        self.assertEqual(run['progress']['completed_new_chapters'],3)
    def test_written_plan_is_not_reused_for_next_chapter(self):
        snap=self.snap()
        # First creation adds a user plan; automatic planning fills only the following chapter.
        self.store.mutate(self.pid,self.bid,snap['branch']['head'],'plan',{'title':'山门初见','volume_id':self.volume,'pov':snap['state']['contract']['protagonist_id'],'world_start':0,'world_end':1,'goal':'遇到药师','scenes':[]})
        plan=self.snap()['state']['plans'][0]
        r=self.create(max_chapters=2,plan_id=plan['id']);self.drain()
        self.assertEqual(self.getrun(r['run_id'])['status'],'completed')
        self.assertEqual(self.provider.plan_next.call_count,2)
        self.assertEqual(self.snap()['state']['chapters'][0]['plan_id'],plan['id'])
        self.assertNotEqual(self.snap()['state']['chapters'][1]['plan_id'],plan['id'])
    def test_volume_goal_stops_at_total_word_count_and_marks_ending(self):
        target=(count_chars(TEXT)+1)*2
        r=self.create(writing_scope='volume',volume_target_chars=target);self.drain()
        run=self.getrun(r['run_id'])
        self.assertEqual(run['status'],'completed',run['jobs'])
        self.assertIsNone(run['payload']['max_chapters'])
        self.assertEqual(len(run['jobs']),2)
        self.assertGreaterEqual(run['progress']['volume']['chars'],target)
        # Last-chapter signal is based on the requested chapter minimum.
        self.assertFalse(self.provider.generate.call_args_list[0].args[0]['plan']['volume_ending'])
        self.assertTrue(all(c['volume_id']==self.volume for c in self.snap()['state']['chapters']))
    def test_volume_ending_flag_reaches_writer_and_reviewer(self):
        r=self.create(writing_scope='volume',volume_target_chars=100);self.drain()
        self.assertEqual(self.getrun(r['run_id'])['status'],'completed')
        self.assertTrue(self.provider.plan_next.call_args.args[1]['volume_ending'])
        self.assertTrue(self.provider.generate.call_args.args[0]['plan']['volume_ending'])
        self.assertTrue(self.provider.review.call_args.args[0]['plan']['volume_ending'])
    def test_already_full_volume_does_not_start_a_paid_call(self):
        self.create();self.drain();before=self.provider.generate.call_count
        r=self.create(writing_scope='volume',volume_target_chars=100)
        self.assertEqual(r['status'],'completed')
        self.drain();self.assertEqual(self.provider.generate.call_count,before)
        self.assertEqual(self.getrun(r['run_id'])['jobs'],[])
    def test_current_draft_is_saved_before_new_counted_chapters(self):
        d=self.draft()
        r=self.create(max_chapters=2,initial_draft_id=d['id'],initial_draft_version=d['version']);self.drain()
        run=self.getrun(r['run_id'])
        self.assertEqual(run['status'],'completed',run['jobs'])
        self.assertEqual([j['seq'] for j in run['jobs']],[0,1,2])
        self.assertEqual(self.provider.generate.call_count,2)
        chapters=self.snap()['state']['chapters']
        self.assertEqual(len(chapters),3)
        self.assertEqual(chapters[0]['id'],d['chapter_id'])
        self.assertEqual(self.store.revision(self.pid,self.bid,chapters[0]['revision_id'])['text'],TEXT)
        self.assertIn(TEXT,self.provider.plan_next.call_args_list[0].args[0]['reader_history_not_character_knowledge'][-1]['text'])
    def test_stale_initial_draft_is_rejected_before_any_model_call(self):
        d=self.draft()
        with self.assertRaises(AppError) as e:self.create(initial_draft_id=d['id'],initial_draft_version=d['version']-1)
        self.assertEqual(e.exception.code,'STALE_DRAFT')
        self.provider.generate.assert_not_called()
    def test_continuation_supersedes_old_waiting_job_without_regenerating_it(self):
        old=self.create(mode='collaborative',max_chapters=3);self.worker.tick()
        job=self.getrun(old['run_id'])['jobs'][0];d=self.store.draft(self.pid,self.bid,job['payload']['draft_id'])
        new=self.create(initial_draft_id=d['id'],initial_draft_version=d['version']);self.drain()
        self.assertEqual(self.getrun(old['run_id'])['status'],'cancelled')
        self.assertEqual(self.getrun(new['run_id'])['status'],'completed')
        self.assertEqual(self.provider.generate.call_count,2)
    def test_waiting_collaborative_task_can_resume_as_automatic(self):
        r=self.create(mode='collaborative',max_chapters=2);self.worker.tick()
        self.assertEqual(self.getrun(r['run_id'])['jobs'][0]['status'],'awaiting_accept')
        self.worker.control(self.pid,self.bid,r['run_id'],'resume',options={'mode':'automatic','auto_plan':True});self.drain()
        self.assertEqual(self.getrun(r['run_id'])['status'],'completed')
        self.assertEqual(self.provider.generate.call_count,2)
        self.assertEqual(len(self.snap()['state']['chapters']),2)
    def test_delete_keeps_formal_text_drafts_usage_and_prevents_resume(self):
        r=self.create(max_chapters=2);self.worker.tick()
        self.worker.tick();run=self.getrun(r['run_id'])
        chapters=copy.deepcopy(self.snap()['state']['chapters']);dids=[j['payload']['draft_id'] for j in run['jobs']]
        totals=self.worker.usage_totals(self.pid,self.bid)
        self.worker.delete_run(self.pid,self.bid,r['run_id'])
        self.assertEqual(self.worker.list_runs(self.pid,self.bid),[])
        self.assertEqual(self.snap()['state']['chapters'],chapters)
        for did in dids:self.assertIsNotNone(self.store.draft(self.pid,self.bid,did))
        self.assertEqual(self.worker.usage_totals(self.pid,self.bid),totals)
        with self.assertRaises(AppError) as e:self.worker.control(self.pid,self.bid,r['run_id'],'resume')
        self.assertEqual(e.exception.code,'RUN_FINISHED')
        self.worker.recover();self.drain()
        self.assertEqual(len(self.snap()['state']['chapters']),2)
    def test_delete_during_model_call_keeps_late_draft_without_committing(self):
        r=self.create(max_chapters=3)
        def generate(context,dice):
            self.worker.delete_run(self.pid,self.bid,r['run_id'])
            return {'title':'晚到章节','text':TEXT,'changes':[]},copy.deepcopy(USAGE)
        self.provider.generate.side_effect=generate
        self.worker.tick();self.worker.recover();self.drain()
        self.assertEqual(self.worker.list_runs(self.pid,self.bid),[])
        self.assertEqual(len(self.snap()['state']['chapters']),0)
        self.assertEqual(len(self.snap()['drafts']),1)
        with self.store.connect() as db:
            self.assertEqual(db.execute('SELECT status FROM runs WHERE id=?',(r['run_id'],)).fetchone()['status'],'deleted')
            self.assertEqual(db.execute('SELECT status FROM jobs WHERE run_id=?',(r['run_id'],)).fetchone()['status'],'cancelled')
    def test_delete_cannot_cross_project_scope(self):
        r=self.create();other=self.store.create_project({'title':'别的作品'})
        with self.assertRaises(AppError):self.worker.delete_run(other['project_id'],other['branch_id'],r['run_id'])
        self.assertEqual(len(self.worker.list_runs(self.pid,self.bid)),1)
    def test_cached_usage_uses_conservative_ordinary_input_rate(self):
        u=self.provider.price_usage({'engine':'api','input_tokens':1000,'output_tokens':2000,'cached_input_tokens':600,'cost':None})
        self.assertAlmostEqual(u['cost'],.003)
        self.assertTrue(u['cost_is_estimate'])
        self.provider.save({'cached_input_price':.1})
        u=self.provider.price_usage({'input_tokens':1000,'output_tokens':2000,'cached_input_tokens':600,'cost':None})
        self.assertAlmostEqual(u['cost'],.00246)
        self.assertFalse(u.get('cost_is_estimate',False))
    def test_real_missing_usage_stays_unknown(self):
        for raw in ({'cost':None,'input_tokens':None,'output_tokens':20},{'cost':None,'input_tokens':20,'output_tokens':None}):
            self.assertIsNone(self.provider.price_usage(raw)['cost'])
    def test_historical_cache_block_resumes_without_regenerating_first_draft(self):
        r=self.create(mode='collaborative',max_chapters=2);self.worker.tick()
        run=self.getrun(r['run_id']);job=run['jobs'][0];p=job['payload']
        # Simulate the prior version stopping between writing and reviewing.
        p['attempts']=p['attempts'][:2]
        for attempt in p['attempts']:attempt['usage'].update(cost=None,cached_input_tokens=40)
        p['usage'].update(cost=None)
        with self.store.transaction() as db:
            db.execute("UPDATE jobs SET status='blocked',error=?,payload=? WHERE id=?",(dump({'code':'UNKNOWN_COST','message':'费用未知'}),dump(p),job['id']))
            db.execute("UPDATE runs SET status='paused' WHERE id=?",(r['run_id'],))
        derived=self.getrun(r['run_id'])['jobs'][0]['payload']['usage']
        self.assertIsNotNone(derived['cost']);self.assertTrue(derived['cost_is_estimate'])
        # Recreate the Worker to check persisted run recovery.
        self.worker=Worker(self.store,self.provider)
        self.worker.control(self.pid,self.bid,r['run_id'],'resume',options={'mode':'automatic','auto_plan':True});self.drain()
        self.assertEqual(self.getrun(r['run_id'])['status'],'completed')
        self.assertEqual(self.provider.generate.call_count,2)
    def test_repricing_preserves_author_reconciled_cost(self):
        r=self.create(mode='collaborative');self.worker.tick();j=self.getrun(r['run_id'])['jobs'][0]
        self.worker.reconcile_usage(self.pid,self.bid,j['id'],{'confirmed_cost':12,'reason':'账单已核对'})
        self.worker.reprice_run(r['run_id'])
        self.assertEqual(self.getrun(r['run_id'])['jobs'][0]['payload']['usage']['cost'],12)
    def test_compact_runs_omit_paid_raw_text_but_keep_summary_and_full_storage(self):
        r=self.create();self.worker.tick()
        full=self.getrun(r['run_id'])['jobs'][0]
        compact=self.worker.list_runs(self.pid,self.bid,compact=True)[0]['jobs'][0]
        self.assertIn('output',full['payload']);self.assertIn('planned_output',full['payload'])
        self.assertNotIn('output',compact['payload']);self.assertNotIn('quality_history',compact['payload'])
        self.assertIn('draft_id',compact['payload']);self.assertIn('generated_plan',compact['payload'])
        self.assertEqual(compact['payload']['usage'],full['payload']['usage'])

    def test_planning_response_is_reused_after_budget_pause(self):
        self.provider.estimate=Mock(side_effect=lambda *args,**kwargs:.001 if kwargs.get('task')=='planning' else .003)
        r=self.create(budget=.002);self.worker.tick()
        run=self.getrun(r['run_id'])
        self.assertEqual(run['jobs'][0]['error']['code'],'BUDGET_LIMIT_REACHED')
        self.assertIn('generated_plan',run['jobs'][0]['payload'])
        self.provider.generate.assert_not_called()
        self.worker.control(self.pid,self.bid,r['run_id'],'resume',budget=20);self.drain()
        self.assertEqual(self.getrun(r['run_id'])['status'],'completed')
        self.assertEqual(self.provider.plan_next.call_count,1)
        self.assertEqual(self.provider.generate.call_count,1)

    def test_unknown_upstream_token_counts_still_pause_without_duplicate_writing(self):
        self.provider.generate.side_effect=None
        self.provider.generate.return_value=({'title':'山门','text':TEXT,'changes':[]},{'engine':'api','model':'test-model','input_tokens':None,'output_tokens':100,'cost':None})
        r=self.create();self.worker.tick()
        run=self.getrun(r['run_id']);self.assertEqual(run['jobs'][0]['error']['code'],'UNKNOWN_COST')
        self.worker.control(self.pid,self.bid,r['run_id'],'resume');self.worker.tick()
        self.assertEqual(self.provider.generate.call_count,1)
        self.assertEqual(self.getrun(r['run_id'])['jobs'][0]['error']['code'],'UNKNOWN_COST')

    def test_old_auto_plan_false_cannot_skip_required_new_chapter_planning(self):
        r=self.create(max_chapters=2,auto_plan=False);self.drain()
        run=self.getrun(r['run_id'])
        self.assertEqual(run['status'],'completed')
        self.assertEqual(self.provider.generate.call_count,2)
        self.assertEqual(self.provider.plan_next.call_count,2)
        self.assertEqual(len(self.snap()['state']['plans']),2)

    def test_volume_progress_does_not_count_another_volume(self):
        other=self.snap()['state']['volumes'][1]['id']
        self.create(volume_id=other);self.drain()
        r=self.create(writing_scope='volume',volume_target_chars=100);self.drain()
        run=self.getrun(r['run_id'])
        self.assertEqual(run['status'],'completed')
        self.assertEqual(len(run['jobs']),1)
        self.assertEqual(run['progress']['volume']['chapters'],1)
        self.assertEqual(self.provider.generate.call_count,2)

    def test_invalid_volume_goals_are_rejected(self):
        for value in (0,-1,1.2,True,'bad'):
            with self.subTest(value=value),self.assertRaises(AppError) as e:self.create(writing_scope='volume',volume_target_chars=value)
            self.assertEqual(e.exception.code,'INVALID_TARGET')

    def test_deleted_during_review_never_adopts_the_chapter(self):
        r=self.create(max_chapters=2)
        def review(*args):
            self.worker.delete_run(self.pid,self.bid,r['run_id'])
            return copy.deepcopy(REVIEW),copy.deepcopy(USAGE)
        self.provider.review.side_effect=review
        self.worker.tick();self.drain()
        self.assertEqual(self.snap()['state']['chapters'],[])
        self.assertEqual(len(self.snap()['drafts']),1)
        self.assertEqual(self.worker.list_runs(self.pid,self.bid),[])

if __name__=='__main__':unittest.main()
