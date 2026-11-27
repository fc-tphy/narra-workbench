import copy
import json
import unittest
from novel_app.prose import model_context
from novel_app.story_memory import chapter_memory
from novel_app.story_time import normalize_plan_time
from novel_app.logic import AppError
from novel_app.provider import Provider
from novel_app.planning import planning_context
from novel_app.seed import blank_state


class StoryMemoryTests(unittest.TestCase):
    def context(self, n):
        return {'contract': {'genre':'历史','memory_settings':{'context_chars':5000}},
            'plan':{'seq':n+1,'pov':'lead','goal':'旧信与渡口'},
            'all_saved_chapters':[{'chapter_id':str(i),'text':'不得发送的正文'+str(i)*5000} for i in range(n)],
            'reader_history_not_character_knowledge':[{'title':'旧章','text':'另一份正文'}],
            'workspace':{'chapters':[{'text':'嵌套原文'}]},
            'chapter_memories':[{'chapter_id':str(i),'revision_id':'r'+str(i),'seq':i+1,'title':'旧信','summary':'渡口的一封信改变了人物的选择。'*12} for i in range(n)],
            'all_automatic_facts':[{'id':'f'+str(i),'entity_id':'lead','property':'location','value':'渡口'+str(i),'text':'人物到达渡口'+str(i),'kind':'world','known_by':['lead'],'chapter_seq':i+1,'chapter_id':str(i),'world_day':i,'source':{'quote':'不得发送的原句'}} for i in range(n)],
            'author_characters':[{'id':'lead','name':'主角'}]}

    def test_ten_and_thousand_chapters_have_bounded_input_without_prose(self):
        a,b=[model_context(self.context(n)) for n in (10,1000)]
        for data in (a,b):
            sent=json.dumps(data,ensure_ascii=False)
            self.assertNotIn('不得发送',sent);self.assertNotIn('嵌套原文',sent)
            self.assertNotIn('all_saved_chapters',data)
            self.assertLessEqual(data['memory_selection']['selected_chars'],5000)
        self.assertLess(abs(len(json.dumps(a))-len(json.dumps(b))),2000)

    def test_latest_state_wins_and_current_or_future_is_not_past(self):
        c=self.context(12);c['plan']['seq']=10;c['revision_task']={'chapter_id':'9','chapter_seq':10}
        d=model_context(c,'model_review')
        self.assertTrue(all(m['seq']<10 for m in d['story_memory']['recent_chapters']))
        locations=[f for f in d['story_memory']['facts'] if f.get('property')=='location']
        self.assertEqual([f['value'] for f in locations],['渡口8'])
        self.assertEqual(d['current_chapter_reference']['text_source'],'chapter.text')

    def test_projection_is_idempotent_and_input_immutable(self):
        c=self.context(15);old=copy.deepcopy(c);a=model_context(c)
        self.assertEqual(a,model_context(a));self.assertEqual(c,old)

    def test_latest_location_supersedes_old_value_with_different_witnesses(self):
        c=self.context(12)
        c['all_automatic_facts'][-1]['known_by']=['lead','landlord']
        result=model_context(c)
        locations=[f for f in result['story_memory']['facts'] if f.get('property')=='location']
        self.assertEqual([f['value'] for f in locations],['渡口11'])

    def test_planning_remembers_old_disclosures_and_landlord_within_same_budget(self):
        c=self.context(15);c['contract']['memory_settings']['context_chars']=18000
        c['plan'].update(scenes=[],goal='为下一章规划新的生活')
        c['author_characters']=[{'id':'lead','name':'主角','location':'月租屋'}]+[
            {'id':'distant'+str(i),'name':'远方旧友'+str(i),'background':'旧友经历'*180} for i in range(10)]+[
            {'id':'partner','name':'药师','appearance_source':{'quote':'历史正文'*100,'manifest':'旧来源'*200}},
            {'id':'landlord','name':'房东','appearance_source':{'quote':'不得发送的原句'*100}}]
        for memory in c['chapter_memories'][-3:]:memory['summary']='主角与药师一起完成了新的工作，学习制药。'
        def fact(id,seq,entity,prop,text,known):
            return {'id':id,'chapter_seq':seq,'world_day':seq,'entity_id':entity,'property':prop,
                    'text':text,'value':text,'known_by':known,'kind':'world',
                    'source':{'type':'text','revision_id':'r'+str(seq-1),'quote':'不得发送的原句',
                              'paragraph_id':'unused'*100,'source_hash':'hash'*100,'span':{'start':0,'end':999}}}
        c['all_automatic_facts']=[fact('old-room',4,'lead','location','主角住在客舍。',['lead']),
            fact('rental',8,'lead','location','主角搬进房东的月租屋。',['lead','landlord']),
            fact('confession',4,'lead','risk_disclosure','药师已经知道主角夺根的旧事。',['lead','partner']),
            fact('knows-one',8,'landlord','knowledge','房东已知道主角的罪行。',['lead','landlord']),
            fact('knows-two',9,'landlord','knowledge','房东又得知主角的亲属下落。',['lead','landlord']),
            fact('conditions',8,'landlord','relationship','房东同意月租，租屋不是药师的。',['lead','landlord'])]+[
            fact('work'+str(i),i,'lead','work','主角完成旧货交接。',['lead']) for i in range(10,16)]
        original=copy.deepcopy(c)
        for task in ('planning','writing','model_review','rewriting'):
            result=model_context(c,task);memory=result['story_memory']
            self.assertLessEqual(result['memory_selection']['selected_chars'],18000)
            names={p['name'] for p in memory['characters']}
            self.assertTrue({'药师','房东'}<=names)
            ids={f['id'] for f in memory['facts']}
            self.assertTrue({'confession','knows-one','knows-two','conditions','rental'}<=ids)
            self.assertNotIn('old-room',ids)
            sent=json.dumps(result,ensure_ascii=False)
            self.assertNotIn('不得发送',sent);self.assertNotIn('appearance_source',sent)
            self.assertNotIn('unused',sent);self.assertNotIn('hashhash',sent)
        self.assertEqual(c,original)

    def test_growing_catalogs_share_budget_and_future_character_state_is_excluded(self):
        c=self.context(1000);c['plan'].update(seq=3,world_start=10)
        c['author_character_profiles']=[{'id':'lead','name':'主角','location':'故乡','state_at_day':0}]
        c['story_planning']={'volume_sequence':[{'id':str(i),'title':'卷'+str(i),'summary':'新生活'*300} for i in range(1000)],
                            'volume_units':[{'id':str(i),'goal':'单元故事'*100} for i in range(1000)]}
        c['world_map']={'locations':[{'id':str(i),'name':'故乡','description':'路途'*300} for i in range(1000)],'routes':[]}
        c['author_confirmed_facts']=[{'id':'future','entity_id':'lead','kind':'world','property':'location','value':'未来仙界','world_day':0,'text':'到达仙界','source':{'revision_id':'r999'}}]
        d=model_context(c,'rewriting')
        self.assertLessEqual(d['memory_selection']['selected_chars'],5000)
        self.assertNotIn('未来仙界',json.dumps(d,ensure_ascii=False))
        self.assertEqual(d['pov_character']['location'],'渡口1')
        self.assertLess(len(d['story_planning']['volume_sequence']),1000)

    def test_current_segment_cast_survives_large_profiles_before_scenes_exist(self):
        c=self.context(0)
        c['contract']['memory_settings']['context_chars']=18000
        c['plan'].update(goal='',scenes=[])
        lead={'id':'lead','name':'主角','role':'谨慎自利的主角',
              'belief':'秘密只在确有收益时透露。'*30,'planned_arc':'未来的发展尚未发生。'*120}
        def person(id,name):
            return {'id':id,'name':name,'role':'有独立利益的交易者','goal':'出售消息换取药钱',
                    'belief':'保护自己的消息来源','boundary':'不知道主角的禁术',
                    'voice':'熟悉的客人之间自然说话','location':'边城',
                    'planned_arc':'未来将与主角发生新的利益往来。'*120}
        c['author_characters']=[lead]+[person('remote'+str(i),'远方角色'+str(i)) for i in range(15)]+[
            person('broker','牙人'),person('wounded','伤者')]
        c['story_planning']={'current_unit':{'title':'山路上的消息',
            'goal':'主角向牙人购买消息，再与伤者交涉。'},'volume_units':[]}
        original=copy.deepcopy(c)
        for task in ('planning','writing','model_review','rewriting'):
            with self.subTest(task=task):
                result=model_context(c,task)
                cast={p['id']:p for p in result['story_memory']['characters']}
                self.assertTrue({'lead','broker','wounded'}<=set(cast))
                self.assertEqual(cast['broker']['boundary'],'不知道主角的禁术')
                self.assertEqual(cast['broker']['goal'],'出售消息换取药钱')
                self.assertEqual(result['pov_character']['belief'],lead['belief'])
                self.assertLessEqual(result['memory_selection']['selected_chars'],18000)
                self.assertEqual(result,model_context(result,task))
        self.assertEqual(c,original)

    def test_zero_budget_sends_no_retrieved_records(self):
        c=self.context(100);c['contract']['memory_settings']['context_chars']=0
        d=model_context(c)
        self.assertEqual(d['memory_selection']['selected_chars'],0)
        self.assertFalse(any(d['story_memory'].values()))

    def test_single_field_planning_keeps_unsaved_author_form_without_history(self):
        c=self.context(10);c['planning_mode']='single_field';c['planning_edit']={'form':{'title':'新卷','goal':'跨海远行'},'field':'ending'}
        d=model_context(c,'planning')
        self.assertEqual(d['planning_edit'],c['planning_edit'])
        self.assertNotIn('all_saved_chapters',d)

    def test_replanning_authorization_survives_bounded_context(self):
        from novel_app.prose import model_context
        result=model_context({'contract':{},'replace_planning':True,'planning_mode':'story_workspace'},'planning')
        self.assertTrue(result['replace_planning'])

    def test_old_chapter_memory_uses_supported_changes_not_plan_result(self):
        r={'chapter_id':'c','revision_id':'r','seq':1,'title':'开篇','text':'原稿','goal':'计划飞升'}
        m=chapter_memory(r,[]);self.assertFalse(m['summary_available']);self.assertNotIn('飞升',json.dumps(m))
        m=chapter_memory(r,[{'chapter_id':'c','text':'人物告别故乡'}]);self.assertEqual(m['summary'],'人物告别故乡')

    def test_year_month_and_era_round_trip(self):
        for unit,value,expected in [('year',2,730),('month',12,365),('era',1,3650000)]:
            p={'time_start':0,'time_end':value};normalize_plan_time(p,{'timeline_unit':unit})
            self.assertEqual(p['world_end'],expected)
        with self.assertRaises(AppError):normalize_plan_time({'time_start':0,'time_end':float('inf')},{})

    def test_current_unit_follows_last_written_unit(self):
        s=blank_state({});v=s['volumes'][0]['id']
        s['units']=[{'id':'u1','volume_id':v,'seq':1,'status':'候选'},{'id':'u2','volume_id':v,'seq':2,'status':'候选'}]
        s['chapters']=[{'id':'c','volume_id':v,'unit_id':'u2','seq':3,'chars':100}]
        result=planning_context(s,{'volume_id':v,'seq':4})
        self.assertEqual(result['current_unit']['id'],'u2')


class MemoryFileTests(unittest.TestCase):
    def test_file_updates_after_save_edit_restore_and_does_not_include_unadopted_draft(self):
        import test_auto_memory_planning as fixture
        h=fixture.AutomaticMemoryTests(methodName='runTest');h.setUp()
        try:
            change={'text':'林舟抵达渡口','kind':'world','entity_id':'lin','property':'location','value':'渡口','known_by':['lin'],'quote':'林舟抵达渡口。'}
            revision=h.save('林舟抵达渡口。',[change]);old=h.h.snap()['branch']['head']
            h.store.process_outbox()
            path=h.store.root/'.data'/'story-memory'/(h.bid+'.json')
            memory=json.loads(path.read_text(encoding='utf-8'))
            self.assertEqual(memory['chapters'][0]['summary'],'林舟抵达渡口')
            draft=h.store.create_draft(h.pid,h.bid,{'chapter_id':revision['chapter_id']})
            draft=h.store.update_draft(h.pid,h.bid,draft['id'],{'version':draft['version'],'text':'作者改写了这一章。'})
            h.store.process_outbox()
            self.assertEqual(json.loads(path.read_text(encoding='utf-8'))['chapter_versions'],[revision['revision_id']])
            saved=h.store.save_manuscript(h.pid,h.bid,draft['id'],{'version':draft['version'],'expected_head':h.h.snap()['branch']['head']})
            h.store.process_outbox();memory=json.loads(path.read_text(encoding='utf-8'))
            self.assertEqual(memory['chapter_versions'],[saved['revision_id']]);self.assertEqual(memory['facts'],[])
            h.store.restore(h.pid,h.bid,h.h.snap()['branch']['head'],old)
            h.store.process_outbox();self.assertEqual(json.loads(path.read_text(encoding='utf-8'))['chapter_versions'],[revision['revision_id']])
            self.assertEqual(h.h.requests,[])
        finally:h.tearDown()
