import copy
import json
import unittest
import test_continuation as fixture
from novel_app.logic import AppError,dump
from novel_app.planning_catalog import used_plan_ids
from novel_app.plan_completion import PlanningService


class PlanningCatalogTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.ContinuationTests(methodName='runTest');self.h.setUp()
        self.store,self.worker,self.provider=self.h.store,self.h.worker,self.h.provider
        self.pid,self.bid=self.h.pid,self.h.bid
    def tearDown(self):self.h.tearDown()
    def manual(self,title='手写章节',save=True):
        d=self.store.create_draft(self.pid,self.bid,{'title':title,'text':'她收起信，走向山门。','volume_id':self.h.volume,'goal':'送出信件'})
        if save:self.store.save_manuscript(self.pid,self.bid,d['id'],{'version':d['version'],'expected_head':d['base_commit']})
        return d

    def test_saved_chapters_and_drafts_have_one_selectable_entry_each(self):
        self.manual('第一章');self.manual('第二章',False)
        snap=self.h.snap();entries=snap['chapter_planning']
        self.assertEqual([e['seq'] for e in entries],[1,2]);self.assertEqual([e['status'] for e in entries],['saved','draft'])
        self.assertEqual(entries[0]['plan']['goal'],'送出信件');self.assertFalse(entries[0]['stored'])
        before=snap['branch']['head'];self.assertEqual(self.h.snap()['branch']['head'],before)
        self.assertEqual(snap['state']['plans'],[])

    def test_saved_chapter_and_its_editing_draft_are_not_two_chapters(self):
        d=self.manual();c=self.h.snap()['state']['chapters'][0]
        self.store.create_draft(self.pid,self.bid,{'chapter_id':c['id']})
        entries=self.h.snap()['chapter_planning'];self.assertEqual(len(entries),1)
        self.assertEqual(entries[0]['chapter_id'],d['chapter_id']);self.assertTrue(entries[0]['draft_id'])

    def test_legacy_generated_plan_is_recovered_from_deleted_task_without_commit(self):
        rid=self.h.create()['run_id'];self.h.drain();before=self.h.snap()
        original=copy.deepcopy(before['state']['plans'][0])
        with self.store.transaction() as db:
            b,s=self.store.read_state(db,self.pid,self.bid);s['plans']=[]
            self.store._commit(db,self.pid,self.bid,s,'模拟旧版未发布细纲',b['head'])
        self.worker.delete_run(self.pid,self.bid,rid)
        oldhead=self.h.snap()['branch']['head'];entry=self.h.snap()['chapter_planning'][0]
        self.assertFalse(entry['stored']);self.assertEqual(entry['source'],'history')
        self.assertEqual(entry['plan']['pacing'],original['pacing']);self.assertEqual(self.h.snap()['branch']['head'],oldhead)
        ctx=self.store.context(self.pid,self.bid);self.assertEqual(ctx['recorded_chapter_plans'][0]['plan']['pacing'],original['pacing'])

    def test_saving_recovered_plan_keeps_manuscript_and_marks_plan_as_used(self):
        self.manual();before=self.h.snap();entry=before['chapter_planning'][0]
        self.store.mutate(self.pid,self.bid,before['branch']['head'],'plan',{**entry['plan'],'goal':'补充已写章的目标'})
        after=self.h.snap();self.assertEqual(after['state']['chapters'],before['state']['chapters'])
        self.assertEqual(len(after['chapter_planning']),1);self.assertTrue(after['chapter_planning'][0]['stored'])
        self.assertIn(entry['plan_id'],used_plan_ids(after['state']))
        context=self.store.context(self.pid,self.bid,None,{'chapter_id':entry['chapter_id']})
        self.assertEqual(context['plan']['id'],entry['plan_id']);self.assertEqual(context['plan']['goal'],'补充已写章的目标')
        self.h.create();self.h.drain()
        self.assertNotEqual(self.h.snap()['state']['chapters'][1]['plan_id'],entry['plan_id'])

    def test_binding_rejects_foreign_chapter_and_duplicate_plan(self):
        d=self.manual();snap=self.h.snap();p=snap['chapter_planning'][0]['plan']
        with self.assertRaises(AppError):self.store.mutate(self.pid,self.bid,snap['branch']['head'],'plan',{**p,'chapter_id':'foreign'})
        self.store.mutate(self.pid,self.bid,snap['branch']['head'],'plan',p)
        with self.assertRaises(AppError):self.store.mutate(self.pid,self.bid,self.h.snap()['branch']['head'],'plan',{**p,'id':'second-plan'})

    def test_other_branch_drafts_do_not_appear_in_selector(self):
        self.manual();before=self.h.snap();child=self.store.fork(self.pid,self.bid,before['branch']['head'],'支线')['branch_id']
        self.manual('主线未保存的秘密',False)
        entries=self.store.snapshot(self.pid,child)['chapter_planning']
        self.assertEqual(len(entries),1);self.assertEqual(entries[0]['title'],'手写章节')

    def test_legacy_plan_field_generation_receives_selected_draft_text(self):
        d=self.manual(save=False);snap=self.h.snap();entry=snap['chapter_planning'][0]
        service=PlanningService(self.store,self.provider)
        request=service.prepare_field(self.pid,self.bid,{'scope':'chapter','field':'goal','target_id':'','form':entry['plan'],'expected_head':snap['branch']['head']})
        self.assertEqual(request['context']['planning_target_chapter']['text'],d['text'])
        self.assertEqual(request['context']['planning_edit']['form']['chapter_id'],d['chapter_id'])
        self.assertEqual(self.h.snap()['branch']['head'],snap['branch']['head'])

    def test_new_unwritten_plans_have_projected_numbers_without_creating_prose(self):
        self.manual();before=self.h.snap()
        self.store.mutate(self.pid,self.bid,before['branch']['head'],'plan_batch',{'volume_id':self.h.volume,'count':3})
        after=self.h.snap();pending=[e for e in after['chapter_planning'] if e['status']=='planned']
        self.assertEqual([e['seq'] for e in pending],[2,3,4]);self.assertTrue(all(e['estimated_seq'] for e in pending))
        self.assertEqual(after['state']['chapters'],before['state']['chapters']);self.assertEqual(after['drafts'],before['drafts'])
        self.assertEqual(self.worker.list_runs(self.pid,self.bid),[]);self.provider.generate.assert_not_called()

    def test_new_placeholder_plans_are_used_in_order_and_receive_real_titles(self):
        self.store.mutate(self.pid,self.bid,self.h.snap()['branch']['head'],'plan_batch',{'volume_id':self.h.volume,'count':2})
        ids=[p['id'] for p in self.h.snap()['state']['plans']]
        self.h.create(max_chapters=2);self.h.drain()
        chapters=self.h.snap()['state']['chapters'];self.assertEqual([c['plan_id'] for c in chapters],ids)
        self.assertTrue(all(p['title']!='未命名章节' for p in self.h.snap()['state']['plans']))
