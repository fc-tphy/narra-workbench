from planning_fixtures import complete_plan
"""Chapter candidates, publication status and duplicate generation safeguards."""
import copy,json,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock
from novel_app.logic import AppError,dump,uid,count_chars
from novel_app.provider import Provider,REVIEW_VERSION
from novel_app.store import Store
from novel_app.jobs import Worker

ROOT=Path(__file__).resolve().parents[1]
TEXT='她翻开账簿，指尖停在最后一行。山门外响起脚步声，她合上册子，把灯移到门边。'*4
REVIEW={'passed':True,'summary':'行动和场景衔接清楚。','issues':[],'changes':[]}
USAGE={'engine':'api','model':'test-model','input_tokens':100,'output_tokens':100,'cost':.001}

class DraftIdentityTests(unittest.TestCase):
    def setUp(self):
        cache=ROOT/'.cache/tests';cache.mkdir(parents=True,exist_ok=True);self.tmp=tempfile.TemporaryDirectory(dir=cache)
        self.store=Store(Path(self.tmp.name));self.provider=Provider(Path(self.tmp.name));self.worker=Worker(self.store,self.provider)
        self.provider.save({'base_url':'https://example.invalid/v1','model':'test-model','api_key':'fake','input_price':1,'output_price':1,'max_output_tokens':1000})
        p=self.store.create_project({'title':'山门','volume_count':1,'chapter_target':100,'target_chars':1000});self.pid,self.bid=p['project_id'],p['branch_id'];self.vid=self.snap()['state']['volumes'][0]['id']
        self.store.mutate(self.pid,self.bid,self.head(),'plan',{'title':'第一章 山门','volume_id':self.vid,'goal':'接下山门的差事','pov':'','world_start':0,'world_end':1,'scenes':[]});self.plan=self.snap()['state']['plans'][0]['id']
        self.provider.generate=Mock(return_value=({'title':'第一章 山门','text':TEXT,'changes':[]},copy.deepcopy(USAGE)))
        self.provider.review=Mock(return_value=(copy.deepcopy(REVIEW),copy.deepcopy(USAGE)))
        self.provider.plan_next=Mock(return_value=(complete_plan({'title':'夜路','goal':'继续赶路','pov':'','world_start':1,'world_end':2,'scenes':[{'title':'出门','purpose':'赶路','setting':'山门','participants':[]}]}),copy.deepcopy(USAGE)))
    def tearDown(self):self.tmp.cleanup()
    def snap(self):return self.store.snapshot(self.pid,self.bid)
    def head(self):return self.snap()['branch']['head']
    def draft(self,text=TEXT,**extra):return self.store.create_draft(self.pid,self.bid,{'plan_id':self.plan,'text':text,'expected_head':self.head(),**extra})
    def approved(self,d):return self.store.save_model_review(self.pid,self.bid,d['id'],copy.deepcopy(REVIEW),d['version'],d['base_commit'],'test-model',REVIEW_VERSION)
    def accept(self,d):
        d=self.approved(d)
        return self.store.accept_draft(self.pid,self.bid,d['id'],{'expected_head':d['base_commit'],'version':d['version'],'confirm_impact':True})
    def run_task(self,**extra):
        data={'idempotency_key':uid('request'),'expected_head':self.head(),'engine':'api','mode':'automatic','max_chapters':1,'volume_id':self.vid,'plan_id':self.plan,'auto_plan':True,'budget':10,'use_dice':False};data.update(extra)
        return self.worker.create_run(self.pid,self.bid,data)['run_id']
    def legacy_copy(self,source):
        with self.store.transaction() as db:
            row=dict(self.store.one(db,'SELECT * FROM drafts WHERE id=?',(source['id'],)));payload=json.loads(row['payload']);new=uid('draft');payload.update({'id':new,'chapter_id':uid('chapter'),'text':TEXT+'另一份稿件。','seq':source['seq'],'model_review':None,'review':None});row.update(id=new,payload=dump(payload),created_at=row['created_at']+'1')
            db.execute('INSERT INTO drafts VALUES(?,?,?,?,?,?,?,?,?)',tuple(row[k] for k in ('id','project_id','branch_id','base_commit','payload','version','status','created_at','updated_at')))
        return self.store.draft(self.pid,self.bid,new)

    def test_reopening_the_same_plan_reuses_the_existing_draft(self):
        one=self.draft();two=self.draft('不应覆盖原文。')
        self.assertEqual(one['id'],two['id']);self.assertEqual(two['text'],TEXT);self.assertTrue(two['reused'])
        self.assertEqual(len(self.snap()['drafts']),1)

    def test_independent_manual_drafts_receive_unique_numbers_before_publication(self):
        one=self.draft();two=self.store.create_draft(self.pid,self.bid,{'expected_head':self.head(),'volume_id':self.vid,'text':'另一个章节。'})
        self.assertEqual([one['seq'],two['seq']],[1,2])
        updated=self.store.update_draft(self.pid,self.bid,two['id'],{'version':two['version'],'text':'第二章继续写。'})
        self.assertEqual(updated['seq'],2)
        self.assertEqual(sorted(d['seq'] for d in self.snap()['drafts']),[1,2])

    def test_legacy_candidates_share_a_read_only_group_without_changing_either_text(self):
        one=self.draft();two=self.legacy_copy(one)
        with self.store.connect() as db:before=[tuple(r) for r in db.execute('SELECT * FROM drafts ORDER BY id')]
        ds=self.snap()['drafts'];self.assertEqual(len(ds),2);self.assertEqual(len({d['chapter_group_id'] for d in ds}),1)
        self.assertEqual({d['draft_variant_index'] for d in ds},{1,2});self.assertTrue(all(d['draft_variant_count']==2 for d in ds))
        with self.store.connect() as db:after=[tuple(r) for r in db.execute('SELECT * FROM drafts ORDER BY id')]
        self.assertEqual(before,after);self.assertEqual(self.store.draft(self.pid,self.bid,one['id'])['text'],TEXT);self.assertIn('另一份',self.store.draft(self.pid,self.bid,two['id'])['text'])

    def test_new_generation_is_rejected_before_paying_when_first_draft_exists(self):
        d=self.draft()
        with self.assertRaises(AppError) as e:self.run_task()
        self.assertEqual(e.exception.code,'DRAFT_ALREADY_EXISTS');self.assertEqual(e.exception.details['draft_id'],d['id'])
        self.provider.generate.assert_not_called();self.provider.plan_next.assert_not_called()

    def test_unchecking_the_initial_draft_cannot_silently_generate_another_first_chapter(self):
        self.draft()
        with self.assertRaises(AppError) as e:self.run_task(plan_id=None)
        self.assertEqual(e.exception.code,'DRAFT_ALREADY_EXISTS')
        self.assertEqual(len(self.snap()['drafts']),1)

    def test_blank_plan_draft_is_filled_in_place(self):
        d=self.draft('');rid=self.run_task();self.worker.tick()
        run=next(r for r in self.worker.list_runs(self.pid,self.bid) if r['id']==rid)
        self.assertEqual(run['jobs'][0]['status'],'completed',run['jobs'][0]['error'])
        self.assertEqual(run['jobs'][0]['payload']['draft_id'],d['id'])
        self.assertEqual(self.snap()['state']['chapters'][0]['id'],d['chapter_id'])
        self.assertEqual(self.store.draft(self.pid,self.bid,d['id'])['text'],TEXT)

    def test_a_second_queued_run_stops_before_another_paid_response(self):
        one=self.run_task(mode='collaborative');two=self.run_task(mode='collaborative')
        self.worker.tick();self.worker.tick()
        r=next(r for r in self.worker.list_runs(self.pid,self.bid) if r['id']==two)
        self.assertIn(r['jobs'][0]['error']['code'],('DRAFT_ALREADY_EXISTS','STALE_HEAD'));self.assertEqual(self.provider.generate.call_count,1);self.assertEqual(len(self.snap()['drafts']),1)

    def test_manual_creation_during_generation_does_not_steal_the_reserved_chapter_number(self):
        rid=self.run_task()
        def writing(*args):
            self.manual=self.store.create_draft(self.pid,self.bid,{'expected_head':self.head(),'volume_id':self.vid})
            return {'title':'山门','text':TEXT,'changes':[]},copy.deepcopy(USAGE)
        self.provider.generate.side_effect=writing;self.worker.tick()
        run=next(r for r in self.worker.list_runs(self.pid,self.bid) if r['id']==rid)
        self.assertEqual(run['jobs'][0]['status'],'completed',run['jobs'][0]['error'])
        self.assertEqual(self.manual['seq'],2);self.assertEqual(self.snap()['state']['chapters'][0]['seq'],1)
        self.assertEqual(self.store.draft(self.pid,self.bid,self.manual['id'])['text'],'')

    def test_legacy_alternate_cannot_be_saved_as_a_second_formal_chapter(self):
        one=self.draft();two=self.legacy_copy(one);self.accept(one)
        two=self.store.rebase_draft(self.pid,self.bid,two['id'],self.head());two=self.approved(two)
        with self.assertRaises(AppError) as e:self.store.accept_draft(self.pid,self.bid,two['id'],{'expected_head':two['base_commit'],'version':two['version']})
        self.assertEqual(e.exception.code,'CHAPTER_ALREADY_SAVED');self.assertEqual(len(self.snap()['state']['chapters']),1)

    def test_alternate_can_explicitly_become_a_revision_without_losing_original_text(self):
        one=self.draft();two=self.legacy_copy(one);saved=self.accept(one);original=self.store.draft(self.pid,self.bid,two['id'])['text']
        revised=self.store.revise_candidate(self.pid,self.bid,two['id'],{'expected_head':self.head(),'version':two['version']})
        self.assertEqual(revised['chapter_id'],one['chapter_id']);self.assertEqual(revised['text'],original);self.assertIsNone(revised['model_review'])
        self.accept(revised)
        self.assertEqual(len(self.snap()['state']['chapters']),1)
        self.assertEqual(self.store.revision(self.pid,self.bid,saved['revision_id'])['text'],TEXT)
        self.assertEqual(self.store.revision(self.pid,self.bid,self.snap()['state']['chapters'][0]['revision_id'])['text'],original)

    def test_unchanged_editing_copy_is_not_an_unpublished_revision(self):
        one=self.draft();self.accept(one)
        d=self.store.create_draft(self.pid,self.bid,{'chapter_id':one['chapter_id'],'reuse':True,'expected_head':self.head()})
        self.assertFalse(d['has_unpublished_changes']);self.assertTrue(d['saved_revision_id'])
        updated=self.store.update_draft(self.pid,self.bid,d['id'],{'version':d['version'],'text':TEXT+'修改。'})
        self.assertTrue(updated['has_unpublished_changes']);self.assertIsNone(updated['review'])

    def test_saved_plan_opens_a_revision_of_existing_logical_chapter(self):
        one=self.draft();self.accept(one);opened=self.draft();again=self.draft()
        self.assertEqual(opened['chapter_id'],one['chapter_id']);self.assertEqual(opened['id'],again['id']);self.assertFalse(opened['has_unpublished_changes'])

    def test_candidates_do_not_cross_branches_or_projects(self):
        one=self.draft();fork=self.store.fork(self.pid,self.bid,self.head(),'另一个版本')
        other=self.store.create_draft(self.pid,fork['branch_id'],{'plan_id':self.plan,'expected_head':self.head()})
        self.assertNotEqual(one['id'],other['id']);self.assertEqual(other['seq'],1)
        with self.assertRaises(AppError):self.store.revise_candidate(self.pid,fork['branch_id'],one['id'],{'expected_head':self.head(),'version':one['version']})

    def test_saved_alternate_is_marked_as_a_candidate_of_the_formal_chapter(self):
        one=self.draft();two=self.legacy_copy(one);self.accept(one)
        d=next(d for d in self.snap()['drafts'] if d['id']==two['id'])
        self.assertEqual(d['seq'],1);self.assertEqual(d['formal_chapter_id'],one['chapter_id']);self.assertTrue(d['has_unpublished_changes'])
        with self.assertRaises(AppError) as e:self.run_task(operation='review',draft_id=d['id'],draft_version=d['version'])
        self.assertEqual(e.exception.code,'CANDIDATE_IS_REVISION')
        with self.assertRaises(AppError) as e:self.run_task(initial_draft_id=d['id'],initial_draft_version=d['version'])
        self.assertEqual(e.exception.code,'INITIAL_CHAPTER_SAVED')

    def test_legacy_unrelated_drafts_keep_their_displayed_numbers_when_accepted_out_of_order(self):
        one=self.store.create_draft(self.pid,self.bid,{'text':TEXT,'volume_id':self.vid,'expected_head':self.head()});two=self.legacy_copy(one)
        self.assertEqual(self.store.draft(self.pid,self.bid,two['id'])['seq'],2)
        self.accept(two);self.assertEqual(self.snap()['state']['chapters'][0]['seq'],2)
        one=self.store.rebase_draft(self.pid,self.bid,one['id'],self.head());self.accept(one)
        self.assertEqual([c['seq'] for c in self.snap()['state']['chapters']],[1,2])

