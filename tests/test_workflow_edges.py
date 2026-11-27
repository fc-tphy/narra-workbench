"""User actions across batch, editorial and publication boundaries."""
import copy
import json
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import test_prose_policy as fixture
from novel_app.auto_quality import mandatory_targets
from novel_app.logic import AppError, digest, dump, uid
from novel_app.repairs import open_issues, repair_targets

TEXT = '阿青藏好药包。\n\n他把锁匙交给阿宁。\n\n院外的灯还亮着。'
QUOTE = '阿青藏好药包。\n\n他把锁匙交给阿宁。'
USAGE = {'engine': 'api', 'input_tokens': 100, 'output_tokens': 50, 'cost': .001}


class WorkflowEdgeTests(unittest.TestCase):
    def setUp(self):
        self.h = fixture.ProsePolicyTests(methodName='runTest'); self.h.setUp()
        self.store, self.worker, self.provider = self.h.store, self.h.worker, self.h.provider
        self.pid, self.bid = self.h.pid, self.h.bid

    def tearDown(self): self.h.tearDown()

    def draft(self, text=TEXT):
        return self.store.create_draft(self.pid, self.bid, {'title': '药包', 'text': text, 'target_chars': 1})

    def source(self, draft): return self.store.draft(self.pid, self.bid, draft['id'])

    def body(self, draft, **extra):
        return {'idempotency_key': uid('request'), 'expected_head': draft['base_commit'],
                'operation': 'review', 'engine': 'api', 'mode': 'collaborative', 'budget': 10,
                'draft_id': draft['id'], 'draft_version': draft['version'], **extra}

    def drain(self):
        for _ in range(10):
            if not self.worker.tick(): break

    def job(self, run):
        return next(r for r in self.worker.list_runs(self.pid, self.bid) if r['id'] == run['run_id'])['jobs'][0]

    def seed_targets(self):
        draft = self.draft()
        target = {'issue_id': 'old-review-issue', 'category': 'language', 'severity': 'must_fix',
                  'explanation': '说明药包放在哪里。', 'source_spans': [{'quote': '阿青藏好药包。'}]}
        with self.store.transaction() as db:
            data = json.loads(db.execute('SELECT payload FROM drafts WHERE id=?', (draft['id'],)).fetchone()['payload'])
            data['repair_targets'] = [target]
            db.execute('UPDATE drafts SET payload=? WHERE id=?', (dump(data), draft['id']))
        return self.source(draft)

    def test_manual_review_receives_pending_checks_from_automatic_repair(self):
        draft = self.seed_targets(); run = self.worker.create_run(self.pid, self.bid, self.body(draft))
        self.h.invoke(self.drain, [fixture.GOOD])
        job = self.job(run)
        self.assertEqual(job['status'], 'completed', job['error'])
        data = json.loads(self.h.requests[0]['messages'][1]['content'])
        self.assertEqual(data['repair_targets'], draft['repair_targets'])
        self.assertTrue(self.source(draft)['model_review']['repair_checks'][0]['resolved'])
        self.assertEqual(self.source(draft)['text'], TEXT)
        self.assertEqual(self.h.snap()['counts']['chapters'], 0)

    def test_manual_edits_keep_pending_checks_reviewable_on_current_text(self):
        draft = self.seed_targets()
        text = TEXT.replace('阿青藏好药包。', '阿青把药包塞进袖袋。')
        draft = self.store.update_draft(self.pid, self.bid, draft['id'], {'version': draft['version'], 'text': text})
        run = self.worker.create_run(self.pid, self.bid, self.body(draft))
        self.h.invoke(self.drain, [fixture.GOOD])
        self.assertEqual(self.job(run)['status'], 'completed', self.job(run)['error'])
        data = json.loads(self.h.requests[0]['messages'][1]['content'])
        self.assertEqual(data['chapter']['text'], text)
        self.assertEqual(len(data['repair_targets']), 1)
        self.assertEqual(self.source(draft)['text'], text)

    def test_manual_review_retries_missing_checks_without_rewriting(self):
        draft = self.seed_targets(); run = self.worker.create_run(self.pid, self.bid, self.body(draft))
        self.provider.repair = Mock(side_effect=AssertionError('Manual review cannot rewrite'))
        self.h.invoke(self.drain, [{**copy.deepcopy(fixture.GOOD), 'repair_checks': []}, fixture.GOOD])
        self.assertEqual(self.job(run)['status'], 'completed', self.job(run)['error'])
        self.assertEqual(len(self.h.requests), 2); self.provider.repair.assert_not_called()
        self.assertEqual(self.source(draft)['text'], TEXT)

    def test_batch_modification_and_verification_keep_every_issue_on_a_sentence(self):
        original = TEXT + '\n\n' + fixture.TEXT
        findings = [{'category': 'language', 'severity': 'must_fix', 'quote': '阿青藏好药包。',
                     'explanation': reason} for reason in ('交代藏药位置。', '这个动作需要体现视角限制。')]
        self.provider.generate = Mock(return_value=({'title': '药包', 'text': original, 'changes': []}, USAGE))
        def review(ctx, draft, minimum, **kw):
            output = copy.deepcopy(fixture.GOOD)
            if draft['text'] == original:
                output.update(passed=False, issues=copy.deepcopy(findings)); output['layers']['language']['passed'] = False
            if ctx.get('repair_targets'):
                output['repair_checks'] = [{'issue_id': t['issue_id'], 'resolved': True,
                    'explanation': '药包的位置与视角均明确。', 'quote': '他看见阿青把药包塞进袖袋。'} for t in ctx['repair_targets']]
            return output, USAGE
        def repair(ctx, draw, draft, feedback, minimum):
            from novel_app.repairs import apply_repair_edits
            self.assertEqual(len(feedback['repair_targets']), 2)
            return apply_repair_edits(draft, feedback['repair_targets'], {'edits': [{
                'issue_ids': [t['issue_id'] for t in feedback['repair_targets']],
                'before': '阿青藏好药包。', 'after': '他看见阿青把药包塞进袖袋。'}]}), USAGE
        self.provider.review = Mock(side_effect=review); self.provider.repair = Mock(side_effect=repair)
        run = self.worker.create_run(self.pid, self.bid, {'idempotency_key': uid('run'),
            'expected_head': self.h.snap()['branch']['head'], 'engine': 'api', 'mode': 'automatic', 'max_chapters': 1, 'budget': 10})
        self.drain(); job = self.job(run)
        self.assertEqual(job['status'], 'completed', job['error'])
        self.assertEqual(len(job['payload']['model_review']['repair_checks']), 2)
        self.provider.repair.assert_called_once(); self.provider.generate.assert_called_once()

    def test_same_sentence_can_keep_two_distinct_review_requirements(self):
        first = {'issue_id': 'word-choice', 'category': 'language', 'severity': 'must_fix',
                 'explanation': '改清楚藏药的位置。', 'source_spans': [{'quote': '阿青藏好药包。'}]}
        second = {**copy.deepcopy(first), 'issue_id': 'point-of-view', 'explanation': '此句超出视角人物所知。'}
        draft = {'text': TEXT, 'repair_targets': [first],
                 'review': {'draft_hash': digest(TEXT), 'issues': [first, second]}}
        self.assertEqual([i['issue_id'] for i in mandatory_targets(draft)], ['word-choice', 'point-of-view'])
        self.assertEqual([i['issue_id'] for i in open_issues(draft)], ['word-choice', 'point-of-view'])
        selected = repair_targets(draft, ['word-choice', 'point-of-view'])
        self.assertEqual(len(selected), 2)

    def test_retrying_the_same_review_request_returns_its_finished_task(self):
        draft = self.draft(); body = self.body(draft)
        self.provider.review = Mock(return_value=(copy.deepcopy(fixture.GOOD), USAGE))
        run = self.worker.create_run(self.pid, self.bid, body); self.drain()
        repeated = self.worker.create_run(self.pid, self.bid, body)
        self.assertEqual(repeated['run_id'], run['run_id']); self.assertTrue(repeated['reused'])
        self.assertEqual(len(self.worker.list_runs(self.pid, self.bid)), 1)
        self.provider.review.assert_called_once()

    def test_duplicate_request_finishing_during_validation_still_reuses_the_winner(self):
        draft = self.draft(); body = self.body(draft); original = self.store.draft; winner = []
        self.provider.review = Mock(return_value=(copy.deepcopy(fixture.GOOD), USAGE))
        def competing(*args, **kwargs):
            if not winner:
                winner.append(None)
                winner[0] = self.worker.create_run(self.pid, self.bid, body)
                self.drain()
            return original(*args, **kwargs)
        with patch.object(self.store, 'draft', side_effect=competing):
            repeated = self.worker.create_run(self.pid, self.bid, body)
        self.assertEqual(repeated['run_id'], winner[0]['run_id']); self.assertTrue(repeated['reused'])
        self.assertEqual(len(self.worker.list_runs(self.pid, self.bid)), 1)
        self.provider.review.assert_called_once()

    def test_retrying_a_completed_edit_does_not_apply_the_edit_twice(self):
        draft = self.draft(); body = self.body(draft, operation='rewrite', delivery='editor', rewrite_note='补充药包的位置。')
        from novel_app.repairs import apply_repair_edits
        def repair(ctx, draw, chapter, feedback, minimum):
            return apply_repair_edits(chapter, feedback['repair_targets'], {'edits': [{
                'issue_ids': ['author_request'], 'before': '阿青藏好药包。', 'after': '阿青把药包塞进袖袋。'}]}), USAGE
        self.provider.repair = Mock(side_effect=repair)
        run = self.worker.create_run(self.pid, self.bid, body); self.drain()
        repeated = self.worker.create_run(self.pid, self.bid, body)
        self.assertEqual(repeated['run_id'], run['run_id']); self.assertTrue(repeated['reused'])
        self.provider.repair.assert_called_once()
        self.assertEqual(len(self.source(draft)['rewrite_history']), 1)
        with self.assertRaises(AppError) as caught:
            self.worker.create_run(self.pid, self.bid, {**body, 'rewrite_note': '改成新的要求。'})
        self.assertEqual(caught.exception.code, 'IDEMPOTENCY_CONFLICT')

    def changes_draft(self):
        draft = self.draft()
        with self.store.transaction() as db:
            data = json.loads(db.execute('SELECT payload FROM drafts WHERE id=?', (draft['id'],)).fetchone()['payload'])
            data['changes'] = [{'id': 'cross-paragraph', 'text': '阿青藏好药包后交出了锁匙。',
                'kind': 'world', 'quote': QUOTE, 'known_by': [], 'entity_id': '', 'property': '', 'value': ''}]
            db.execute('UPDATE drafts SET payload=? WHERE id=?', (dump(data), draft['id']))
        return self.source(draft)

    def save(self, draft, **extra):
        return self.store.save_manuscript(self.pid, self.bid, draft['id'],
            {'version': draft['version'], 'expected_head': self.h.snap()['branch']['head'], **extra})

    def test_cross_paragraph_fact_can_be_saved_with_complete_evidence(self):
        draft = self.changes_draft(); result = self.save(draft, confirm_changes=['cross-paragraph'])
        state = self.h.snap()['state']; source = state['facts'][0]['source']
        self.assertEqual(source['quote'], QUOTE); self.assertEqual(len(source['spans']), 2)
        self.assertEqual(self.store.revision(self.pid, self.bid, result['revision_id'])['text'], TEXT)
        with self.store.connect() as db: self.store._validate_source(db, self.pid, state, source)
        broken = copy.deepcopy(source); broken['spans'][1]['quote'] = '伪造的第二段'
        with self.store.connect() as db, self.assertRaises(AppError):
            self.store._validate_source(db, self.pid, state, broken)

    def test_cross_paragraph_evidence_rejects_missing_spans_and_wrong_positions(self):
        draft = self.changes_draft(); self.save(draft, confirm_changes=['cross-paragraph'])
        state = self.h.snap()['state']; source = state['facts'][0]['source']
        variants = [dict(source, spans=source['spans'][:1]), dict(source, start_codepoint=1),
                    dict(source, end_codepoint=1), dict(source, source_hash='wrong'),
                    dict(source, paragraph_id='wrong'), dict(source, spans=[])]
        for broken in variants:
            with self.subTest(broken=broken), self.store.connect() as db, self.assertRaises(AppError):
                self.store._validate_source(db, self.pid, state, broken)

    def test_automatic_memory_keeps_cross_paragraph_events(self):
        draft = self.changes_draft(); self.save(draft)
        self.assertEqual(self.h.snap()['memory_status']['facts'], 1)
        self.assertEqual(self.h.snap()['state']['facts'], [])

    def test_revision_rebinds_cross_paragraph_evidence_only_when_all_of_it_survives(self):
        draft = self.changes_draft(); self.save(draft, confirm_changes=['cross-paragraph'])
        edit = self.store.create_draft(self.pid, self.bid, {'chapter_id': draft['chapter_id']})
        edit = self.store.update_draft(self.pid, self.bid, edit['id'], {'version': edit['version'], 'text': TEXT.replace('院外的灯还亮着。', '院外的灯灭了。')})
        result = self.save(edit); state = self.h.snap()['state']
        self.assertEqual(len(state['facts']), 1); self.assertEqual(state['facts'][0]['source']['revision_id'], result['revision_id'])
        edit = self.store.create_draft(self.pid, self.bid, {'chapter_id': draft['chapter_id']})
        edit = self.store.update_draft(self.pid, self.bid, edit['id'], {'version': edit['version'], 'text': edit['text'].replace('他把锁匙交给阿宁。', '他仍握着锁匙。')})
        self.save(edit); self.assertEqual(self.h.snap()['state']['facts'], [])

    def test_export_import_preserves_cross_paragraph_sources(self):
        draft = self.changes_draft(); self.save(draft, confirm_changes=['cross-paragraph'])
        package = json.loads(Path(self.store.export(self.pid, self.bid)['path']).read_text())
        restored = self.store.import_package(package)
        state = self.store.snapshot(restored['project_id'], restored['branch_id'])['state']
        with self.store.connect() as db:
            self.store._validate_source(db, restored['project_id'], state, state['facts'][0]['source'])
        self.assertEqual(state['facts'][0]['source']['quote'], QUOTE)


if __name__ == '__main__': unittest.main()
