"""Automatic memory follows formal versions and planning reaches the actual request."""
import copy
import json
import unittest
from pathlib import Path
from unittest.mock import Mock

import test_prose_policy as fixture
from novel_app.logic import AppError, dump, uid
from novel_app.planning import ordered_plans


class AutomaticMemoryTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.ProsePolicyTests(methodName='runTest');self.h.setUp()
        self.store=self.h.store;self.pid=self.h.pid;self.bid=self.h.bid
        self.mutate('character',{'id':'lin','name':'林舟','role':'主角','state_at_day':0})
        self.mutate('character',{'id':'shen','name':'沈棠','role':'同行者','state_at_day':0})
        self.mutate('contract',{'protagonist_id':'lin'})
        self.vol=self.h.snap()['state']['volumes'][0]['id']
    def tearDown(self):self.h.tearDown()
    def mutate(self,op,data):return self.store.mutate(self.pid,self.bid,self.h.snap()['branch']['head'],op,data)
    def save(self,text='林舟将玉佩藏进木盒。',changes=None,day=1):
        d=self.store.create_draft(self.pid,self.bid,{'title':'正文'+uid('n')[-5:],'text':text,'world_start':day,'world_end':day,'volume_id':self.vol,'pov':'lin'})
        if changes is not None:
            with self.store.transaction() as db:
                payload=json.loads(db.execute('SELECT payload FROM drafts WHERE id=?',(d['id'],)).fetchone()['payload']);payload['changes']=changes
                db.execute('UPDATE drafts SET payload=? WHERE id=?',(dump(payload),d['id']))
        r=self.store.save_manuscript(self.pid,self.bid,d['id'],{'version':d['version'],'expected_head':d['base_commit']})
        return self.store.revision(self.pid,self.bid,r['revision_id'])
    def context(self,**kw):return self.store.context(self.pid,self.bid,None,{'volume_id':self.vol,'pov':'lin','world_start':100,**kw})

    def test_manual_save_builds_memory_without_model_and_reads_old_chapter(self):
        first=self.save('林舟将裂纹玉佩藏进槐木匣。\n\n他没有把藏处告诉沈棠。')
        for i in range(5):self.save('商队沿河前行，夜里在客栈落脚。',day=i+2)
        ctx=self.context(goal='林舟寻找槐木匣里的裂纹玉佩')
        self.assertIn(first['revision_id'],[r['source']['revision_id'] for r in ctx['retrieved_history_not_character_knowledge']])
        self.assertEqual(len(ctx['reader_history_not_character_knowledge']),3)
        self.assertEqual(self.h.snap()['memory_status']['chapters'],6)
        self.assertTrue(any(x['type']=='retrieved_passage' for x in ctx['manifest']))
        self.assertEqual(self.h.requests,[])

    def test_extracted_facts_are_automatic_but_pov_and_evidence_are_checked(self):
        changes=[{'text':'林舟持有裂纹玉佩','kind':'world','entity_id':'lin','property':'持有物','value':'裂纹玉佩','known_by':['lin'],'quote':'林舟将玉佩藏进木盒。'},
                 {'text':'伪造的事实','kind':'world','known_by':['lin'],'quote':'正文里没有这句'}]
        self.save(changes=changes)
        mine=self.context();other=self.context(pov='shen')
        self.assertEqual(len(mine['automatic_character_memory']),1);self.assertEqual(other['automatic_character_memory'],[])
        self.assertEqual(self.h.snap()['memory_status']['facts'],1)
        self.assertFalse(any(r['kind']=='passage' for r in self.store.search(self.pid,self.bid,'玉佩',pov='shen')['results']))
        self.assertEqual(self.h.snap()['state']['facts'],[])

    def test_current_state_uses_latest_fact_and_keeps_older_prose(self):
        for day,value in [(1,'旧宅'),(2,'渡口')]:
            text='林舟到了'+value+'。'
            self.save(text,[{'text':text,'kind':'world','quote':text,'entity_id':'lin','property':'location','value':value,'known_by':['lin']}],day)
        ctx=self.context();self.assertEqual(len(ctx['automatic_character_memory']),2);self.assertEqual(ctx['pov_character']['location'],'渡口')
        self.assertTrue(self.store.search(self.pid,self.bid,'旧宅')['results'])

    def test_revision_deletion_restore_and_fork_do_not_leak_old_memory(self):
        original=self.save('铜钥匙藏在枯井下。');head=self.h.snap()['branch']['head']
        fork=self.store.fork(self.pid,self.bid,head,'旧路')['branch_id']
        d=self.store.create_draft(self.pid,self.bid,{'chapter_id':original['chapter_id']})
        d=self.store.update_draft(self.pid,self.bid,d['id'],{'version':d['version'],'text':'银钗埋在南墙边。'})
        self.store.save_manuscript(self.pid,self.bid,d['id'],{'version':d['version'],'expected_head':d['base_commit']})
        self.assertFalse(self.store.search(self.pid,self.bid,'铜钥匙')['results'])
        self.assertTrue(self.store.search(self.pid,fork,'铜钥匙')['results'])
        current=self.h.snap();self.store.restore(self.pid,self.bid,current['branch']['head'],head)
        self.assertTrue(self.store.search(self.pid,self.bid,'铜钥匙')['results'])
        self.assertFalse(self.store.search(self.pid,self.bid,'银钗')['results'])

    def test_legacy_cache_rebuild_and_package_import_are_automatic(self):
        self.save('白塔地窖内留着盟书。')
        with self.store.transaction() as db:db.execute('DELETE FROM memory_documents')
        self.assertEqual(self.h.snap()['memory_status']['chapters'],1)
        package=json.loads(Path(self.store.export(self.pid,self.bid)['path']).read_text())
        restored=self.store.import_package(package)
        result=self.store.search(restored['project_id'],restored['branch_id'],'白塔地窖')
        self.assertTrue(result['results']);self.assertNotIn('memory_documents',package)

    def test_saved_history_and_future_chapters_are_excluded_from_old_chapter_context(self):
        self.save('一号线索藏在北门。',day=1);self.save('未来秘密在塔顶揭晓。',day=2)
        ctx=self.context(seq=2,world_start=1,goal='未来秘密塔顶')
        self.assertNotIn('未来秘密',dump(ctx['reader_history_not_character_knowledge']))
        self.assertEqual(ctx['retrieved_history_not_character_knowledge'],[])

    def test_memory_settings_are_editable_uncapped_and_retrieval_obeys_budget(self):
        self.save('玉佩照出旧宅的地图。'*100)
        self.mutate('memory_settings',{'recent_chapters':0,'passage_limit':100000,'fact_limit':100000,'context_chars':1200})
        ctx=self.context(goal='玉佩地图');self.assertLessEqual(ctx['memory_retrieval']['selected_chars'],1200)
        self.assertEqual(ctx['reader_history_not_character_knowledge'],[])
        self.assertTrue(ctx['retrieved_history_not_character_knowledge'])
        self.assertEqual(ctx['retrieved_history_not_character_knowledge'][0]['source']['quote'],ctx['retrieved_history_not_character_knowledge'][0]['text'])

    def test_drafts_and_unadopted_proposals_never_enter_memory(self):
        self.store.create_draft(self.pid,self.bid,{'title':'草稿','text':'未发生的暗号紫云山。'})
        self.assertEqual(self.store.search(self.pid,self.bid,'紫云山')['results'],[])

    def test_repeat_save_and_repeat_read_are_idempotent(self):
        r=self.save();before=self.h.snap()['memory_status'];self.h.snap();self.context();after=self.h.snap()['memory_status']
        self.assertEqual(before,after)
        with self.store.connect() as db:self.assertEqual(db.execute('SELECT count(*) FROM memory_documents').fetchone()[0],1)


class PlanningDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.ProsePolicyTests(methodName='runTest');self.h.setUp();self.store=self.h.store;self.pid=self.h.pid;self.bid=self.h.bid
        self.vol=self.h.snap()['state']['volumes'][0]
    def tearDown(self):self.h.tearDown()
    def mutate(self,op,data):return self.store.mutate(self.pid,self.bid,self.h.snap()['branch']['head'],op,data)
    def plan(self,id,**data):
        p={'id':id,'title':id,'volume_id':self.vol['id'],'unit_id':'','goal':'找回旧账','pov':'','world_start':0,'world_end':0,'scenes':[],**data};self.mutate('plan',p);return p

    def test_all_levels_and_transitions_are_in_real_provider_payload(self):
        self.mutate('book_plan',{'story_outline':'从井底旧案追到山门','ending':'解开盟约'})
        self.mutate('volume',{**self.vol,'summary':'调查灵脉','opening':'接到密信','turning_point':'发现内鬼','ending':'渡口对质','handoff':'携盟书入北境'})
        self.mutate('unit',{'id':'u','volume_id':self.vol['id'],'title':'追查密信','goal':'找到送信人','end_state':'找到旧账','handoff':'赴渡口','seq':1})
        self.plan('a',unit_id='u',order=1,next_hook='去渡口')
        self.plan('b',unit_id='u',order=2,bridge_from='沿密信查到渡口',result='找到证人',next_hook='夜探白塔')
        ctx=self.store.context(self.pid,self.bid,'b');planning=ctx['story_planning']
        self.assertEqual(planning['book']['ending'],'解开盟约');self.assertEqual(planning['current_unit']['handoff'],'赴渡口')
        self.assertEqual(planning['previous_chapter_plan']['id'],'a');self.assertEqual(planning['current_chapter_plan']['result'],'找到证人')
        self.h.invoke(lambda:self.h.provider.generate(ctx,None),[fixture.CHAPTER])
        wire=json.loads(self.h.requests[0]['messages'][1]['content'])['context']['story_planning']
        for key in ('book','current_unit','current_volume','previous_chapter_plan','current_chapter_plan'):
            self.assertEqual(wire[key],planning[key])
        self.assertNotIn('all_chapter_plans',wire)

    def test_plan_order_is_editable_and_auto_continuation_uses_it(self):
        self.plan('a',order=1);self.plan('b',order=2)
        self.mutate('reorder_plan',{'id':'b','direction':'up'})
        self.assertEqual([p['id'] for p in ordered_plans(self.h.snap()['state'],self.vol['id'])],['b','a'])
        self.h.provider.generate=Mock(return_value=(fixture.CHAPTER,{'cost':0,'input_tokens':0,'output_tokens':0}))
        self.h.provider.review=Mock(return_value=(fixture.GOOD,{'cost':0,'input_tokens':0,'output_tokens':0}))
        self.h.worker.create_run(self.pid,self.bid,{'idempotency_key':'order','expected_head':self.h.snap()['branch']['head'],'engine':'api','budget':10,'volume_id':self.vol['id'],'use_dice':False})
        self.h.worker.tick();call=self.h.provider.generate.call_args[0][0]
        self.assertEqual(call['plan']['id'],'b')
        d=self.store.draft(self.pid,self.bid,self.h.worker.list_runs(self.pid,self.bid)[0]['jobs'][0]['payload']['draft_id'])
        self.assertEqual(d['planning_context'],call['story_planning'])

    def test_planning_receipt_survives_later_planning_edits(self):
        self.plan('a',goal='旧目标')
        ctx=self.store.context(self.pid,self.bid,'a');self.mutate('plan',{**self.h.snap()['state']['plans'][0],'goal':'新目标'})
        self.assertEqual(ctx['story_planning']['current_chapter_plan']['goal'],'旧目标')
        self.assertEqual(self.store.context(self.pid,self.bid,'a')['story_planning']['current_chapter_plan']['goal'],'新目标')
