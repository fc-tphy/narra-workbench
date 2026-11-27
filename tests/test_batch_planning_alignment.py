import copy
import unittest
from unittest.mock import Mock

import test_story_workspace as fixtures
from test_chapter_segments import segment_output
from novel_app.story_workspace import scaffold, expand_character_alignment, apply_stage_output, planning_view, character_alignment_stages
from novel_app.chapter_segments import segment_request
from novel_app.store import Store
from novel_app.planning_references import planning_references
from novel_app.planning import planning_context
from novel_app.plan_completion import completion_targets, validate_completion
from novel_app.logic import AppError, dump
from novel_app.memory import memory_settings


class BatchPlanningAlignmentTests(unittest.TestCase):
    def setUp(self):
        self.h = fixtures.StoryWorkspaceTests(methodName='runTest')
        self.h.setUp()

    def tearDown(self):
        self.h.tearDown()

    def test_final_alignment_sees_completed_ranges_and_new_cast(self):
        seen = []
        def complete(context, targets, notes='', *args):
            result, usage = self.h.output(context, targets, notes, *args)
            if context.get('chapter_segment_request'):
                result['chapter_segments'][0]['goal'] = '甲与乙争夺古府，两人分开后乙返回故乡。'
            if context.get('planning_stage_kind') == 'character_alignment':
                seen.append((context, targets))
            return result, usage
        self.h.provider.complete_planning.side_effect = complete
        job = self.h.start(replace_planning=True, restart_from_beginning=True)
        self.assertEqual(job['status'], 'applied', job.get('error'))
        self.assertTrue(seen)
        for context, targets in seen:
            self.assertIn('乙返回故乡', context['workspace']['units'][0]['goal'])
            self.assertTrue(targets)
        people = job['working_state']['characters']
        self.assertEqual({t['target_id'] for _, ts in seen for t in ts}, {c['id'] for c in people})
        # Actual request boundary carries newly generated details, not only
        # the pre-volume book overview or stale character planned_arc.
        context, targets = seen[0]
        self.h.provider._request = Mock(return_value=({}, {}))
        type(self.h.provider).complete_planning(self.h.provider, context, targets)
        wire = self.h.provider._request.call_args.args[1]
        self.assertTrue(wire['planning_references']['volumes'])
        self.assertEqual(wire['context']['memory_selection']['historical_manuscripts_sent'], 0)

    def test_alignment_expansion_is_replayable_and_preserves_custom_arcs(self):
        state = self.h.snap()['state']
        state['characters'] = [{'id':'old', 'name':'旧人', 'planned_arc':'作者确定的路线'}]
        state, stages = scaffold(state, {'location_count':2})
        payload = {'working_state':state, 'config':{}, 'stages':stages, 'step':len(stages)-1}
        state['characters'].append({'id':'new', 'name':'新人', 'planned_arc':'前一阶段生成'})
        self.assertTrue(expand_character_alignment(payload))
        self.assertEqual({t['target_id'] for t in payload['stages'][-1]['targets']}, {'new'})
        self.assertEqual({t['field'] for t in payload['stages'][-1]['targets']}, {'planned_arc','first_appearance'})
        saved = copy.deepcopy(payload)
        self.assertFalse(expand_character_alignment(payload))
        self.assertEqual(payload, saved)

    def test_restart_ranges_can_be_shorter_than_old_manuscript(self):
        state = self.h.snap()['state']
        volume = state['volumes'][0]
        volume['chapter_count_estimate'] = 3
        state['chapters'] = [{'id':str(i), 'volume_id':volume['id']} for i in range(10)]
        working, stages = scaffold(state, {'location_count':2, 'replace_planning':True, 'restart_from_beginning':True})
        stage = next(s for s in stages if s.get('kind') == 'chapter_segments')
        config = {'restart_from_beginning':True}
        request = segment_request(planning_view(working, config), stage)
        payload = {'working_state':working, 'stages':[stage], 'step':0, 'config':config, 'summaries':[], 'context':{}}
        apply_stage_output(payload, segment_output(request))
        self.assertEqual(payload['working_state']['chapters'], state['chapters'])
        self.assertEqual(payload['working_state']['units'][-1]['chapter_end'], 3)

    def test_character_alignment_receives_actual_departure_not_old_arc(self):
        context = {'planning_stage_kind':'character_alignment', 'contract':{}, 'workspace':{
            'characters':[{'id':'a','name':'苌七','planned_arc':'第一卷早期返回'}],
            'volumes':[{'id':'v','seq':1,'title':'古府','summary':'古府夺宝','time_span':'两年'}],
            'units':[{'id':'u','seq':1,'volume_id':'v','chapter_range':'37—49',
                      'end_state':'苌七拿到药物，两年后返回故乡。'}]}}
        result = planning_references(context, [{'kind':'character','target_id':'a'}])
        self.assertEqual(result['character_mentions'][0]['chapter_range'], '37—49')
        self.assertIn('两年后', result['character_mentions'][0]['excerpts'][0]['text'])

    def test_current_realm_survives_later_daily_training_and_historical_reads(self):
        state = {'characters':[{'id':'a','name':'甲','realm':'炼气后期','state_at_day':0}], 'world_day':50,
                 'facts':[{'kind':'world','entity_id':'a','property':'realm','value':'筑基初期','world_day':20,'source':{'revision_id':'r1'}},
                          {'kind':'world','entity_id':'a','property':'cultivation','value':'照常运功','world_day':40,'source':{'revision_id':'r2'}},
                          {'kind':'belief','entity_id':'a','property':'realm','value':'金丹','world_day':45,'source':{'revision_id':'r3'}}]}
        self.assertEqual(Store.project_characters(state)[0]['realm'], '筑基初期')
        self.assertEqual(Store.project_characters(state, 10)[0]['realm'], '炼气后期')
        state['characters'][0].update(introduction_status='planned', realm='元婴')
        state['facts'] = []
        self.assertEqual(Store.project_characters(state)[0]['realm'], '')

    def test_shorter_character_name_does_not_inherit_another_persons_events(self):
        context = {'planning_stage_kind':'character_alignment', 'contract':{}, 'workspace':{
            'characters':[{'id':'short','name':'陆承'}, {'id':'long','name':'陆承钧'}],
            'volumes':[{'id':'v','seq':1,'title':'中域'}],
            'units':[{'id':'only_long','seq':1,'volume_id':'v',
                      'end_state':'陆承钧取得中枢，离开旧地。'},
                     {'id':'both','seq':2,'volume_id':'v',
                      'end_state':'陆承钧已经远行。陆承留在坊市，继续巡查。'}]}}
        result = planning_references(context, [{'kind':'character','target_id':'short'},
                                               {'kind':'character','target_id':'long'}])
        short = [row for row in result['character_mentions'] if row['character_id']=='short']
        self.assertEqual([row['record_id'] for row in short], ['both'])
        self.assertIn('留在坊市', dump(short))
        self.assertNotIn('陆承钧', dump(short))
        long = [row for row in result['character_mentions'] if row['character_id']=='long']
        self.assertEqual({row['record_id'] for row in long}, {'only_long','both'})

    def test_alignment_splits_groups_to_preserve_each_persons_intermediate_events(self):
        people = [{'id':str(i),'name':'人物'+str(i)} for i in range(8)]
        state = {'contract':{}, 'characters':people, 'volumes':[{'id':'v','seq':1,'title':'大卷'}],
                 'units':[{'id':'u'+p['id']+'-'+str(j),'seq':i*8+j,'volume_id':'v',
                           'chapter_range':str(j), 'time_span':'第三年',
                           **{k:p['name']+'在本段争取自己的成果。'+'当期经历与后续影响。'*30
                              for k in ('end_state','growth_plan','handoff')}}
                          for i,p in enumerate(people) for j in range(14)]}
        stages = character_alignment_stages(state, people, replace=True)
        self.assertGreater(len(stages), 1)
        self.assertEqual({t['target_id'] for s in stages for t in s['targets']}, {p['id'] for p in people})
        for stage in stages:
            refs = planning_references({'workspace':state,'contract':{},'planning_stage_kind':'character_alignment'},stage['targets'])
            self.assertTrue(all(c['complete'] and c['included_records']==14 for c in refs['character_coverage']))
            self.assertLessEqual(len(dump(refs)), memory_settings({})['context_chars'])

    def test_single_character_partial_coverage_is_explicit(self):
        state = {'contract':{}, 'characters':[{'id':'a','name':'甲'}],
                 'volumes':[{'id':'v','seq':1,'title':'大卷'}],
                 'units':[{'id':str(i),'seq':i,'volume_id':'v','chapter_range':str(i),
                           'end_state':'甲取得成果。'+'经历与后续影响。'*60} for i in range(200)]}
        stages = character_alignment_stages(state, state['characters'], replace=True)
        self.assertEqual(len(stages), 1)
        refs = planning_references({'workspace':state,'contract':{},'planning_stage_kind':'character_alignment'},stages[0]['targets'])
        coverage = refs['character_coverage'][0]
        self.assertEqual(coverage['available_records'], 200)
        self.assertLess(coverage['included_records'], 200)
        self.assertFalse(coverage['complete'])
        self.assertGreater(refs['omitted_records'], 0)
        self.assertLessEqual(len(dump(refs)), memory_settings({})['context_chars'])

    def test_long_book_overview_cannot_crowd_out_targeted_character_outcomes(self):
        names = ['主角', '甲', '乙', '丙', '丁', '苌七', '戊', '己']
        people = [{'id':str(i), 'name':name} for i, name in enumerate(names)]
        volumes = [{'id':str(i), 'seq':i, 'title':'卷' + str(i),
                    **{k:'本卷发生了许多事情。' * 100 for k in
                       ('summary', 'turning_point', 'ending', 'growth_plan', 'time_span')}} for i in range(1,13)]
        units = [{'id':'u' + p['id'], 'seq':i, 'volume_id':'1', 'chapter_range':'25—36',
                  'goal':p['name'] + '进入古府。' * 100,
                  'end_state':p['name'] + '取得药材，在第一年末离开古府返回故乡。'} for i,p in enumerate(people)]
        context = {'contract':{}, 'planning_stage_kind':'character_alignment',
                   'workspace':{'characters':people, 'volumes':volumes, 'units':units}}
        result = planning_references(context, [{'target_id':p['id']} for p in people])
        self.assertEqual({r['name'] for r in result['character_mentions']}, set(names))
        self.assertIn('第一年末离开', dump(next(r for r in result['character_mentions'] if r['name']=='苌七')))
        self.assertEqual(len(result['volumes']), 12)
        self.assertLessEqual(len(dump(result)), memory_settings({})['context_chars'])

    def test_next_seed_does_not_rewind_a_segment_completed_early(self):
        state = self.h.snap()['state']; vid = state['volumes'][0]['id']
        state['units'] = [{'id':str(i),'volume_id':vid,'seq':i,'status':'候选',
                           'range_scope':'volume','chapter_start':(i-1)*10+1,'chapter_end':i*10} for i in (1,2)]
        state['chapters'] = [{'id':'c','volume_id':vid,'seq':4,'chars':100,'unit_id':'2'}]
        actual = planning_context(state, {'seq':5,'volume_id':vid})
        self.assertEqual(actual['current_unit']['id'], '2')
        historical = planning_context(state, {'seq':3,'volume_id':vid})
        self.assertEqual(historical['current_unit']['id'], '1')
        explicit = planning_context(state, {'seq':5,'volume_id':vid,'unit_id':'1'})
        self.assertEqual(explicit['current_unit']['id'], '1')

    def test_wire_keys_restore_exact_ids_without_guessing_unknown_references(self):
        targets = [{'kind':'character','target_id':'char_8974cc4bc6079608ff42','field':'planned_arc',
                    'key':'character:char_8974cc4bc6079608ff42:planned_arc'},
                   {'kind':'character','target_id':'char_8974cc5ee0a335eca3c4','field':'planned_arc',
                    'key':'character:char_8974cc5ee0a335eca3c4:planned_arc'}]
        wire = completion_targets(targets)
        self.assertEqual([t['key'] for t in wire], ['field_1','field_2'])
        result = {'summary':'对齐人物', 'fills':[{'key':'field_2','value':'第二人'}, {'key':'field_1','value':'第一人'}]}
        validate_completion(result, targets)
        self.assertEqual([f['key'] for f in result['fills']], [targets[1]['key'],targets[0]['key']])
        result['fills'][0]['key'] = 'field_3'
        with self.assertRaises(AppError): validate_completion(result, targets)

    def test_next_seed_advances_after_a_closed_segment_before_its_estimated_end(self):
        state = self.h.snap()['state']; vid = state['volumes'][0]['id']
        state['units'] = [{'id':str(i), 'volume_id':vid, 'seq':i,
                           'status':'已结束' if i == 1 else '候选',
                           'range_scope':'volume', 'chapter_start':(i-1)*10+1, 'chapter_end':i*10}
                          for i in (1,2)]
        state['chapters'] = [{'id':'c', 'volume_id':vid, 'seq':4, 'chars':100, 'unit_id':'1'}]
        self.assertEqual(planning_context(state, {'seq':5, 'volume_id':vid})['current_unit']['id'], '2')
        # Re-reading earlier text and deliberately editing the old segment
        # must keep their original scope.
        self.assertEqual(planning_context(state, {'seq':3, 'volume_id':vid})['current_unit']['id'], '1')
        self.assertEqual(planning_context(state, {'seq':5, 'volume_id':vid, 'unit_id':'1'})['current_unit']['id'], '1')


if __name__ == '__main__':
    unittest.main()
