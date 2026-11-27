"""Durable discovery, cumulative costs and top-ups during live checkpoints."""
import copy
import json
import unittest
from unittest.mock import Mock, patch
import test_prose_policy as fixture
import test_story_workspace as story_fixture
import test_plan_completion as planning_fixture
from novel_app.logic import AppError, dump, uid, now
from novel_app.task_budget import budget_summary
from novel_app.task_center import TaskCenter
from novel_app.ideas import IdeaService
from novel_app.samples import SampleService
from novel_app.plan_completion import PlanningService
from novel_app.story_workspace import StoryWorkspaceService


class TaskCenterTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.ProsePolicyTests(methodName='runTest'); self.h.setUp()
        self.store,self.provider,self.worker=self.h.store,self.h.provider,self.h.worker
        self.pid,self.bid=self.h.pid,self.h.bid
        self.ideas=IdeaService(self.store,self.provider);self.samples=SampleService(self.store,self.provider)
        self.planning=PlanningService(self.store,self.provider);self.story=StoryWorkspaceService(self.store,self.provider)
        self.center=TaskCenter(self.store,self.worker,self.ideas,self.samples,self.planning,self.story)
    def tearDown(self):self.h.tearDown()
    def insert(self,kind,status='running',**extra):
        task_id=uid(kind);p={'budget':1,'branch_id':self.bid,**extra}
        with self.store.transaction() as db:
            if kind=='run':db.execute('INSERT INTO runs VALUES(?,?,?,?,?,?,?,?)',(task_id,self.pid,self.bid,uid('key'),'hash',dump(p),status,now()))
            elif kind=='idea':db.execute('INSERT INTO idea_jobs VALUES(?,?,?,?,?,?,?)',(task_id,uid('key'),'hash',status,dump(p),now(),now()))
            elif kind=='sample':
                db.execute('INSERT OR IGNORE INTO sample_files VALUES(?,?)',('test-hash',b'test'))
                db.execute('INSERT INTO style_samples VALUES(?,?,?,?,?,?,?,?,?)',(task_id,self.pid,'language','sample.txt','test-hash',dump(p),status,now(),now()))
            else:
                table='story_jobs' if kind=='story' else 'planning_jobs'
                db.execute('INSERT INTO '+table+' VALUES(?,?,?,?,?,?,?,?,?)',(task_id,self.pid,self.bid,uid('key'),'hash',status,dump(p),now(),now()))
        return task_id,p
    def rows(self):return self.center.list(self.pid,self.bid)['tasks']

    def test_all_categories_are_found_with_an_empty_ui_cache(self):
        for kind in ('run','story','planning','sample','idea'):self.insert(kind,model_routes={'secret':'never expose'},context={'huge':'source'})
        tasks=self.rows();self.assertEqual({r['kind'] for r in tasks},{'run','story','planning','sample','idea'})
        self.assertNotIn('never expose',dump(tasks));self.assertNotIn('context',dump(tasks))
        self.assertEqual(len(self.center.list(None,None)['tasks']),1)

    def test_top_up_all_types_keeps_status_progress_usage_and_head(self):
        head=self.h.snap()['branch']['head']
        for kind in ('run','story','planning','sample','idea'):
            task_id,p=self.insert(kind,step=11,output={'text':'保留文字'},usage={'cost':.25})
            self.center.increase(self.pid,self.bid,kind,task_id,3)
            with self.store.connect() as db:row,saved=self.center._row(db,self.pid,self.bid,kind,task_id)
            self.assertEqual(saved['step'],11);self.assertEqual(saved['output'],p['output']);self.assertEqual(row['status'],'running')
            self.assertEqual(saved['usage'],p['usage']);self.assertEqual(saved['budget'],3)
            self.center.increase(self.pid,self.bid,kind,task_id,3)
            with self.store.connect() as db:_,saved=self.center._row(db,self.pid,self.bid,kind,task_id)
            self.assertEqual(len(saved['budget_updates']),1)
        self.assertEqual(self.h.snap()['branch']['head'],head)

    def test_invalid_lower_and_cross_scope_updates_are_rejected(self):
        task_id,_=self.insert('story')
        for value in (0,-1,float('nan'),float('inf'),True,'2',.5):
            with self.assertRaises(AppError):self.center.increase(self.pid,self.bid,'story',task_id,value)
        other=self.store.create_project({'title':'另一部'})
        with self.assertRaises(AppError):self.center.increase(other['project_id'],other['branch_id'],'story',task_id,10)
        self.assertEqual(self.rows()[0]['budget']['limit'],1)

    def test_cost_summary_keeps_unknown_estimates_reservations_and_reconciliation_distinct(self):
        p={'budget':10,'attempts':[{'usage':{'cost':2}},{'usage':{'cost':3,'cost_is_estimate':True}},{'usage':{'cost':None},'reservation':4}], 'active_call':{'reserved_cost':1}}
        b=budget_summary(p);self.assertEqual((b['spent'],b['estimated'],b['reserved'],b['unknown_calls'],b['remaining']),(5,3,1,1,None))
        p.update(reconciled_attempt_count=3,reconciled_usage={'cost':6})
        b=budget_summary(p);self.assertEqual((b['spent'],b['reserved'],b['remaining']),(6,1,3))
        p['active_call']=False;self.assertEqual(budget_summary(p)['reserved'],0)

    def test_removed_tasks_stay_in_usage_totals(self):
        self.insert('idea','completed',usage={'cost':.4})
        self.insert('sample','archived',usage={'cost':.3})
        data=self.center.list(self.pid,self.bid);self.assertEqual(len(data['tasks']),1);self.assertAlmostEqual(data['totals']['spent'],.7)

    def test_stopped_legacy_calls_have_no_active_reservation_and_keep_known_cost(self):
        self.insert('planning','result_unknown',usage={'cost':.4},active_call=True,reserved_cost=.2)
        b=self.rows()[0]['budget']
        self.assertEqual(b['spent'],.4);self.assertEqual(b['reserved'],0);self.assertEqual(b['unknown_calls'],1);self.assertIsNone(b['remaining'])

    def test_sample_excerpt_budget_is_cumulative_across_retries(self):
        task_id,p=self.insert('sample','analyzing',budget=1,processing_id='p',passages=['文'],attempts=[{'usage':{'cost':.9}}])
        self.provider.estimate=Mock(return_value=.2);self.provider.analyze_sample=Mock()
        with self.assertRaises(AppError) as caught:self.samples._analyze(self.pid,task_id,'language',p)
        self.assertEqual(caught.exception.code,'BUDGET_LIMIT_REACHED');self.provider.analyze_sample.assert_not_called()

    def test_idea_checkpoint_cannot_overwrite_a_top_up(self):
        task_id,p=self.insert('idea',field='title')
        self.center.increase(self.pid,self.bid,'idea',task_id,4)
        p['output']={'title':'新书名'};self.ideas._save(task_id,p,'completed')
        self.assertEqual(self.ideas.get(task_id)['budget'],4)
        self.assertEqual(len(self.ideas.get(task_id)['budget_updates']),1)

    def test_sample_download_and_finish_checkpoints_keep_concurrent_budget(self):
        task_id,p=self.insert('sample','processing',processing_id='first',download_pending=True)
        self.center.increase(self.pid,self.bid,'sample',task_id,5)
        self.samples._download_checkpoint(self.pid,task_id,p)
        self.assertEqual(p['budget'],5)
        stale=copy.deepcopy(p);self.center.increase(self.pid,self.bid,'sample',task_id,6)
        self.samples._sample_checkpoint(self.pid,task_id,stale)
        self.center.increase(self.pid,self.bid,'sample',task_id,7)
        self.samples._finish_processing(self.pid,task_id,stale,'ready')
        self.assertEqual(self.rows()[0]['budget']['limit'],7)

    def test_writing_budget_boundary_reads_new_limit_without_new_job(self):
        task_id,p=self.insert('run',budget=.001,engine='api')
        self.provider.estimate=Mock(return_value=.1)
        self.center.increase(self.pid,self.bid,'run',task_id,2)
        self.assertEqual(self.worker._budget_check({'id':task_id},p,{}),.1)
        self.assertEqual(p['budget'],2)

    def test_full_learning_top_up_inside_first_call_preserves_each_segment(self):
        task_id,p=self.insert('sample','analyzing',budget=.02,processing_id='p',text='文'*2100,segment_chars=1000,analysis_mode='full')
        self.provider.estimate=Mock(return_value=.01)
        calls=[]
        def analyze(*args,**kwargs):
            calls.append(args)
            if len(calls)==1:self.center.increase(self.pid,self.bid,'sample',task_id,.1)
            return {'techniques':[{'quote':'文'}]}, {'cost':.009,'input_tokens':2,'output_tokens':3}
        self.provider.analyze_sample=Mock(side_effect=analyze)
        _,usage=self.samples._analyze_full(self.pid,task_id,'language',p)
        self.assertEqual(len(calls),4);self.assertEqual(len(p['segment_analyses']),3)
        self.assertEqual(p['budget'],.1);self.assertAlmostEqual(usage['cost'],.036)

    def test_delete_all_stopped_categories_preserves_results_costs_and_formal_state(self):
        before=self.h.snap()
        for kind in ('run','story','planning','sample','idea'):
            with self.subTest(kind=kind):
                task_id,p=self.insert(kind,'completed',targets=[],step=2,output={'text':'保留规划'},analysis={'summary':'保留学习'},attempts=[{'usage':{'cost':.25,'input_tokens':12,'output_tokens':8}}])
                if kind=='run':
                    with self.store.transaction() as db:
                        db.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?)',(uid('job'),task_id,1,'completed','completed',dump({'attempts':p['attempts']}),None,now()))
                totals=self.center.list(self.pid,self.bid)['totals']
                self.assertTrue(self.center.detail(self.pid,self.bid,kind,task_id)['can_delete'])
                for _ in range(2):self.assertTrue(self.center.delete(self.pid,self.bid,kind,task_id)['usage_preserved'])
                after=self.center.list(self.pid,self.bid)
                self.assertNotIn(task_id,[r['id'] for r in after['tasks']]);self.assertEqual(after['totals'],totals)
                with self.store.connect() as db:
                    row,saved=self.center._row(db,self.pid,self.bid,kind,task_id,allow_removed=True)
                self.assertEqual(saved['output'],p['output']);self.assertEqual(saved['attempts'],p['attempts'])
                self.assertEqual(row['status'],'completed' if kind=='sample' else 'deleted')
                with self.assertRaises(AppError):self.center.detail(self.pid,self.bid,kind,task_id)
                with self.assertRaises(AppError):self.center.resume(self.pid,self.bid,kind,task_id)
                with self.assertRaises(AppError):self.center.increase(self.pid,self.bid,kind,task_id,2)
        self.assertEqual(self.h.snap()['state'],before['state']);self.assertEqual(self.h.snap()['branch']['head'],before['branch']['head'])
        self.assertEqual(self.story.list(self.pid,self.bid),[]);self.assertEqual(self.planning.list(self.pid,self.bid),[])

    def test_running_download_learning_and_queued_tasks_cannot_be_deleted(self):
        for kind,status in [('run','running'),('run','queued'),('story','running'),('planning','running'),('idea','running'),('sample','processing'),('sample','analyzing')]:
            with self.subTest(kind=kind,status=status):
                task_id,p=self.insert(kind,status)
                self.assertFalse(self.center.detail(self.pid,self.bid,kind,task_id)['can_delete'])
                with self.assertRaises(AppError) as caught:self.center.delete(self.pid,self.bid,kind,task_id)
                self.assertEqual(caught.exception.code,'TASK_BUSY')
                with self.store.connect() as db:
                    row,saved=self.center._row(db,self.pid,self.bid,kind,task_id)
                    self.assertFalse(db.execute('SELECT 1 FROM task_record_deletions WHERE task_id=?',(task_id,)).fetchone())
                self.assertEqual(row['status'],status);self.assertEqual(saved,p)

    def test_delete_rechecks_status_after_a_stale_list_and_pause_during_call(self):
        task_id,_=self.insert('run','paused')
        self.assertTrue(self.center.detail(self.pid,self.bid,'run',task_id)['can_delete'])
        with self.store.transaction() as db:
            job_id=uid('job')
            db.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?)',(job_id,task_id,1,'reviewing','reviewing',dump({}),None,now()))
        with self.assertRaises(AppError) as caught:self.center.delete(self.pid,self.bid,'run',task_id)
        self.assertEqual(caught.exception.code,'TASK_BUSY')
        self.assertFalse(self.center.detail(self.pid,self.bid,'run',task_id)['can_delete'])
        with self.store.transaction() as db:db.execute("UPDATE jobs SET status='paused' WHERE id=?",(job_id,))
        self.assertTrue(self.center.detail(self.pid,self.bid,'run',task_id)['can_delete'])
        with self.store.transaction() as db:db.execute("UPDATE runs SET status='running' WHERE id=?",(task_id,))
        with self.assertRaises(AppError):self.center.delete(self.pid,self.bid,'run',task_id)

    def test_delete_checks_project_and_branch_even_for_already_removed_records(self):
        other=self.store.create_project({'title':'另一部'})
        branch=self.store.fork(self.pid,self.bid,self.h.snap()['branch']['head'],'另一个分支')['branch_id']
        for kind in ('run','story','planning','sample'):
            task_id,_=self.insert(kind,'failed')
            for pid,bid in [(other['project_id'],other['branch_id']),(self.pid,branch)]:
                with self.assertRaises(AppError) as caught:self.center.delete(pid,bid,kind,task_id)
                self.assertEqual(caught.exception.code,'NOT_FOUND')
            self.center.delete(self.pid,self.bid,kind,task_id)
            with self.assertRaises(AppError):self.center.delete(other['project_id'],other['branch_id'],kind,task_id)
        with self.assertRaises(AppError):self.center.delete(self.pid,self.bid,'invalid','id')

    def test_completed_sample_remains_in_library_and_new_analysis_reappears(self):
        task_id,p=self.insert('sample','ready',analysis={'summary':'已学习的写法'},passages=['小说正文'],processing_id='old')
        self.samples._submit=Mock()
        before=self.samples.list(self.pid,self.bid)
        self.center.delete(self.pid,self.bid,'sample',task_id)
        self.assertEqual(self.samples.list(self.pid,self.bid),before)
        # A final checkpoint cannot resurrect the removed history entry.
        self.samples._finish_processing(self.pid,task_id,p,'ready')
        self.assertNotIn(task_id,[r['id'] for r in self.rows()])
        self.samples.analyze(self.pid,self.bid,task_id,{'apply':False})
        row=next(r for r in self.rows() if r['id']==task_id)
        self.assertEqual(row['status'],'analyzing');self.assertFalse(row['can_delete']);self.samples._submit.assert_called_once()
        with self.store.connect() as db:
            self.assertEqual(db.execute('SELECT data FROM sample_files WHERE hash=?',('test-hash',)).fetchone()[0],b'test')

    def test_removed_download_reappears_only_after_explicit_resume(self):
        task_id,_=self.insert('sample','failed',download_pending=True,processing_id='old')
        self.samples._submit=Mock()
        self.center.delete(self.pid,self.bid,'sample',task_id)
        self.assertEqual(self.rows(),[])
        self.samples.resume_download(self.pid,self.bid,task_id)
        self.assertEqual(self.rows()[0]['status'],'processing');self.samples._submit.assert_called_once()

    def test_deleted_story_cannot_be_revived_by_old_cancel_or_checkpoint(self):
        task_id,p=self.insert('story','paused')
        self.center.delete(self.pid,self.bid,'story',task_id)
        with self.assertRaises(AppError):self.story.control(self.pid,self.bid,task_id,'cancel',{})
        with self.assertRaises(AppError):self.story.save(self.pid,self.bid,task_id,p,'running')
        self.assertEqual(self.rows(),[])

    def test_reset_clears_task_tombstones_together_with_history(self):
        task_id,_=self.insert('idea','failed');self.center.delete(None,None,'idea',task_id)
        result=self.store.reset_workspace()
        self.assertEqual(result['cleared_records']['task_record_deletions'],1)
        with self.store.connect() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM task_record_deletions').fetchone()[0],0)


class TaskBudgetExecutionTests(unittest.TestCase):
    def test_story_top_up_during_call_is_used_by_later_stages_and_final_save(self):
        h=story_fixture.StoryWorkspaceTests(methodName='runTest');h.setUp()
        try:
            center=TaskCenter(h.store,h.h.worker,None,None,None,h.service)
            def output(*args):
                task_id=h.service.list(h.pid,h.bid,compact=True)[0]['id']
                center.increase(h.pid,h.bid,'story',task_id,1)
                return h.output(*args)
            h.provider.complete_planning.side_effect=output
            job=h.start(budget=.011,auto_apply=False)
            self.assertEqual(job['status'],'completed',job.get('error'));self.assertEqual(job['budget'],1)
            self.assertEqual(job['step'],len(job['stages']));self.assertGreater(job['step'],2)
        finally:h.tearDown()

    def test_planning_budget_pause_resumes_original_task_and_preserves_ledger(self):
        h=planning_fixture.PlanCompletionTests(methodName='runTest');h.setUp()
        try:
            center=TaskCenter(h.store,h.h.worker,None,None,h.service,None)
            body={'idempotency_key':uid('key'),'scope':'volume','target_id':h.vol,'expected_head':h.snap()['branch']['head'],'budget':1,'auto_apply':False}
            task_id=h.service.start(h.pid,h.bid,body)['id']
            h.provider.estimate=Mock(return_value=2)
            h.service._run(h.pid,h.bid,task_id)
            self.assertEqual(h.service.get(h.pid,h.bid,task_id)['error']['code'],'BUDGET_LIMIT_REACHED')
            center.increase(h.pid,h.bid,'planning',task_id,5)
            center.resume(h.pid,h.bid,'planning',task_id)
            h.service._run(h.pid,h.bid,task_id)
            job=h.service.get(h.pid,h.bid,task_id)
            self.assertEqual(job['status'],'completed',job.get('error'));self.assertEqual(job['budget'],5)
            self.assertEqual(len(h.service.list(h.pid,h.bid)),1);self.assertTrue(job['output'])
        finally:h.tearDown()
