"""Current chapter positions and durable ideation at UI/service boundaries."""
import copy
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import test_features as features
import test_ideation_flow as ideation
from novel_app.logic import AppError
from novel_app.plan_completion import PlanningService


class ChapterPositionTests(unittest.TestCase):
    def setUp(self):
        self.h = features.FeatureTests(methodName='runTest'); self.h.setUp()
        self.store, self.pid, self.bid = self.h.store, self.h.pid, self.h.bid

    def tearDown(self): self.h.tearDown()

    def publish(self, title):
        d = self.store.create_draft(self.pid, self.bid, {'title': title, 'text': title + '。他推开门，走了进去。', 'target_chars': 1})
        self.store.save_manuscript(self.pid, self.bid, d['id'], {'expected_head': d['base_commit'], 'version': d['version']})
        return next(c for c in self.h.snap()['state']['chapters'] if c['id'] == d['chapter_id'])

    def assert_current_positions(self):
        state = self.h.snap()['state']; expected = [(c['seq'], c['title']) for c in sorted(state['chapters'], key=lambda c: c['seq'])]
        context = self.store.context(self.pid, self.bid)
        self.assertEqual([(r['seq'], r['title']) for r in context['all_saved_chapters']], expected)
        self.assertEqual(context['continuation_state']['latest_chapter']['seq'], expected[-1][0])
        for fmt in ('txt', 'md'):
            exported = self.store.export(self.pid, self.bid, fmt)
            text = Path(exported['path']).read_text()
            headings = [text.index('第%s章 %s' % pair) for pair in expected]
            self.assertEqual(headings, sorted(headings))
        view = self.store.commit_view(self.pid, self.bid, self.h.snap()['branch']['head'])
        self.assertEqual([(c['seq'], c['title']) for c in view['chapters']], expected)

    def test_reordering_updates_export_and_model_reference_without_mutating_revisions(self):
        a, b = self.publish('初见'), self.publish('离别')
        old_head = self.h.snap()['branch']['head']
        fork = self.store.fork(self.pid, self.bid, old_head, '原顺序')['branch_id']
        with self.store.connect() as db:
            before = [tuple(r) for r in db.execute('SELECT * FROM revisions ORDER BY id')]
        self.store.move_chapter(self.pid, self.bid, b['id'], 'up', old_head)
        self.assert_current_positions()
        self.assertEqual([r['seq'] for r in self.store.context(self.pid, fork)['all_saved_chapters']], [1, 2])
        historical = self.store.commit_view(self.pid, self.bid, old_head)
        self.assertEqual([(r['seq'], r['title']) for r in historical['chapters']], [(1, '初见'), (2, '离别')])
        with self.store.connect() as db:
            self.assertEqual(before, [tuple(r) for r in db.execute('SELECT * FROM revisions ORDER BY id')])

    def test_restored_chapter_renumbering_reaches_export_and_ai_context(self):
        self.publish('初见'); deleted = self.publish('离别')
        trash = self.store.trash_chapter(self.pid, self.bid, deleted['id'], self.h.snap()['branch']['head'])
        self.publish('归来')
        self.store.restore_trash(self.pid, self.bid, trash['id'], 'chapter', self.h.snap()['branch']['head'])
        self.assert_current_positions()
        self.assertEqual([(c['seq'], c['title']) for c in self.h.snap()['state']['chapters']], [(1, '初见'), (2, '离别'), (3, '归来')])

    def test_planning_single_field_uses_the_current_chapter_number(self):
        a, b = self.publish('初见'), self.publish('离别')
        self.store.move_chapter(self.pid, self.bid, b['id'], 'up', self.h.snap()['branch']['head'])
        service = PlanningService(self.store, self.h.provider)
        plan = service.prepare_field(self.pid, self.bid, {'scope': 'chapter', 'field': 'goal',
            'expected_head': self.h.snap()['branch']['head'], 'form': {'chapter_id': a['id'], 'volume_id': a['volume_id']}})
        self.assertEqual(plan['context']['planning_target_chapter']['seq'], 2)


class IdeationBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.h = ideation.IdeationFlowTests(methodName='runTest'); self.h.setUp()

    def tearDown(self): self.h.tearDown()

    def test_null_optional_collections_can_be_used_to_create_a_book(self):
        output = copy.deepcopy(ideation.OUTPUT)
        output['world_rules'] = None; output['opening']['scenes'] = None
        _, (validated, _) = self.h.request('all', output)
        task = self.h.complete(validated)
        project = self.h.store.create_project({'title': '新书', 'idea_id': task['id'], 'volume_count': 1})
        state = self.h.store.snapshot(project['project_id'], project['branch_id'])['state']
        self.assertEqual(state['plans'][0]['scenes'], [])
        self.assertEqual(state['facts'], [])

    def test_wrong_nested_idea_types_are_reported_with_the_paid_response(self):
        cases = [('rules', lambda o: o.update(world_rules={'rule': '灵气可修炼'})),
                 ('opening', lambda o: o.update(opening=['开篇'])),
                 ('scene', lambda o: o['opening'].update(scenes=['场景'])),
                 ('cause', lambda o: o['volumes'][0].update(cause={'event': '封山'})),
                 ('character', lambda o: o['characters'][0].update(goal=['修行'])),
                 ('day', lambda o: o['volumes'][0].update(day=True))]
        for label, mutate in cases:
            with self.subTest(label=label):
                output = copy.deepcopy(ideation.OUTPUT); mutate(output)
                with self.assertRaises(AppError) as caught: self.h.request('all', output)
                self.assertEqual(caught.exception.code, 'INVALID_MODEL_OUTPUT')
                self.assertEqual(caught.exception.details['usage']['output_tokens'], 200)
                self.assertIn('response', caught.exception.details)

    def test_malformed_legacy_idea_cannot_partially_create_a_project(self):
        output = copy.deepcopy(ideation.OUTPUT); output['opening']['scenes'] = 42
        task = self.h.complete(output)
        with self.assertRaises(AppError) as caught:
            self.h.store.create_project({'title': '新书', 'idea_id': task['id'], 'volume_count': 1})
        self.assertEqual(caught.exception.code, 'INVALID_MODEL_OUTPUT')
        self.assertEqual(self.h.store.projects(), [])

    def test_completed_idea_retry_survives_provider_setting_changes(self):
        task = self.h.complete()
        self.h.provider.save({'clear_key': True, 'max_output_tokens': 100000000})
        again = self.h.start('all')
        self.assertEqual(again['id'], task['id'])
        self.assertEqual(again['status'], 'completed')

    def test_conflicting_idea_key_is_rejected_after_provider_changes(self):
        self.h.complete(); self.h.provider.save({'clear_key': True})
        with self.assertRaises(AppError) as caught: self.h.start('title')
        self.assertEqual(caught.exception.code, 'IDEMPOTENCY_CONFLICT')


if __name__ == '__main__': unittest.main()
