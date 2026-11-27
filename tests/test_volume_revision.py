"""An explicit reconstruction preserves identities and continues only after revisions."""
import copy
import json
import unittest
from unittest.mock import Mock

import test_continuation as fixture
from novel_app.logic import AppError, dump
from novel_app.prose import model_context


class VolumeRevisionTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.ContinuationTests(methodName='runTest'); self.h.setUp()
        self.store,self.provider,self.worker=self.h.store,self.h.provider,self.h.worker
        self.h.create(max_chapters=2);self.h.drain()
        self.original=copy.deepcopy(self.h.snap()['state']['chapters'])
        self.provider.rewrite=Mock(side_effect=self.rewrite)
        self.provider.generate.reset_mock();self.provider.plan_next.reset_mock();self.provider.review.reset_mock()

    def tearDown(self):self.h.tearDown()

    def rewrite(self,context,draw,chapter,feedback,minimum):
        return {'title':chapter['title'],'text':fixture.TEXT+'一年后，她已有了新的家。',
                'story_summary':'主人公告别故居，经过一年积累建立新生活。','changes':[]},copy.deepcopy(fixture.USAGE)

    def start(self,**extra):
        return self.h.create(writing_scope='volume',volume_target_chars=600,revise_existing=True,
            rewrite_note='原有身份保留，按新卷纲重构人生阶段，以年表达积累。',**extra)

    def test_paused_preparation_does_not_write_or_call_and_resumes_sequentially(self):
        run=self.start(start_paused=True);self.h.drain()
        self.assertEqual(self.h.snap()['state']['chapters'],self.original)
        self.provider.plan_next.assert_not_called();self.provider.rewrite.assert_not_called()
        self.worker.control(self.h.pid,self.h.bid,run['run_id'],'resume');self.h.drain()
        result=self.h.getrun(run['run_id'])
        self.assertEqual(result['status'],'completed',[(j['status'],j['error']) for j in result['jobs']])
        chapters=self.h.snap()['state']['chapters']
        self.assertEqual([c['id'] for c in chapters[:2]],[c['id'] for c in self.original])
        self.assertEqual([c['seq'] for c in chapters],list(range(1,len(chapters)+1)))
        self.assertTrue(all(a['revision_id']!=b['revision_id'] for a,b in zip(chapters,self.original)))
        self.assertEqual(self.provider.rewrite.call_count,2)
        self.assertGreater(self.provider.generate.call_count,0)
        self.assertEqual(result['progress']['completed_revisions'],2)
        self.assertEqual(result['progress']['completed_new_chapters'],len(chapters)-2)
        first,second=[model_context(call.args[0],'rewriting') for call in self.provider.rewrite.call_args_list]
        self.assertEqual(first['story_memory']['recent_chapters'],[])
        self.assertEqual(second['story_memory']['recent_chapters'][0]['revision_id'],chapters[0]['revision_id'])
        self.assertNotIn('later_chapter_memories',second)
        with self.store.connect() as db:
            for old in self.original:self.assertTrue(self.store.revision_from_db(db,self.h.pid,old['revision_id'])['text'])

    def test_rewrites_even_if_volume_already_exceeds_target(self):
        run=self.h.create(writing_scope='volume',volume_target_chars=100,revise_existing=True,rewrite_note='按新卷纲调整本章。')
        self.h.drain();self.assertEqual(self.h.getrun(run['run_id'])['status'],'completed')
        self.assertEqual(self.provider.rewrite.call_count,2);self.provider.generate.assert_not_called()

    def test_revision_only_ends_after_existing_chapters(self):
        run=self.start(revision_only=True);self.h.drain()
        self.assertEqual(self.h.getrun(run['run_id'])['status'],'completed')
        self.assertEqual(len(self.h.snap()['state']['chapters']),2)
        self.assertEqual(self.provider.rewrite.call_count,2);self.provider.generate.assert_not_called()

    def test_partial_reconstruction_keeps_earlier_chapters_and_includes_unpublished_tail(self):
        draft=self.h.draft()
        run=self.start(revision_only=True,revision_start_seq=2);self.h.drain()
        result=self.h.getrun(run['run_id'])
        self.assertEqual(result['status'],'completed',[(j['status'],j['error']) for j in result['jobs']])
        chapters=self.h.snap()['state']['chapters']
        self.assertEqual(chapters[0],self.original[0])
        self.assertEqual([c['seq'] for c in chapters],[1,2,3])
        self.assertEqual(chapters[-1]['id'],draft['chapter_id'])
        self.assertEqual(result['progress']['completed_revisions'],2)
        self.assertEqual(self.provider.rewrite.call_count,2)
        self.provider.generate.assert_not_called()

    def test_invalid_partial_reconstruction_range_makes_no_calls(self):
        for start in (0,-1,True,'2',1.5,3):
            with self.subTest(start=start),self.assertRaises(AppError):
                self.start(revision_only=True,revision_start_seq=start)
        self.provider.plan_next.assert_not_called();self.provider.rewrite.assert_not_called()

    def test_revision_only_includes_existing_unpublished_draft_and_stops(self):
        source=self.h.draft()
        run=self.start(revision_only=True);self.h.drain()
        result=self.h.getrun(run['run_id'])
        self.assertEqual(result['status'],'completed',[(j['status'],j['error']) for j in result['jobs']])
        chapters=self.h.snap()['state']['chapters']
        self.assertEqual([c['seq'] for c in chapters],[1,2,3])
        self.assertEqual(chapters[-1]['id'],source['chapter_id'])
        self.assertEqual(result['progress']['completed_revisions'],3)
        self.assertEqual(result['progress']['completed_new_chapters'],0)
        self.assertEqual(self.provider.rewrite.call_count,3)
        self.provider.generate.assert_not_called()
        # Edit snapshots remain in the archived draft, rather than being copied
        # into every formal revision and sent along as manuscript context.
        with self.store.connect() as db:
            archived=db.execute('SELECT status,payload FROM drafts WHERE id=?',(source['id'],)).fetchone()
        self.assertEqual(archived['status'],'accepted')
        self.assertTrue(any(h.get('text')==source['text'] for h in json.loads(archived['payload']).get('rewrite_history',[])))

    def test_reconstruction_uses_new_direction_without_stale_fine_plans(self):
        with self.store.transaction() as db:
            branch,state=self.store.read_state(db,self.h.pid,self.h.bid)
            state['plans'][0]['result']='旧稿重复逃亡的结果'
            state['plans'][1]['next_hook']='旧稿还要再逃一次'
            self.store._commit(db,self.h.pid,self.h.bid,state,'测试旧细纲',branch['head'])
        run=self.start(revision_only=True);self.h.drain()
        self.assertEqual(self.h.getrun(run['run_id'])['status'],'completed')
        first=model_context(self.provider.plan_next.call_args_list[0].args[0],'planning')
        self.assertNotIn('旧稿重复逃亡的结果',json.dumps(first,ensure_ascii=False))
        self.assertIsNone(first['story_planning']['next_chapter_plan'])
        rewritten=model_context(self.provider.rewrite.call_args_list[0].args[0],'rewriting')
        self.assertIsNone(rewritten['story_planning']['next_chapter_plan'])
        # Ordinary review still receives the later plan for continuity checks.
        ordinary=self.store.context(self.h.pid,self.h.bid,self.h.snap()['state']['plans'][0]['id'])
        self.assertIsNotNone(model_context(ordinary,'model_review')['story_planning']['next_chapter_plan'])

    def test_changed_source_stops_before_any_model_call(self):
        run=self.start(start_paused=True)
        chapter=self.original[0]
        draft=self.store.create_draft(self.h.pid,self.h.bid,{'chapter_id':chapter['id'],'expected_head':self.h.snap()['branch']['head']})
        draft=self.store.update_draft(self.h.pid,self.h.bid,draft['id'],{'version':draft['version'],'text':'作者另外修改了这一章。'})
        self.store.accept_draft(self.h.pid,self.h.bid,draft['id'],{'version':draft['version'],'expected_head':self.h.snap()['branch']['head']},author_save=True)
        self.worker.control(self.h.pid,self.h.bid,run['run_id'],'resume');self.h.drain()
        result=self.h.getrun(run['run_id'])
        self.assertEqual(result['status'],'paused');self.assertEqual(result['jobs'][0]['error']['code'],'STALE_MANUSCRIPT')
        self.provider.plan_next.assert_not_called();self.provider.rewrite.assert_not_called()

    def test_new_structure_does_not_inherit_source_repair_targets(self):
        old_target={'issue_id':'old-scene-issue','current_quote':'旧场景中的路程',
                    'explanation':'旧场景中的时间不合。','severity':'must_fix'}
        with self.store.transaction() as db:
            for chapter in self.original:
                row=db.execute('SELECT payload FROM revisions WHERE id=?',(chapter['revision_id'],)).fetchone()
                payload=json.loads(row['payload']);payload['repair_targets']=[old_target]
                db.execute('UPDATE revisions SET payload=? WHERE id=?',(dump(payload),chapter['revision_id']))
        run=self.start(revision_only=True);self.h.drain()
        self.assertEqual(self.h.getrun(run['run_id'])['status'],'completed')
        for call in self.provider.rewrite.call_args_list:
            self.assertNotIn('repair_targets',call.args[0])
            self.assertNotIn('repair_targets',call.args[2])
        for call in self.provider.review.call_args_list:
            self.assertNotIn('repair_targets',call.args[0])
        for original in self.original:
            self.assertEqual(self.store.revision(self.h.pid,self.h.bid,original['revision_id'])['repair_targets'],[old_target])

    def test_plain_review_does_not_reconstruct_a_volume(self):
        with self.assertRaises(AppError):
            self.h.create(operation='review',revise_existing=True)

