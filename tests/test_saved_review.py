"""Reopen a saved chapter for review/edit without replacing formal prose."""
import copy
import unittest
from unittest.mock import Mock

import test_review_retry as fixture
from novel_app.logic import AppError
from novel_app.provider import REVIEW_VERSION
from novel_app.repairs import apply_repair_edits


class SavedReviewTests(unittest.TestCase):
    def setUp(self):
        self.h = fixture.ReviewRetryTests(methodName='runTest'); self.h.setUp()
        self.store, self.worker, self.provider = self.h.store, self.h.worker, self.h.provider
        self.pid, self.bid = self.h.pid, self.h.bid
        d = self.store.create_draft(self.pid, self.bid, {'title':'第一章 山路', 'text':fixture.TEXT, 'target_chars':100})
        self.chapter_id = d['chapter_id']
        self.saved = self.store.save_manuscript(self.pid, self.bid, d['id'], {'version':d['version'], 'expected_head':d['base_commit']})
        self.formal = self.store.revision(self.pid, self.bid, self.saved['revision_id'])

    def tearDown(self): self.h.tearDown()

    def open_review(self, **extra):
        return self.store.create_draft(self.pid, self.bid, {
            'chapter_id':self.chapter_id, 'expected_head':self.h.snap()['branch']['head'],
            'expected_revision_id':self.saved['revision_id'], 'reuse':True, 'review_session':True, **extra})

    def assert_formal_unchanged(self):
        snap = self.h.snap()
        self.assertEqual(snap['branch']['head'], self.saved['head'])
        self.assertEqual(snap['counts']['chapters'], 1)
        self.assertEqual(snap['state']['chapters'][0]['revision_id'], self.saved['revision_id'])
        self.assertEqual(self.store.revision(self.pid,self.bid,self.saved['revision_id']), self.formal)

    def test_explicit_review_copy_survives_refresh_and_reuses_current_text(self):
        self.assertEqual(self.h.snap()['drafts'], [])
        d = self.open_review(); again = self.open_review()
        self.assertEqual(again['id'], d['id']); self.assertEqual(again['version'], d['version'])
        self.assertEqual(d['text'], self.formal['text']); self.assertEqual(d['chapter_id'], self.chapter_id)
        self.assertEqual(d['origin_revision_id'], self.saved['revision_id'])
        for item in (d, again, self.h.snap()['drafts'][0], self.store.draft(self.pid,self.bid,d['id'])):
            self.assertFalse(item['has_unpublished_changes']); self.assertTrue(item['has_review_session'])
        self.assert_formal_unchanged(); self.provider.generate.assert_not_called()

    def test_opening_ordinary_edit_copy_stays_quiet_until_review_is_requested(self):
        d = self.store.create_draft(self.pid,self.bid,{'chapter_id':self.chapter_id, 'reuse':True})
        self.assertFalse(d['has_review_session']); self.assertFalse(d['has_unpublished_changes'])
        reopened = self.open_review()
        self.assertEqual(reopened['id'], d['id']); self.assertTrue(reopened['has_review_session'])
        self.assertEqual(reopened['version'], d['version']+1); self.assert_formal_unchanged()

    def test_existing_unchanged_manual_review_is_visible_without_migration(self):
        d = self.store.create_draft(self.pid,self.bid,{'chapter_id':self.chapter_id})
        self.store.save_model_review(self.pid,self.bid,d['id'],copy.deepcopy(fixture.GOOD),d['version'],d['base_commit'],'test',REVIEW_VERSION)
        found = self.h.snap()['drafts'][0]
        self.assertFalse(found['has_unpublished_changes']); self.assertTrue(found['has_review_session'])
        self.assertNotIn('review_session', self.store.draft(self.pid,self.bid,d['id']))
        self.assert_formal_unchanged()

    def test_changed_edit_is_preserved_and_saved_text_gets_its_own_review(self):
        edit = self.store.create_draft(self.pid,self.bid,{'chapter_id':self.chapter_id})
        edit = self.store.update_draft(self.pid,self.bid,edit['id'],{'version':edit['version'],'text':fixture.TEXT+'这是尚未保存的改动。'})
        d = self.open_review()
        self.assertNotEqual(d['id'], edit['id']); self.assertEqual(d['text'], self.formal['text'])
        self.assertEqual(self.store.draft(self.pid,self.bid,edit['id'])['text'], edit['text'])
        self.assertEqual(self.open_review()['id'], d['id']); self.assertEqual(len(self.h.snap()['drafts']), 2)
        self.assert_formal_unchanged()

    def test_stale_revision_missing_source_and_invalid_marker_are_rejected(self):
        for data, code in (({'expected_revision_id':'old'},'STALE_MANUSCRIPT'),
                           ({'expected_head':'old'},'STALE_HEAD'),
                           ({'chapter_id':'another-chapter'},'NOT_FOUND'),
                           ({'review_session':'true'},'INVALID_INPUT')):
            with self.subTest(data=data), self.assertRaises(AppError) as error: self.open_review(**data)
            self.assertEqual(error.exception.code, code)
        self.assertEqual(self.h.snap()['drafts'], []); self.assert_formal_unchanged()

    def test_old_revision_copy_is_not_reused_after_formal_update(self):
        old = self.open_review()
        edit = self.store.create_draft(self.pid,self.bid,{'chapter_id':self.chapter_id})
        edit = self.store.update_draft(self.pid,self.bid,edit['id'],{'version':edit['version'],'text':fixture.TEXT+'她推开院门。'})
        self.saved = self.store.save_manuscript(self.pid,self.bid,edit['id'],{'version':edit['version'],'expected_head':edit['base_commit']})
        fresh = self.open_review()
        self.assertNotEqual(fresh['id'], old['id']); self.assertEqual(fresh['origin_revision_id'], self.saved['revision_id'])
        self.assertTrue(fresh['text'].endswith('她推开院门。'))
        self.assertEqual(self.store.draft(self.pid,self.bid,old['id'])['text'], fixture.TEXT)

    def test_review_only_saves_findings_including_optional_advice(self):
        d = self.open_review()
        self.h.create(operation='review', mode='collaborative', draft_id=d['id'], draft_version=d['version'])
        good = copy.deepcopy(fixture.GOOD)
        good['issues'] = [{'category':'language','severity':'optional','quote':'她把信折好，放进衣袋。','explanation':'可以补充折信的动作。'}]
        with self.h.responses([good]): self.h.drain()
        self.assertEqual(self.h.job()['status'], 'completed')
        after = self.store.draft(self.pid,self.bid,d['id'])
        self.assertTrue(after['has_review_session']); self.assertFalse(after['has_unpublished_changes'])
        self.assertTrue(after['review']['model_passed'])
        self.assertIn('可以补充折信的动作。', [i['explanation'] for i in after['review']['issues']])
        self.assertEqual(after['text'], self.formal['text']); self.assert_formal_unchanged()
        self.provider.generate.assert_not_called(); self.provider.rewrite.assert_not_called(); self.provider.repair.assert_not_called()

    def test_reusing_a_processing_copy_does_not_invalidate_the_running_review(self):
        d = self.store.create_draft(self.pid,self.bid,{'chapter_id':self.chapter_id})
        self.h.create(operation='review', mode='collaborative', draft_id=d['id'], draft_version=d['version'])
        busy = self.open_review()
        self.assertEqual(busy['id'], d['id']); self.assertEqual(busy['version'], d['version'])
        self.assertTrue(busy['is_processing']); self.assertTrue(busy['has_review_session'])
        with self.h.responses([fixture.GOOD]): self.h.drain()
        self.assertEqual(self.h.job()['status'], 'completed'); self.assert_formal_unchanged()

    def test_manual_save_closes_review_session_without_a_second_chapter(self):
        d = self.open_review()
        d = self.store.save_model_review(self.pid,self.bid,d['id'],copy.deepcopy(fixture.GOOD),d['version'],d['base_commit'],'test',REVIEW_VERSION)
        saved = self.store.save_manuscript(self.pid,self.bid,d['id'],{'version':d['version'],'expected_head':d['base_commit']})
        self.assertEqual(self.h.snap()['counts']['chapters'], 1); self.assertEqual(self.h.snap()['drafts'], [])
        revision = self.store.revision(self.pid,self.bid,saved['revision_id'])
        self.assertEqual(revision['chapter_id'], self.chapter_id); self.assertEqual(revision['text'], self.formal['text'])
        self.assertNotIn('review_session', revision)
        self.assertFalse(self.store.draft(self.pid,self.bid,d['id'])['has_review_session'])
        self.assertEqual(self.store.revision(self.pid,self.bid,self.formal['revision_id']), self.formal)
        self.assertFalse(self.worker.tick()); self.provider.generate.assert_not_called()

    def test_selected_finding_and_author_note_edit_only_revision_draft_until_save(self):
        d = self.open_review()
        report = copy.deepcopy(fixture.GOOD)
        report['issues'] = [
            {'category':'language','severity':'optional','quote':'她把信折好，放进衣袋。','explanation':'补充折信动作。'},
            {'category':'language','severity':'optional','quote':'山路尽头传来脚步声','explanation':'补充脚步细节。'}]
        d = self.store.save_model_review(self.pid,self.bid,d['id'],report,d['version'],d['base_commit'],'test',REVIEW_VERSION)
        selected = next(i['issue_id'] for i in d['review']['issues'] if i['explanation']=='补充折信动作。')
        def repair(context, draw, chapter, feedback, minimum):
            targets = feedback['repair_targets']
            self.assertEqual([i['issue_id'] for i in targets], [selected, 'author_request'])
            self.assertEqual(targets[-1]['explanation'], '在开头补一句风声。')
            return apply_repair_edits(chapter, targets, {'edits':[{'issue_ids':[selected,'author_request'],
                'before':chapter['text'], 'after':'风吹过山口。'+chapter['text'].replace('她把信折好，放进衣袋。','她压平信纸，沿着旧痕折好，收进衣袋。',1)}]}), fixture.USAGE
        self.provider.repair = Mock(side_effect=repair)
        self.provider.review = Mock(side_effect=AssertionError('Editing must not trigger review'))
        self.h.create(operation='rewrite', delivery='editor', rewrite_mode='issues', mode='collaborative',
            draft_id=d['id'], draft_version=d['version'], issue_ids=[selected], rewrite_note='在开头补一句风声。')
        self.h.drain(); self.assertEqual(self.h.job()['status'],'completed',self.h.job()['error'])
        edited = self.store.draft(self.pid,self.bid,d['id'])
        self.assertTrue(edited['text'].startswith('风吹过山口。')); self.assertIsNone(edited['review'])
        self.assertEqual(edited['rewrite_history'][-1]['text'],self.formal['text']); self.assert_formal_unchanged()
        self.provider.review.assert_not_called(); self.provider.generate.assert_not_called(); self.provider.rewrite.assert_not_called()
        saved = self.store.save_manuscript(self.pid,self.bid,d['id'],{'version':edited['version'],'expected_head':edited['base_commit']})
        self.assertEqual(self.store.revision(self.pid,self.bid,saved['revision_id'])['text'],edited['text'])
        self.assertEqual(self.h.snap()['counts']['chapters'],1); self.assertEqual(self.h.snap()['drafts'],[])
