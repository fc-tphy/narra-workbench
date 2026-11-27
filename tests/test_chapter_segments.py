"""Chapter ranges stay coarse, preserve author records, and route volume-local writing."""
import copy
import json
import unittest

from novel_app.chapter_segments import covered, range_of, segment_request, segment_stage, validate_segments
from novel_app.logic import AppError
from novel_app.planning import planning_context
from novel_app.prose import model_context
from novel_app.seed import blank_state


def segment_output(request):
    existing = request.get('existing_units', [])
    count = request['chapter_count']
    n = max(len(existing), min(3, count))
    rows = []
    for i in range(n):
        old = existing[i] if i < len(existing) else {}
        bounds = range_of(old) if not request.get('replace') else None
        a, b = bounds or (i * count // n + 1, (i + 1) * count // n)
        rows.append({'existing_unit_id': old.get('id', ''), 'chapter_start': a, 'chapter_end': b,
                     'title': '故事阶段 %s' % (i + 1), 'goal': '争取离宫，建立自己的盟友',
                     'turning_point': '原有盟友拒绝共同出宫，她改变自己的条件',
                     'end_state': '离宫条件已达成，留下的承诺仍需兑现', 'pacing': '相处建立信任，再作选择，最后消化离别',
                     'handoff': '旧日承诺影响进入新生活的选择'})
    return {'summary': '按阶段推进本卷故事。', 'fills': [], 'chapter_segments': rows}


class SegmentRoutingTests(unittest.TestCase):
    def setUp(self):
        self.state = blank_state({'volume_count': 2})
        self.vid = self.state['volumes'][1]['id']
        self.state['units'] = [dict(id='u%s' % i, volume_id=self.vid, seq=i, status='候选',
                                   range_scope='volume', chapter_start=a, chapter_end=b,
                                   title='阶段%s' % i, goal='独立故事', turning_point='局面改变', end_state='阶段结果', pacing='张弛')
                               for i, (a, b) in enumerate(((1, 2), (3, 6), (7, 10)), 1)]
        self.state['chapters'] = [dict(id='c%s' % i, seq=i + 100, chars=100, volume_id=self.vid,
                                       plan_id='p%s' % i, unit_id='u1') for i in range(1, 4)]

    def test_new_chapter_selects_range_in_this_volume_not_previous_unit(self):
        result = planning_context(self.state, {'volume_id': self.vid, 'seq': 104})
        self.assertEqual(result['current_unit']['id'], 'u2')
        self.assertEqual(result['chapter_position']['volume_chapter'], 4)
        self.assertEqual(result['chapter_position']['remaining_in_segment'], 3)
        self.assertEqual(result['previous_unit']['id'], 'u1')
        self.assertEqual(result['next_unit']['id'], 'u3')

    def test_saved_chapter_review_and_explicit_author_unit_are_stable(self):
        result = planning_context(self.state, {'volume_id': self.vid, 'chapter_id': 'c2', 'seq': 102})
        self.assertEqual(result['current_unit']['id'], 'u1')
        self.assertEqual(result['chapter_position']['volume_chapter'], 2)
        explicit = planning_context(self.state, {'volume_id': self.vid, 'seq': 104, 'unit_id': 'u3'})
        self.assertEqual(explicit['current_unit']['id'], 'u3')

    def test_legacy_global_ranges_are_not_silently_reinterpreted(self):
        self.state['units'][1].update(chapter_range='271—283')
        for u in self.state['units']:
            u.pop('range_scope')
        result = planning_context(self.state, {'volume_id': self.vid, 'seq': 104})
        self.assertEqual(result['current_unit']['id'], 'u1')
        self.assertIsNone(result['chapter_position']['chapter_start'])

    def test_segment_and_neighbors_survive_bounded_memory_without_manuscripts(self):
        plan = {'volume_id': self.vid, 'seq': 104}
        story = planning_context(self.state, plan)
        data = model_context({'contract': {}, 'plan': plan, 'story_planning': story,
                              'all_saved_chapters': [{'text': '不能发出的历史正文'}]}, 'planning')
        self.assertEqual(data['story_planning']['chapter_position']['volume_chapter'], 4)
        self.assertEqual(data['story_planning']['current_unit']['id'], 'u2')
        self.assertEqual(data['story_planning']['next_unit']['id'], 'u3')
        self.assertNotIn('不能发出的历史正文', json.dumps(data, ensure_ascii=False))


class SegmentValidationTests(unittest.TestCase):
    def setUp(self):
        self.request = {'chapter_count': 30, 'existing_units': [], 'replace': True}

    def test_gaps_overlaps_invalid_numbers_and_missing_payoff_are_rejected(self):
        for edit in (lambda x: x[1].update(chapter_start=12), lambda x: x[1].update(chapter_start=10),
                     lambda x: x[0].update(chapter_start=True), lambda x: x[-1].update(chapter_end=29),
                     lambda x: x[0].update(end_state='待补充')):
            output = segment_output(self.request); edit(output['chapter_segments'])
            with self.subTest(output=output), self.assertRaises(AppError):
                validate_segments(output, self.request)

    def test_existing_ids_and_author_text_preserved_but_placeholders_can_be_filled(self):
        self.request.update(replace=False, existing_units=[{'id': 'old', 'title': '作者的故事', 'goal': '待补充'}])
        rows = validate_segments(segment_output(self.request), self.request)
        self.assertEqual(rows[0]['title'], '作者的故事')
        self.assertNotEqual(rows[0]['goal'], '待补充')
        for ids in ('foreign', ''):
            output = segment_output(self.request); output['chapter_segments'][0]['existing_unit_id'] = ids
            with self.assertRaises(AppError): validate_segments(output, self.request)

    def test_existing_ranges_require_explicit_replan_to_move(self):
        self.request.update(replace=False, existing_units=[{'id': 'old', 'range_scope': 'volume', 'chapter_start': 1, 'chapter_end': 9}])
        output = segment_output(dict(self.request, replace=True))
        with self.assertRaises(AppError): validate_segments(output, self.request)
        self.request['replace'] = True
        self.assertEqual(validate_segments(output, self.request)[0]['chapter_end'], 10)


class SegmentWorkflowTests(unittest.TestCase):
    def setUp(self):
        from test_story_workspace import StoryWorkspaceTests
        self.h = StoryWorkspaceTests(methodName='runTest'); self.h.setUp()
        self.volume = self.h.snap()['state']['volumes'][0]

    def tearDown(self): self.h.tearDown()

    def test_volume_generation_is_one_preview_call_and_preserves_manuscript_and_other_data(self):
        h = self.h
        h.mutate('unit', {'id': 'old', 'volume_id': self.volume['id'], 'title': '已有故事', 'seq': 1})
        revision = h.publish('宫门合拢，她仍然记得旧日的承诺。', [])
        h.mutate('volume', {'title': '下一卷', 'target_chars': 1000})
        before = h.snap()
        job = h.start(scope='volume_segments', volume_id=self.volume['id'], chapter_count=30)
        self.assertEqual(job['status'], 'completed', job.get('error'))
        self.assertFalse(job['auto_apply']); self.assertEqual(job['counts']['volumes'], 1)
        self.assertEqual(len(job['stages']), 1); self.assertEqual(h.provider.complete_planning.call_count, 1)
        self.assertEqual(h.snap()['branch']['head'], before['branch']['head'])
        h.service.apply(h.pid, h.bid, job['id'], before['branch']['head'])
        after = h.snap()['state']
        for key in ('chapters', 'plans', 'characters', 'world_bible', 'world_map', 'contract', 'milestones', 'facts'):
            self.assertEqual(after[key], before['state'][key], key)
        self.assertEqual(after['volumes'][1], before['state']['volumes'][1])
        self.assertEqual(after['volumes'][0]['chapter_count_estimate'], 30)
        self.assertEqual(after['units'][0]['id'], 'old'); self.assertEqual(len(after['units']), 3)
        self.assertTrue(covered(after['units'], 30))
        self.assertEqual(h.store.revision(h.pid, h.bid, revision['revision_id'])['text'], revision['text'])

    def test_changing_book_before_adoption_preserves_both_results(self):
        h = self.h
        job = h.start(scope='volume_segments', volume_id=self.volume['id'], chapter_count=20)
        h.mutate('book_plan', {'story_outline': '作者的新主线', 'ending': '新结局'})
        with self.assertRaises(AppError) as error:
            h.service.apply(h.pid, h.bid, job['id'], h.snap()['branch']['head'])
        self.assertEqual(error.exception.code, 'STALE_PLANNING_CONTEXT')
        self.assertEqual(h.snap()['state']['units'], [])
        self.assertEqual(h.service.get(h.pid, h.bid, job['id'])['status'], 'completed')

    def test_full_book_generates_segments_without_creating_individual_chapter_plans(self):
        h = self.h
        h.mutate('volume', {**self.volume, 'target_chars': 100000})
        job = h.start()
        self.assertEqual(job['status'], 'applied', job.get('error'))
        self.assertEqual(sum(s.get('kind') == 'chapter_segments' for s in job['stages']), 1)
        self.assertEqual(h.snap()['state']['plans'], [])
        self.assertTrue(covered(h.snap()['state']['units'], 1000))

    def test_manual_ranges_reject_overlap_and_can_be_cleared_without_losing_story(self):
        h = self.h
        base = {'volume_id': self.volume['id'], 'title': '故事', 'seq': 1}
        h.mutate('unit', dict(base, id='a', chapter_start=1, chapter_end=10, pacing='起伏'))
        with self.assertRaises(AppError): h.mutate('unit', dict(base, id='b', chapter_start=10, chapter_end=12))
        with self.assertRaises(AppError): h.mutate('unit', dict(base, id='b', chapter_start=12, chapter_end=10))
        h.mutate('unit', dict(base, id='a', chapter_start=None, chapter_end=None, chapter_range=''))
        row = h.snap()['state']['units'][0]
        self.assertIsNone(range_of(row)); self.assertEqual(row['pacing'], '起伏')

    def test_real_provider_payload_uses_segment_schema_and_keeps_memory_bounded(self):
        from novel_app.provider import Provider
        h = self.h
        context = h.store.context(h.pid, h.bid)
        request = segment_request(h.snap()['state'], segment_stage(self.volume, 20))
        context['chapter_segment_request'] = request
        context['all_saved_chapters'] = [{'text': '不能发出的历史正文'}]
        h.h.invoke(lambda: Provider.complete_planning(h.provider, context, []), [segment_output(request)])
        sent = json.loads(h.h.requests[-1]['messages'][1]['content'])
        self.assertEqual(sent['context']['chapter_segment_request'], request)
        self.assertNotIn('不能发出的历史正文', json.dumps(sent, ensure_ascii=False))
        self.assertIn('chapter_segments', h.h.requests[-1]['messages'][0]['content'])


if __name__ == '__main__': unittest.main()
