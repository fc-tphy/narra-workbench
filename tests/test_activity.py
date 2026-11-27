from planning_fixtures import complete_plan
"""Workspace activity is read-only and uses actual manuscript chapter numbers."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from novel_app.store import Store
from novel_app.provider import Provider
from novel_app.jobs import Worker
from novel_app.logic import AppError,uid,dump,count_chars

ROOT=Path(__file__).resolve().parents[1]
TEXT='她推开院门，雨水顺着袖口滴下来。山路尽头有人等着，她把药篓换到左肩。'*4
USAGE={'engine':'api','model':'test-model','input_tokens':100,'output_tokens':100,'cost':.001}
REVIEW={'passed':True,'summary':'前后衔接完整。','issues':[],'changes':[]}

class ActivityTests(unittest.TestCase):
    def setUp(self):
        cache=ROOT/'.cache/tests';cache.mkdir(parents=True,exist_ok=True)
        self.tmp=tempfile.TemporaryDirectory(dir=cache)
        self.store=Store(Path(self.tmp.name));self.provider=Provider(Path(self.tmp.name));self.worker=Worker(self.store,self.provider)
        self.provider.save({'base_url':'https://example.invalid/v1','model':'test-model','api_key':'fake','input_price':1,'output_price':1,'max_output_tokens':1000})
        p=self.store.create_project({'title':'山路','volume_count':1,'chapter_target':100,'target_chars':1000});self.pid,self.bid=p['project_id'],p['branch_id']
        self.vid=self.snap()['state']['volumes'][0]['id']
        self.provider.plan_next=Mock(side_effect=self.plan)
        self.provider.generate=Mock(side_effect=lambda c,d:({'title':c['plan']['title'],'text':TEXT,'changes':[]},copy.deepcopy(USAGE)))
        self.provider.review=Mock(return_value=(copy.deepcopy(REVIEW),copy.deepcopy(USAGE)))
    def tearDown(self):self.tmp.cleanup()
    def snap(self):return self.store.snapshot(self.pid,self.bid)
    def plan(self,context,instruction):
        return complete_plan({'title':'新章%s'%instruction['chapter_seq'],'goal':'接续山路的事','pov':context['plan']['pov'],'world_start':instruction['start_day'],'world_end':instruction['start_day']+1,'scenes':[{'title':'山路','purpose':'相见','setting':'院门','participants':[]}]}),copy.deepcopy(USAGE)
    def create(self,**extra):
        data={'idempotency_key':uid('req'),'expected_head':self.snap()['branch']['head'],'engine':'api','mode':'automatic','auto_plan':True,'max_chapters':1,'volume_id':self.vid,'budget':10,'use_dice':False};data.update(extra)
        return self.worker.create_run(self.pid,self.bid,data)['run_id']
    def drain(self):
        for _ in range(15):
            if not self.worker.tick():break
    def activity(self,rid=None):
        data=self.worker.activity(self.pid,self.bid)
        return next(r for r in data['runs'] if r['id']==rid) if rid else data
    def first_chapter(self):self.create();self.drain()

    def test_empty_workspace_has_explicit_idle_summary(self):
        data=self.activity()
        self.assertEqual(data['runs'],[]);self.assertEqual(data['pending_count'],0)
        self.assertEqual(data['head'],self.snap()['branch']['head'])

    def test_queued_first_job_uses_next_formal_chapter_number(self):
        self.first_chapter();rid=self.create(max_chapters=5)
        run=self.activity(rid)
        self.assertEqual(run['current_job']['seq'],1)
        self.assertEqual(run['current_job']['chapter']['seq'],2)
        self.assertIsNone(run['current_job']['chapter']['chars'])
        self.assertEqual(run['progress']['requested_new_chapters'],5)

    def test_planning_writing_and_review_expose_the_same_actual_chapter(self):
        self.first_chapter();rid=self.create(max_chapters=3);observed=[]
        def planning(context,instruction):
            run=self.activity(rid);observed.append(run['current_job'])
            return self.plan(context,instruction)
        def writing(context,dice):
            run=self.activity(rid);observed.append(run['current_job'])
            return {'title':context['plan']['title'],'text':TEXT,'changes':[]},copy.deepcopy(USAGE)
        def review(*args):
            run=self.activity(rid);observed.append(run['current_job'])
            return copy.deepcopy(REVIEW),copy.deepcopy(USAGE)
        self.provider.plan_next.side_effect=planning;self.provider.generate.side_effect=writing;self.provider.review.side_effect=review
        self.worker.tick()
        self.assertEqual([j['phase'] for j in observed],['planning','writing','reviewing'])
        self.assertEqual([j['chapter']['seq'] for j in observed],[2,2,2])
        self.assertEqual(observed[1]['chapter']['title'],'新章2')
        self.assertIsNone(observed[1]['chapter']['chars'])
        self.assertEqual(observed[2]['chapter']['chars'],count_chars(TEXT))
        self.assertTrue(observed[2]['chapter']['draft_id'])
        self.assertEqual(self.activity(rid)['progress']['completed_new_chapters'],1)

    def test_next_job_advances_chapter_without_resetting_to_batch_sequence(self):
        self.first_chapter();rid=self.create(max_chapters=3)
        self.worker.tick();self.worker.tick()
        run=self.activity(rid)
        self.assertEqual(run['current_job']['seq'],2)
        self.assertEqual(run['current_job']['chapter']['seq'],3)
        self.assertEqual(run['progress']['completed_new_chapters'],2)

    def test_saved_chapter_identity_is_used_before_a_draft_exists(self):
        rid=self.create();job=self.worker.list_runs(self.pid,self.bid)[0]['jobs'][0]
        self.worker.save_payload(job['id'],{'chapter':{'seq':12,'title':'已冻结标题','volume_id':self.vid,'target_chars':2300}})
        run=self.activity(rid)
        self.assertEqual(run['current_job']['chapter']['seq'],12)
        self.assertEqual(run['current_job']['chapter']['title'],'已冻结标题')

    def test_legacy_draft_identity_and_word_count_need_no_payload_migration(self):
        self.first_chapter();rid=self.create(mode='collaborative');self.worker.tick()
        job=next(r for r in self.worker.list_runs(self.pid,self.bid) if r['id']==rid)['jobs'][0]
        payload=job['payload'];payload.pop('chapter',None)
        with self.store.transaction() as db:db.execute('UPDATE jobs SET payload=? WHERE id=?',(dump(payload),job['id']))
        run=self.activity(rid)
        self.assertEqual(run['current_job']['chapter']['seq'],2)
        self.assertEqual(run['current_job']['chapter']['chars'],count_chars(TEXT))
        self.assertEqual(run['current_job']['status'],'awaiting_accept')

    def test_budget_pause_includes_actionable_error_and_current_chapter(self):
        rid=self.create(budget=.00000001);self.worker.tick();run=self.activity(rid)
        self.assertEqual(run['status'],'paused')
        self.assertEqual(run['current_job']['error']['code'],'BUDGET_LIMIT_REACHED')
        self.assertEqual(run['current_job']['chapter']['seq'],1)
        self.assertEqual(run['current_job']['phase'],'planning')

    def test_review_task_reports_its_source_chapter(self):
        self.first_chapter()
        formal=self.snap()['state']['chapters'][0]
        d=self.store.create_draft(self.pid,self.bid,{'chapter_id':formal['id'],'expected_head':self.snap()['branch']['head']})
        rid=self.create(operation='review',draft_id=d['id'],draft_version=d['version'])
        run=self.activity(rid)
        self.assertEqual(run['operation'],'review')
        self.assertEqual(run['current_job']['chapter']['seq'],1)
        self.assertEqual(run['current_job']['chapter']['draft_id'],d['id'])

    def test_summary_is_read_only_and_excludes_raw_text_history_and_configuration(self):
        rid=self.create(mode='collaborative');self.worker.tick()
        with self.store.connect() as db:before=db.execute('SELECT * FROM jobs').fetchall()
        data=self.activity();encoded=json.dumps(data,ensure_ascii=False)
        self.assertNotIn(TEXT,encoded)
        for key in ('quality_history','attempts','context_manifest','api_key','price_snapshot'):self.assertNotIn('"'+key+'"',encoded)
        with self.store.connect() as db:after=db.execute('SELECT * FROM jobs').fetchall()
        self.assertEqual([tuple(r) for r in before],[tuple(r) for r in after])
        self.assertEqual(data['pending_count'],1)

    def test_deleted_runs_disappear_from_activity(self):
        rid=self.create();self.worker.delete_run(self.pid,self.bid,rid)
        self.assertEqual(self.activity()['runs'],[])

    def test_completed_run_remains_available_for_completion_feedback(self):
        rid=self.create();self.drain();data=self.activity()
        self.assertEqual(data['pending_count'],0)
        self.assertEqual(self.activity(rid)['status'],'completed')
        self.assertEqual(self.activity(rid)['current_job']['chapter']['seq'],1)

    def test_activity_is_scoped_to_project_and_branch(self):
        self.create();other=self.store.create_project({'title':'另一部作品'})
        self.assertEqual(self.worker.activity(other['project_id'],other['branch_id'])['runs'],[])
        with self.assertRaises(AppError):self.worker.activity(self.pid,other['branch_id'])

