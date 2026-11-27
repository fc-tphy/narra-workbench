"""Replay paid planning results when saved prose predates character profiles."""
import copy
import json
import unittest
from unittest.mock import Mock
import test_story_workspace as fixture
from novel_app.logic import AppError, dump, uid, digest
from novel_app.story_workspace import apply_fills, reuse_stage_output
from novel_app.character_planning import link_text_characters


class PlanningCastRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.StoryWorkspaceTests(methodName='runTest');self.h.setUp()
        self.store,self.service=self.h.store,self.h.service
        self.pid,self.bid=self.h.pid,self.h.bid
        self.h.publish('阿宁把药篓交给宋婆婆。她听说韩医师明天才会到渡口。',[])
    def tearDown(self):self.h.tearDown()
    def checkpoint(self):
        p=self.service.prepare(self.pid,self.bid,{'expected_head':self.h.snap()['branch']['head'],'chapters_per_volume':1,'location_count':2})
        if not p['working_state']['plans']:
            p['working_state']['plans'].append({'id':uid('plan'),'volume_id':p['working_state']['volumes'][0]['id'],'title':'','scenes':[]})
        plan=p['working_state']['plans'][0]
        target={'key':'chapter:'+plan['id']+':scene_lines','kind':'chapter','target_id':plan['id'],'field':'scene_lines','label':'场景安排','owner_title':'第一章','before':''}
        p.update(stages=[{'label':'第一章场景','targets':[target]}],step=0,summaries=[],attempts=[{'stage':0,'usage':{'cost':.1}}],budget=1,auto_apply=False,model_routes={})
        p['working_state']['world_map']={'summary':'','locations':[],'routes':[]}
        p['last_output']={'summary':'承接正式正文','fills':[{'key':target['key'],'value':'交药 | 交接药篓 | 渡口 | 阿宁，宋婆婆','reason':'沿用正文'}]}
        return p,target

    def test_empty_profiles_resolve_saved_prose_names_with_stable_source_ids(self):
        p,_=self.checkpoint();before=copy.deepcopy(p)
        self.assertTrue(reuse_stage_output(p));self.assertEqual(p['step'],1)
        people=p['working_state']['characters'];self.assertEqual([c['name'] for c in people],['阿宁','宋婆婆'])
        for person in people:
            self.assertEqual(person['id'],'entity_'+digest(['character',person['name']])[:20])
            self.assertEqual(person['introduction_status'],'referenced')
            self.assertIn(person['name'],person['reference_source']['quote'])
            self.assertEqual(person['reference_source']['revision_id'],before['working_state']['chapters'][0]['revision_id'])
        self.assertEqual(p['attempts'],before['attempts']);self.assertEqual(p['working_state']['chapters'],before['working_state']['chapters'])
        self.assertEqual(p['working_state']['facts'],before['working_state']['facts'])

    def test_new_future_characters_still_require_plot_reason(self):
        p,target=self.checkpoint();p['last_output']['fills'][0]['value']='问路 | 问清路线 | 渡口 | 阿宁,陈船工'
        before=copy.deepcopy(p['working_state'])
        self.assertFalse(reuse_stage_output(p));self.assertEqual(p['working_state'],before);self.assertEqual(p['step'],0)
        self.assertEqual(p['last_output_error']['details']['unmatched_participants'],['陈船工'])
        p['last_output']['new_characters']=[{'name':'陈船工','role':'当地船工','entrance_reason':'需要熟悉渡河路线的人','goal':'送来客过河'}]
        self.assertTrue(reuse_stage_output(p))
        newcomer=next(c for c in p['working_state']['characters'] if c['name']=='陈船工')
        self.assertEqual(newcomer['introduction_status'],'planned');self.assertNotIn('reference_source',newcomer)

    def test_known_name_id_and_new_temporary_id_share_exact_identity_resolution(self):
        p,target=self.checkpoint();state=p['working_state']
        state['characters']=[{'id':'author_a','name':'阿宁'}]
        output={'summary':'按人物标识安排','fills':[{'key':target['key'],'value':'相遇 | 问路 | 渡口 | author_a,阿宁,new_boat'}],
                'new_characters':[{'id':'new_boat','name':'陈船工','role':'当地船工','entrance_reason':'带路渡河'}]}
        apply_fills(state,[target],output,p['context'])
        ids=state['plans'][0]['scenes'][0]['participants']
        self.assertEqual(ids[0],'author_a');self.assertEqual(len(ids),2)
        self.assertEqual(sum(c['name']=='阿宁' for c in state['characters']),1)

    def test_text_mentions_do_not_invent_appearance_location_or_knowledge(self):
        p,_=self.checkpoint();state=p['working_state']
        link_text_characters(state,p['context'],['韩医师'])
        person=self.store.project_characters(state)[0]
        self.assertEqual(person['introduction_status'],'referenced');self.assertEqual(person['location'],'');self.assertEqual(person['goal'],'')
        self.assertNotIn('appearance_source',person)

    def test_other_revision_text_cannot_supply_characters(self):
        p,_=self.checkpoint();p['context']['all_saved_chapters'][0]['revision_id']='another-branch-revision'
        self.assertFalse(reuse_stage_output(p));self.assertEqual(p['working_state']['characters'],[])

    def test_cached_response_is_replayed_once_and_never_for_another_stage(self):
        p,_=self.checkpoint();p['last_output_stage']=9
        self.assertFalse(reuse_stage_output(p));self.assertEqual(p['step'],0)
        p['last_output_stage']=0;self.assertTrue(reuse_stage_output(p))
        before=copy.deepcopy(p);self.assertFalse(reuse_stage_output(p));self.assertEqual(p,before)

    def test_ambiguous_existing_names_are_reported_instead_of_merged(self):
        p,target=self.checkpoint();p['working_state']['characters']=[{'id':'one','name':'阿宁'},{'id':'two','name':'阿宁'}]
        self.assertFalse(reuse_stage_output(p));self.assertIn('阿宁',p['last_output_error']['details']['unmatched_participants'])

    def insert(self,p,status):
        task_id=uid('story')
        with self.store.transaction() as db:
            db.execute('INSERT INTO story_jobs VALUES(?,?,?,?,?,?,?,?,?)',(task_id,self.pid,self.bid,uid('key'),'hash',status,dump(p),'2026-11-16','2026-11-16'))
        return task_id

    def test_paused_checkpoint_repair_advances_without_calls_commits_or_lost_cost(self):
        p,_=self.checkpoint();p['error']={'code':'INVALID_PLANNING_OUTPUT','message':'旧人物匹配错误'}
        head=self.h.snap()['branch']['head'];task_id=self.insert(p,'paused')
        self.h.provider.complete_planning=Mock(side_effect=AssertionError('No paid call'))
        result=self.service.repair_saved_stage(self.pid,self.bid,task_id)
        self.assertTrue(result['repaired']);saved=self.service.get(self.pid,self.bid,task_id)
        self.assertEqual(saved['status'],'paused');self.assertEqual(saved['step'],1);self.assertNotIn('error',saved)
        self.assertEqual(saved['attempts'],p['attempts']);self.assertEqual(self.h.snap()['branch']['head'],head)
        self.assertFalse(self.service.repair_saved_stage(self.pid,self.bid,task_id)['repaired'])
        self.h.provider.complete_planning.assert_not_called()

    def test_running_worker_reuses_valid_saved_output_before_requesting_model(self):
        p,_=self.checkpoint();task_id=self.insert(p,'running')
        self.h.provider.complete_planning=Mock(side_effect=AssertionError('No paid call'))
        self.service.run(self.pid,self.bid,task_id)
        saved=self.service.get(self.pid,self.bid,task_id)
        self.assertEqual(saved['status'],'completed',saved.get('error'));self.assertEqual(saved['step'],1)
        self.assertEqual(saved['attempts'],p['attempts']);self.h.provider.complete_planning.assert_not_called()

    def test_paused_repair_rejects_changed_formal_head(self):
        p,_=self.checkpoint();task_id=self.insert(p,'paused')
        self.h.mutate('contract',{'theme':'作者更新了主题'})
        with self.assertRaises(AppError) as caught:self.service.repair_saved_stage(self.pid,self.bid,task_id)
        self.assertEqual(caught.exception.code,'STALE_PLANNING_CONTEXT')
        self.assertEqual(self.service.get(self.pid,self.bid,task_id)['step'],0)
