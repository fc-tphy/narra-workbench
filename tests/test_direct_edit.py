"""Author chooses findings/instructions; one edit ends without review or publication."""
import copy
import unittest
from unittest.mock import Mock
import test_issue_repairs as fixture
from novel_app.logic import AppError, uid
from novel_app.repairs import apply_repair_edits


class DirectEditTests(unittest.TestCase):
    def setUp(self):
        self.h = fixture.IssueRepairTests(methodName='runTest'); self.h.setUp()
        self.store,self.worker,self.provider = self.h.store,self.h.worker,self.h.provider
        self.pid,self.bid = self.h.pid,self.h.bid
        self.provider.review = Mock(side_effect=AssertionError('No implicit review'))
    def tearDown(self): self.h.tearDown()
    def current(self): return self.h.source()
    def start(self,**extra): return self.h.start(delivery='editor',**extra)
    def test_direct_edit_stops_and_can_save_without_review(self):
        before=self.current(); job=self.start(); after=self.current()
        self.assertEqual(job['status'],'completed'); self.assertNotIn('proposal_id',job['payload'])
        self.assertEqual(after['id'],before['id']); self.assertEqual(after['chapter_id'],before['chapter_id'])
        self.assertEqual(after['text'],fixture.TEXT.replace(fixture.BEFORE,fixture.AFTER))
        self.assertIsNone(after['review']); self.assertIsNone(after['model_review'])
        self.assertEqual(after['rewrite_history'][-1]['text'],before['text'])
        self.assertEqual(self.h.h.snap()['counts']['chapters'],0)
        self.store.save_manuscript(self.pid,self.bid,after['id'],{'version':after['version'],'expected_head':after['base_commit']})
        self.worker.tick(); self.assertEqual(self.h.h.snap()['counts']['chapters'],1)
        self.provider.repair.assert_called_once(); self.provider.review.assert_not_called();self.provider.generate.assert_not_called()
    def test_selected_findings_and_author_addition_reach_one_call(self):
        def repair(context,draw,chapter,feedback,minimum):
            targets=feedback['repair_targets'];self.assertEqual(len(targets),2)
            self.assertEqual(targets[1]['explanation'],'补充灯火熄灭的动作')
            return apply_repair_edits(chapter,targets,{'edits':[{'issue_ids':[i['issue_id'] for i in targets],'before':fixture.BEFORE,'after':fixture.AFTER+'灯灭了。'}]}),fixture.USAGE
        self.provider.repair.side_effect=repair
        self.assertEqual(self.start(rewrite_note='补充灯火熄灭的动作')['status'],'completed')
        self.assertIn('灯灭了。',self.current()['text'])
    def test_custom_edit_works_without_review_and_can_repeat(self):
        for suffix in ('他收好信。','他吹灭灯。'):
            def repair(context,draw,chapter,feedback,minimum):
                self.assertEqual([t['issue_id'] for t in feedback['repair_targets']],['author_request'])
                return apply_repair_edits(chapter,feedback['repair_targets'],{'edits':[{'issue_ids':['author_request'],'before':chapter['text'],'after':chapter['text']+suffix}]}),fixture.USAGE
            self.provider.repair.side_effect=repair
            self.assertEqual(self.start(rewrite_mode='custom',issue_ids=[],rewrite_note='在章末增加动作')['status'],'completed')
        self.assertEqual(len(self.current()['rewrite_history']),2);self.provider.review.assert_not_called()
    def test_undo_preserves_identity_and_rejects_stale_version(self):
        self.start(); d=self.current()
        with self.assertRaises(AppError):self.store.undo_ai_edit(self.pid,self.bid,d['id'],{'version':d['version']-1,'expected_head':d['base_commit']})
        restored=self.store.undo_ai_edit(self.pid,self.bid,d['id'],{'version':d['version'],'expected_head':d['base_commit']})
        self.assertEqual(restored['text'],fixture.TEXT);self.assertEqual(restored['chapter_id'],d['chapter_id'])
        self.assertEqual(len(restored['undone_edits']),1);self.assertEqual(self.h.h.snap()['counts']['chapters'],0)
    def test_concurrent_manual_edit_is_not_overwritten(self):
        original=self.provider.repair.side_effect
        def concurrent(*args):
            result=original(*args);d=self.current()
            self.store.update_draft(self.pid,self.bid,d['id'],{'version':d['version'],'text':d['text']+'作者刚写下的句子。'})
            return result
        self.provider.repair.side_effect=concurrent
        job=self.start();self.assertEqual(job['error']['code'],'STALE_DRAFT')
        self.assertTrue(self.current()['text'].endswith('作者刚写下的句子。'));self.assertIn(fixture.BEFORE,self.current()['text'])
    def test_unselected_finding_is_not_sent_as_a_repair_target(self):
        d=self.current();self.assertEqual(self.start()['status'],'completed')
        targets=self.provider.repair.call_args[0][3]['repair_targets']
        self.assertEqual([t['issue_id'] for t in targets],self.h.ids)
    def test_existing_candidate_does_not_divert_explicit_editor_modification(self):
        self.provider.review.side_effect=lambda *a,**k:({**copy.deepcopy(fixture.fixture.GOOD),'repair_checks':[{'issue_id':i,'resolved':True,'explanation':'已改','quote':fixture.AFTER} for i in self.h.ids]},fixture.USAGE)
        old=self.h.start();self.assertEqual(old['status'],'awaiting_accept')
        self.provider.review.reset_mock();self.provider.review.side_effect=AssertionError('No implicit review')
        self.assertEqual(self.start()['status'],'completed');self.provider.review.assert_not_called()
    def test_editing_saved_chapter_changes_formal_text_only_on_save(self):
        d=self.current();saved=self.store.save_manuscript(self.pid,self.bid,d['id'],{'version':d['version'],'expected_head':d['base_commit']})
        self.h.d=self.store.create_draft(self.pid,self.bid,{'chapter_id':d['chapter_id']})
        self.provider.repair.side_effect=lambda context,draw,chapter,feedback,minimum:(apply_repair_edits(chapter,feedback['repair_targets'],{'edits':[{'issue_ids':['author_request'],'before':fixture.BEFORE,'after':fixture.AFTER}]}),fixture.USAGE)
        self.assertEqual(self.start(rewrite_mode='custom',issue_ids=[],rewrite_note='修改开头动作')['status'],'completed')
        self.assertEqual(self.store.revision(self.pid,self.bid,saved['revision_id'])['text'],fixture.TEXT)
        self.assertEqual(self.h.h.snap()['counts']['chapters'],1)
