"""Regression cases found while auditing repeated batch interruptions."""
import copy
import json
import unittest
from contextlib import contextmanager
from unittest.mock import Mock, patch

import test_prose_policy as fixture
import test_auto_memory_planning as memory_fixture
from novel_app.logic import AppError, dump, uid
from novel_app.provider import Provider
from novel_app.repairs import apply_repair_edits
from novel_app.review_rules import prompt_rule_references
from novel_app.usage import aggregate_usage

BAD = '药师把银签搁回布上。'
FIXED = '药师收回手。'
TEXT = BAD + '\n\n' + fixture.TEXT
USAGE = {'engine': 'api', 'input_tokens': 100, 'output_tokens': 50, 'cost': .001}


class PipelineAuditTests(unittest.TestCase):
    def setUp(self):
        self.h = fixture.ProsePolicyTests(methodName='runTest'); self.h.setUp()
        self.store, self.worker, self.provider = self.h.store, self.h.worker, self.h.provider
        self.pid, self.bid = self.h.pid, self.h.bid
        self.provider.generate = Mock(return_value=({'title': '验伤', 'text': TEXT, 'changes': []}, USAGE))
        self.provider.review = Mock(return_value=(copy.deepcopy(fixture.GOOD), USAGE))
        self.requests = []

    def tearDown(self): self.h.tearDown()

    def start(self, **extra):
        self.rid = self.worker.create_run(self.pid, self.bid, {'idempotency_key': uid('run'),
            'expected_head': self.h.snap()['branch']['head'], 'engine': 'api', 'mode': 'automatic',
            'max_chapters': 1, 'budget': 10, **extra})['run_id']
        self.drain()
        return self.job()

    def drain(self):
        for _ in range(10):
            if not self.worker.tick(): break

    def job(self):
        return next(r for r in self.worker.list_runs(self.pid, self.bid) if r['id'] == self.rid)['jobs'][0]

    def rule(self):
        self.store.mutate(self.pid, self.bid, self.h.snap()['branch']['head'], 'style',
            {'id': 'local-rule', 'scope': '全书', 'description': '动作准确',
             'priority': 'must_fix', 'term': BAD})

    @staticmethod
    def response(report=None, **extra):
        return {'id': 'paid-response', 'choices': [{'finish_reason': 'stop',
            'message': {'content': dump(fixture.GOOD if report is None else report)}}],
            'usage': {'prompt_tokens': 100, 'completion_tokens': 50}, **extra}

    @contextmanager
    def wire(self, *responses):
        sequence = iter(responses)
        def opened(request, **kwargs):
            self.requests.append(json.loads(request.data))
            raw = next(sequence)
            class Response:
                def __enter__(self): return self
                def __exit__(self, *args): pass
                def read(self, size): return dump(raw).encode()
            return Response()
        with patch('urllib.request.build_opener') as opener:
            opener.return_value.open.side_effect = opened
            yield

    def test_all_internal_rule_markers_are_separate_from_author_ids(self):
        markers = ['MODEL-REVIEW', 'FR-009', 'FR-016', 'CHAPTER-LENGTH']
        data = {'context': {'language_rules': [{'id': 'author-rule'}]},
                'feedback': {'issues': [{'rule_ids': markers + ['author-rule']}]},
                'chapter': {'text': 'FR-009 与 CHAPTER-LENGTH 是原文。'}}
        original = copy.deepcopy(data)
        clean = prompt_rule_references(data)
        self.assertEqual(clean['feedback']['issues'][0]['rule_ids'], ['author-rule'])
        self.assertEqual(data, original); self.assertEqual(clean['chapter'], data['chapter'])
        report = copy.deepcopy(fixture.GOOD)
        report['issues'] = [{'category': 'language', 'severity': 'review', 'quote': BAD,
                             'explanation': '核对动作。', 'rule_ids': markers}]
        self.provider.validate_review(report, {}, {'text': TEXT})
        self.assertEqual(report['issues'][0]['rule_ids'], [])
        # An author may own an ID with the same spelling; their priority still applies.
        report['issues'][0].update(severity='must_fix', rule_ids=['FR-009'])
        report['passed'] = report['layers']['language']['passed'] = False
        with self.assertRaises(AppError) as caught:
            self.provider.validate_review(report, {'language_rules': [{'id': 'FR-009', 'priority': 'optional'}]}, {'text': TEXT})
        self.assertEqual(caught.exception.details['review_validation']['reason'], 'priority')

    def test_malformed_choice_container_retries_review_and_keeps_usage(self):
        self.provider.review = Mock(wraps=Provider.review.__get__(self.provider))
        with self.wire(self.response(choices={'bad': 'shape'}), self.response()):
            job = self.start()
        self.assertEqual(job['status'], 'completed', job['error'])
        self.assertEqual(len(self.requests), 2); self.provider.generate.assert_called_once()
        self.assertEqual(len(job['payload']['review_failures']), 1)
        self.assertEqual(job['payload']['review_failures'][0]['usage']['input_tokens'], 100)

    def test_malformed_usage_never_breaks_aggregation_or_undercounts_cost(self):
        for cached in ('20', {}, [], -1, True, 101):
            with self.subTest(cached=cached):
                raw = self.response(usage={'prompt_tokens': 100, 'completion_tokens': 50,
                    'prompt_tokens_details': {'cached_tokens': cached}})
                with self.wire(raw):
                    result, usage = Provider.review(self.provider, {}, {'title': '章', 'text': TEXT}, 100)
                total = aggregate_usage({'attempts': [{'usage': usage}, {'usage': usage}]})
                self.assertIsNone(total['cached_input_tokens'])
                self.assertAlmostEqual(total['cost'], .0004)
                self.assertTrue(usage['cost_is_estimate'])
                self.assertEqual(usage['usage_adjustments'][0]['received'], cached)

    def test_legacy_malformed_usage_remains_unknown_instead_of_throwing(self):
        for key in ('input_tokens', 'output_tokens', 'cached_input_tokens', 'reasoning_tokens', 'cost'):
            for bad in ('10', {}, -1, True):
                with self.subTest(key=key, bad=bad):
                    result = aggregate_usage({'attempts': [{'usage': {**USAGE, key: bad}}, {'usage': USAGE}]})
                    self.assertIsNone(result[key])

    def test_malformed_memory_fields_trigger_review_retry_before_publication(self):
        self.provider.review = Mock(wraps=Provider.review.__get__(self.provider))
        bad = copy.deepcopy(fixture.GOOD)
        bad['changes'] = [{'kind': 'world', 'text': '药师收回手。', 'quote': BAD,
                          'entity_id': ['药师'], 'property': ['动作'], 'known_by': [{'id': '药师'}]}]
        with self.wire(self.response(bad), self.response()): job = self.start()
        self.assertEqual(job['status'], 'completed', job['error'])
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(job['payload']['review_failures'][0]['error']['kind'], 'review_schema')
        self.assertEqual(self.h.snap()['counts']['chapters'], 1)

    def test_planning_with_a_non_string_pov_keeps_its_paid_response(self):
        context = self.h.context()
        instruction = {'start_day': 0, 'volume_progress': {}, 'volume_ending': False}
        plan = {'title': '渡口', 'goal': '抵达渡口', 'pov': {'name': '主角'},
                'world_start': 0, 'world_end': 1,
                'scenes': [{'title': '渡河', 'purpose': '过河', 'setting': '渡口'}]}
        with self.wire(self.response(plan)), self.assertRaises(AppError) as caught:
            Provider.plan_next(self.provider, context, instruction)
        self.assertEqual(caught.exception.code, 'INVALID_MODEL_OUTPUT')
        self.assertEqual(caught.exception.details['usage']['provider_response_id'], 'paid-response')

    def test_invalid_required_usage_is_unknown_without_discarding_text(self):
        for key in ('prompt_tokens', 'completion_tokens'):
            with self.subTest(key=key):
                raw = self.response(usage={'prompt_tokens': 100, 'completion_tokens': 50, key: True})
                with self.wire(raw):
                    output, usage = Provider.review(self.provider, {}, {'title': '章', 'text': TEXT}, 100)
                self.assertEqual(output, fixture.GOOD)
                self.assertIsNone(usage['cost'])

    def test_local_issue_identity_is_stable_until_text_or_rules_change(self):
        self.rule()
        draft = self.store.create_draft(self.pid, self.bid, {'title': '验伤', 'text': TEXT})
        first = self.store.review_draft(self.pid, self.bid, draft['id'])
        second = self.store.review_draft(self.pid, self.bid, draft['id'])
        self.assertEqual(first['review']['issues'], second['review']['issues'])
        self.store.update_draft(self.pid, self.bid, draft['id'], {'version': second['version'], 'text': TEXT + '门外有人。'})
        changed = self.store.review_draft(self.pid, self.bid, draft['id'])
        self.assertNotEqual(first['review']['issues'][0]['issue_id'], changed['review']['issues'][0]['issue_id'])

    def test_pause_after_paid_local_repair_reuses_result_on_resume(self):
        self.rule()
        def repair(ctx, draw, draft, feedback, minimum):
            output = apply_repair_edits(draft, feedback['repair_targets'], {'edits': [{
                'issue_ids': [t['issue_id'] for t in feedback['repair_targets']], 'before': BAD, 'after': FIXED}]})
            self.worker.control(self.pid, self.bid, self.rid, 'pause')
            return output, USAGE
        def review(ctx, draft, minimum, **kw):
            output = copy.deepcopy(fixture.GOOD)
            if ctx.get('repair_targets'):
                output['repair_checks'] = [{'issue_id': t['issue_id'], 'resolved': True,
                    'explanation': '动作已改好。', 'quote': FIXED} for t in ctx['repair_targets']]
            return output, USAGE
        self.provider.repair = Mock(side_effect=repair); self.provider.review.side_effect = review
        job = self.start(); before = copy.deepcopy(job['payload']['attempts'])
        self.assertEqual(job['status'], 'paused')
        self.assertEqual(self.store.draft(self.pid, self.bid, job['payload']['draft_id'])['text'], TEXT)
        self.provider.repair.side_effect = AssertionError('A saved paid edit must not be requested again')
        self.worker.control(self.pid, self.bid, self.rid, 'resume'); self.drain()
        current = self.job()
        self.assertEqual(current['status'], 'completed', current['error'])
        self.provider.repair.assert_called_once(); self.provider.generate.assert_called_once()
        self.assertEqual(current['payload']['attempts'][:-1], before)
        self.assertEqual(self.store.draft(self.pid, self.bid, job['payload']['draft_id'])['text'], TEXT.replace(BAD, FIXED))

    def test_explicit_review_runs_even_when_automatic_review_is_disabled(self):
        with self.store.transaction() as db:
            branch, state = self.store.read_state(db, self.pid, self.bid)
            state['contract']['quality_policy'] = {'model_review': False, 'enforce_length': False}
            self.store._commit(db, self.pid, self.bid, state, '关闭自动审核', branch['head'])
        draft = self.store.create_draft(self.pid, self.bid, {'title': '验伤', 'text': TEXT})
        job = self.start(operation='review', draft_id=draft['id'], draft_version=draft['version'])
        self.assertEqual(job['status'], 'completed')
        self.provider.review.assert_called_once(); self.provider.generate.assert_not_called()
        after = self.store.draft(self.pid, self.bid, draft['id'])
        self.assertEqual(after['text'], TEXT); self.assertTrue(after['review']['model_checked'])
        self.assertEqual(self.h.snap()['counts']['chapters'], 0)

    def test_new_manual_review_really_rechecks_an_already_reviewed_draft(self):
        draft = self.store.create_draft(self.pid, self.bid, {'title': '验伤', 'text': TEXT})
        self.start(operation='review', draft_id=draft['id'], draft_version=draft['version'])
        first = self.store.draft(self.pid, self.bid, draft['id'])
        self.start(operation='review', draft_id=draft['id'], draft_version=first['version'])
        self.provider.review.assert_called(); self.assertEqual(self.provider.review.call_count, 2)
        self.provider.generate.assert_not_called()
        self.assertEqual(self.store.draft(self.pid, self.bid, draft['id'])['text'], TEXT)
        self.assertEqual(self.h.snap()['counts']['chapters'], 0)


class LegacyMemoryAuditTests(unittest.TestCase):
    def test_untyped_old_memory_is_readable_without_changing_formal_text(self):
        h = memory_fixture.AutomaticMemoryTests(methodName='runTest'); h.setUp()
        try:
            h.save('林舟将玉佩藏进木盒。', [{'kind': 'world', 'text': '林舟藏好玉佩。',
                'quote': '林舟将玉佩藏进木盒。', 'entity_id': ['lin'], 'property': {'field': 'location'},
                'known_by': ['lin'], 'value': '木盒'}])
            before = h.h.snap()['state']
            context = h.context(goal='玉佩木盒', seq=2, world_start=2)
            self.assertIn('林舟藏好玉佩', dump(context))
            self.assertEqual(h.h.snap()['state'], before)
        finally: h.tearDown()


if __name__ == '__main__': unittest.main()
