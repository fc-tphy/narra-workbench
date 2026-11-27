"""Batch corrections converge on mandatory findings without spending expansion rounds."""
import copy
import json
import unittest
from unittest.mock import Mock

import test_prose_policy as fixture
from novel_app.auto_quality import automatic_rounds, quality_limits
from novel_app.logic import AppError, uid
from novel_app.repairs import apply_repair_edits

USAGE = {'engine': 'api', 'input_tokens': 100, 'output_tokens': 50, 'cost': .001}
BAD = '药师把银签搁回布上。'
FIXED = '药师收回手。'
TEXT = BAD + '\n\n' + fixture.TEXT


def review(text, targets=(), severity='must_fix', resolved=True):
    result = copy.deepcopy(fixture.GOOD)
    if BAD in text:
        result.update(passed=severity != 'must_fix', issues=[{'category': 'language', 'severity': severity,
            'quote': BAD, 'explanation': '银签未出现在当前场景，用手的动作衔接。'}])
        result['layers']['language']['passed'] = severity != 'must_fix'
    if targets:
        result['repair_checks'] = [{'issue_id': t['issue_id'], 'resolved': resolved,
            'explanation': '器物动作已纠正。' if resolved else '原动作仍需修改。',
            'quote': FIXED if FIXED in text else BAD} for t in targets]
    return result, USAGE


class AutoQualityTests(unittest.TestCase):
    def setUp(self):
        self.h = fixture.ProsePolicyTests(methodName='runTest'); self.h.setUp()
        self.store, self.worker, self.provider = self.h.store, self.h.worker, self.h.provider
        self.pid, self.bid = self.h.pid, self.h.bid
        self.provider.generate = Mock(return_value=({'title': '验伤', 'text': TEXT, 'changes': []}, USAGE))
        self.provider.rewrite = Mock(return_value=({'title': '验伤', 'text': TEXT, 'changes': []}, USAGE))
        self.provider.review = Mock(side_effect=lambda ctx, d, n, **kw: review(d['text'], ctx.get('repair_targets', [])))
        self.provider.repair = Mock(side_effect=self.repair)

    def tearDown(self): self.h.tearDown()

    def repair(self, ctx, draw, chapter, feedback, minimum):
        targets = feedback['repair_targets']
        return apply_repair_edits(chapter, targets, {'edits': [{'issue_ids': [t['issue_id'] for t in targets],
            'before': BAD, 'after': FIXED, 'explanation': '仅纠正器物动作。'}]}), USAGE

    def start(self, **extra):
        self.rid = self.worker.create_run(self.pid, self.bid, {'idempotency_key': uid('run'),
            'expected_head': self.h.snap()['branch']['head'], 'engine': 'api', 'mode': 'automatic',
            'max_chapters': 1, 'budget': 10, **extra})['run_id']
        self.worker.tick()
        return self.job()

    def job(self):
        return next(r for r in self.worker.list_runs(self.pid, self.bid) if r['id'] == self.rid)['jobs'][0]

    def test_expansion_does_not_spend_correction_allowance(self):
        self.provider.generate.return_value = ({'title': '验伤', 'text': BAD, 'changes': []}, USAGE)
        job = self.start(quality_limits={'expansions': 1, 'repairs': 1})
        self.assertEqual(job['status'], 'completed')
        self.assertEqual(job['payload']['automatic_quality_rounds'], {'expansions': 1, 'repairs': 1})
        self.provider.rewrite.assert_called_once(); self.provider.repair.assert_called_once()
        draft = self.store.draft(self.pid, self.bid, job['payload']['draft_id'])
        self.assertEqual(draft['text'], TEXT.replace(BAD, FIXED))
        self.assertTrue(draft['model_review']['repair_checks'][0]['resolved'])
        self.assertEqual(len(draft['repair_history']), 1)

    def test_sufficient_chapter_only_patches_mandatory_issue(self):
        job = self.start()
        self.assertEqual(job['status'], 'completed'); self.provider.rewrite.assert_not_called()
        self.assertEqual(self.provider.repair.call_count, 1)
        self.assertEqual(self.h.snap()['memory_status']['chapters'], 1)

    def test_expansion_then_two_corrections_completes_in_same_batch(self):
        self.provider.generate.return_value = ({'title': '验伤', 'text': BAD, 'changes': []}, USAGE)
        original_repair = self.repair
        def repair_twice(ctx, draw, chapter, feedback, minimum):
            if BAD in chapter['text']:
                return original_repair(ctx, draw, chapter, feedback, minimum)
            return apply_repair_edits(chapter, feedback['repair_targets'], {'edits': [{
                'issue_ids': [t['issue_id'] for t in feedback['repair_targets']], 'before': FIXED,
                'after': '药师转身交还簿子。', 'explanation': '补全归还簿子的动作。'}]}), USAGE
        def twice_review(ctx, chapter, minimum, **kw):
            result, usage = review(chapter['text'], ctx.get('repair_targets', []))
            if FIXED in chapter['text']:
                result.update(passed=False, issues=[{'category': 'language', 'severity': 'must_fix',
                    'quote': FIXED, 'explanation': '交还簿子的动作需要明确。'}])
                result['layers']['language']['passed'] = False
            if '药师转身交还簿子。' in chapter['text']:
                for check in result.get('repair_checks', []):check['quote'] = '药师转身交还簿子。'
            return result, usage
        self.provider.repair.side_effect = repair_twice
        self.provider.review.side_effect = twice_review
        job = self.start(quality_limits={'expansions': 1, 'repairs': 2})
        self.assertEqual(job['status'], 'completed', job['error'])
        self.assertEqual(job['payload']['automatic_quality_rounds'], {'expansions': 1, 'repairs': 2})
        self.provider.generate.assert_called_once(); self.provider.rewrite.assert_called_once()
        self.assertEqual(self.provider.repair.call_count, 2)

    def test_optional_and_review_findings_do_not_trigger_edits(self):
        self.provider.review.side_effect = lambda ctx, d, n, **kw: review(d['text'], severity='review')
        self.assertEqual(self.start()['status'], 'completed')
        self.provider.repair.assert_not_called(); self.provider.rewrite.assert_not_called()

    def test_zero_limit_preserves_text_and_resume_can_adjust_without_regeneration(self):
        job = self.start(quality_limits={'expansions': 1, 'repairs': 0})
        self.assertEqual(job['error']['code'], 'MODEL_REVIEW_FAILED')
        self.assertIn('0 / 0', job['error']['message']); self.assertIn('1 项必改', job['error']['message'])
        draft_id = job['payload']['draft_id']
        self.assertEqual(self.store.draft(self.pid, self.bid, draft_id)['text'], TEXT)
        self.worker.control(self.pid, self.bid, self.rid, 'resume', options={'quality_limits': {'expansions': 1, 'repairs': 1}})
        self.worker.tick(); self.assertEqual(self.job()['status'], 'completed')
        self.assertEqual(self.job()['payload']['draft_id'], draft_id)
        self.provider.generate.assert_called_once(); self.provider.repair.assert_called_once()

    def test_unresolved_original_problem_blocks_save_even_if_overall_passed(self):
        self.provider.review.side_effect = lambda ctx, d, n, **kw: review(d['text'], ctx.get('repair_targets', []), resolved=False)
        job = self.start(quality_limits={'expansions': 1, 'repairs': 1})
        self.assertEqual(job['error']['code'], 'MODEL_REVIEW_FAILED')
        self.assertEqual(job['error']['details']['remaining_issues'], 1)
        self.assertIn('1 / 1', job['error']['message'])
        self.assertEqual(self.h.snap()['counts']['chapters'], 0)

    def test_manual_review_never_modifies_or_saves_text(self):
        d = self.store.create_draft(self.pid, self.bid, {'title': '验伤', 'text': TEXT, 'target_chars': 100})
        job = self.start(operation='review', draft_id=d['id'], draft_version=d['version'])
        self.assertEqual(self.store.draft(self.pid, self.bid, d['id'])['text'], TEXT)
        self.provider.generate.assert_not_called(); self.provider.repair.assert_not_called(); self.provider.rewrite.assert_not_called()
        self.assertEqual(self.h.snap()['counts']['chapters'], 0)

    def test_legacy_rounds_classify_saved_input_versions(self):
        self.assertEqual(automatic_rounds({'quality_round': 2}, {'rewrite_history': [{'text': BAD}, {'text': TEXT}]}, 100),
                         {'expansions': 1, 'repairs': 1})

    def test_limits_are_nonnegative_integers_without_hidden_ceiling(self):
        self.assertEqual(quality_limits({'expansions': 1000, 'repairs': 9000})['repairs'], 9000)
        for value in (None, {}, {'expansions': -1, 'repairs': 1}, {'expansions': True, 'repairs': 1}, {'expansions': 1.5, 'repairs': 1}):
            with self.subTest(value=value), self.assertRaises(AppError): quality_limits(value)


if __name__ == '__main__': unittest.main()
