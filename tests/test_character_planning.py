"""Cast grows with concrete story needs, without quotas or premature current facts."""
import copy
import unittest
from novel_app.character_planning import prepare_characters, add_characters
from novel_app.logic import AppError
from novel_app.provider import Provider
import test_story_workspace as story_fixture
import test_chapter_preparation as chapter_fixture
import test_continuation as batch_fixture


NEW = {'id':'new_doctor','name':'韩医师','role':'诊治伤势','entrance_reason':'渡口伤者需要当地医师救治，已有角色不会医术',
       'first_appearance':'抵达渡口后','location':'渡口','goal':'救治伤者','voice':'问得短，听得仔细'}


class CharacterPlanningTests(unittest.TestCase):
    def setUp(self):
        self.h=story_fixture.StoryWorkspaceTests(methodName='runTest');self.h.setUp()
        self.store,self.pid,self.bid=self.h.store,self.h.pid,self.h.bid
    def tearDown(self):self.h.tearDown()

    def test_prepare_has_no_character_quota_even_from_old_clients(self):
        ready=self.h.service.prepare(self.pid,self.bid,{'expected_head':self.h.snap()['branch']['head'],'character_count':999})
        self.assertEqual(ready['working_state']['characters'],[])
        self.assertNotIn('character_count',ready['config'])

    def test_addition_needs_a_reason_and_reuses_existing_named_person(self):
        with self.assertRaises(AppError):prepare_characters([], [{'name':'甲','role':'配角'}],'本章')
        added,mapping=prepare_characters([{'name':NEW['name'],'id':'old_person'}],[NEW],'本章')
        self.assertEqual(added,[]);self.assertEqual(mapping['new_doctor'],'old_person')
        changed={**NEW,'name':'另一个人','id':'old_person'}
        with self.assertRaises(AppError):prepare_characters([{'name':NEW['name'],'id':'old_person'}],[changed],'本章')

    def test_same_name_cannot_silently_merge_conflicting_biographies(self):
        person = {**NEW, 'id': 'existing_doctor', 'role': '成年筑基修士，经营器坊', 'location': '山中坊市'}
        original = copy.deepcopy(person)
        with self.assertRaises(AppError) as error:
            prepare_characters([person], [copy.deepcopy(NEW)], '本章')
        self.assertEqual(error.exception.code, 'INVALID_MODEL_OUTPUT')
        self.assertIn('existing_doctor', error.exception.message)
        self.assertEqual(person, original)
        added, mapping = prepare_characters([person], [{**person, 'id': 'same_person'}], '本章')
        self.assertEqual(added, [])
        self.assertEqual(mapping['same_person'], person['id'])

    def test_future_profile_does_not_become_current_state_until_sourced_prose(self):
        with self.store.transaction() as db:
            branch,state=self.store.read_state(db,self.pid,self.bid)
            identity=add_characters(state,[NEW],'第二卷')['new_doctor']
            self.store._commit(db,self.pid,self.bid,state,'计划新人物',branch['head'])
        current=self.h.snap()['current_characters'][0]
        self.assertEqual(current['introduction_status'],'planned');self.assertEqual(current['location'],'')
        self.assertEqual(current['planned_profile']['location'],'渡口')
        quote='韩医师提着药箱走到渡口。'
        self.h.publish(quote,[{'kind':'world','entity_type':'character','entity_name':'韩医师','entity_id':'','property':'location','value':'渡口','text':'韩医师抵达渡口','quote':quote,'known_by':[]}])
        current=self.h.snap()['current_characters']
        self.assertEqual(len(current),1);self.assertEqual(current[0]['id'],identity)
        self.assertEqual(current[0]['introduction_status'],'appeared');self.assertEqual(current[0]['location'],'渡口')
        self.assertTrue(current[0]['appearance_source'])

    def test_belief_about_future_character_does_not_mark_appearance(self):
        with self.store.transaction() as db:
            branch,state=self.store.read_state(db,self.pid,self.bid)
            identity=add_characters(state,[NEW],'第二卷')['new_doctor'];self.store._commit(db,self.pid,self.bid,state,'计划新人物',branch['head'])
        quote='她猜韩医师也许还在渡口。'
        self.h.publish(quote,[{'kind':'belief','entity_id':identity,'property':'location','value':'渡口','text':'猜测韩医师位置','quote':quote,'known_by':[]}])
        self.assertEqual(self.h.snap()['current_characters'][0]['introduction_status'],'planned')


class GradualBatchCastTests(unittest.TestCase):
    def setUp(self):
        self.h=chapter_fixture.ChapterPreparationTests(methodName='runTest');self.h.setUp()
    def tearDown(self):self.h.tearDown()

    def test_second_chapter_adds_person_atomically_and_next_chapter_sees_published_state(self):
        h=self.h;h.mutate('character',{'id':'hero','name':'阿青','goal':'寻药','location':'山门','state_at_day':0})
        plan=h.provider.plan_next.side_effect;write=h.provider.generate.side_effect
        def planning(context,instruction):
            output,usage=plan(context,instruction)
            if instruction['chapter_seq']==2:
                output['new_characters']=[copy.deepcopy(NEW)]
                output['scenes'][0]['participants']=['hero','new_doctor']
                Provider.plan_validator(h.provider,context,instruction)(output)
            return output,usage
        def writing(context,draw):
            output,usage=write(context,draw)
            people=context['author_characters'];doctor=next((c for c in people if c['name']=='韩医师'),None)
            if context['next_chapter_seq']==1:self.assertIsNone(doctor)
            if context['next_chapter_seq']==2:
                self.assertEqual(doctor['introduction_status'],'planned');self.assertIn(doctor['id'],context['plan']['scenes'][0]['participants'])
                quote='韩医师提着药箱走到渡口。';output['text']+=quote
                change={'kind':'world','entity_id':doctor['id'],'entity_type':'character','entity_name':'韩医师','property':'location','value':'渡口','text':'韩医师抵达渡口','quote':quote,'known_by':['hero']}
                output['changes']=[change]
                h.provider.review.return_value=({**copy.deepcopy(batch_fixture.REVIEW),'changes':[change]},copy.deepcopy(batch_fixture.USAGE))
            else:h.provider.review.return_value=(copy.deepcopy(batch_fixture.REVIEW),copy.deepcopy(batch_fixture.USAGE))
            if context['next_chapter_seq']==3:
                self.assertEqual(doctor['introduction_status'],'appeared');self.assertEqual(doctor['location'],'渡口')
            return output,usage
        h.provider.plan_next.side_effect=planning;h.provider.generate.side_effect=writing
        run=h.h.create(max_chapters=3)['run_id'];h.h.drain()
        self.assertEqual(h.h.getrun(run)['status'],'completed',h.h.getrun(run)['jobs'])
        self.assertEqual(len(h.h.snap()['state']['characters']),2);self.assertEqual(len(h.h.snap()['state']['chapters']),3)


if __name__=='__main__':unittest.main()
