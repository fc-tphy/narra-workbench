"""Author publication never depends on, or starts, a model review."""
import copy,json,unittest
from unittest.mock import Mock
import test_prose_policy as fixture
from novel_app.logic import AppError,uid,dump
from novel_app.provider import REVIEW_VERSION

USAGE={'engine':'api','model':'test-model','input_tokens':100,'output_tokens':100,'cost':.001}


class IndependentSaveTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.ProsePolicyTests(methodName='runTest');self.h.setUp()
        self.store,self.provider,self.worker=self.h.store,self.h.provider,self.h.worker
        self.pid,self.bid=self.h.pid,self.h.bid
        self.d=self.store.create_draft(self.pid,self.bid,{'title':'第一章 灯下','text':'她把灯放在桌上。','target_chars':1000})
        self.provider.review=Mock(side_effect=AssertionError('Manual saving must not review'))
        self.provider.generate=Mock(side_effect=AssertionError('Manual saving must not generate'))
        self.provider.rewrite=Mock(side_effect=AssertionError('Manual saving must not rewrite'))
    def tearDown(self):self.h.tearDown()
    def current(self):return self.store.draft(self.pid,self.bid,self.d['id'])
    def save(self,d=None,**extra):
        d=d or self.current()
        return self.store.save_manuscript(self.pid,self.bid,d['id'],{'expected_head':self.h.snap()['branch']['head'],'version':d['version'],**extra})
    def review(self,passed=True):
        d=self.current();output=copy.deepcopy(fixture.GOOD)
        if not passed:output.update({'passed':False,'issues':[{'category':'language','severity':'must_fix','quote':'把灯放在桌上','explanation':'调整表达。'}]})
        return self.store.save_model_review(self.pid,self.bid,d['id'],output,d['version'],d['base_commit'],'test-model',REVIEW_VERSION)

    def test_unreviewed_short_text_can_be_saved_without_a_configured_provider(self):
        self.provider.save({'clear_key':True});result=self.save();r=self.store.revision(self.pid,self.bid,result['revision_id'])
        self.assertEqual(r['text'],self.d['text']);self.assertEqual(r['save_info']['review_status'],'not_reviewed');self.assertIsNone(r['model_review'])
        self.assertEqual(self.h.snap()['counts']['chapters'],1);self.assertEqual(self.worker.list_runs(self.pid,self.bid),[])
        self.provider.review.assert_not_called();self.provider.generate.assert_not_called();self.provider.rewrite.assert_not_called()

    def test_current_review_is_reused_without_new_report_or_charge(self):
        d=self.store.update_draft(self.pid,self.bid,self.d['id'],{'version':self.d['version'],'target_chars':1})
        reviewed=self.review();before=copy.deepcopy(reviewed['model_review']);result=self.save(reviewed)
        r=self.store.revision(self.pid,self.bid,result['revision_id']);self.assertEqual(r['model_review'],before)
        self.assertEqual(result['save_info']['review_status'],'passed');self.provider.review.assert_not_called()

    def test_failed_review_can_be_saved_without_claiming_it_passed(self):
        reviewed=self.review(False);result=self.save(reviewed);r=self.store.revision(self.pid,self.bid,result['revision_id'])
        self.assertEqual(result['save_info']['review_status'],'issues');self.assertFalse(r['model_review']['passed'])
        self.assertEqual(r['text'],self.d['text']);self.assertEqual(len(r['model_review']['issues']),1)

    def test_settings_change_does_not_force_rebase_or_paid_reaudit(self):
        reviewed=self.review();self.h.save();result=self.save(reviewed)
        self.assertEqual(result['save_info']['review_status'],'stale');self.assertEqual(self.current()['text'],self.d['text'])
        self.assertEqual(self.current()['model_review'],reviewed['model_review']);self.provider.review.assert_not_called()

    def test_edited_prose_saves_as_unaudited_and_keeps_exact_author_text(self):
        reviewed=self.review();edited=self.store.update_draft(self.pid,self.bid,self.d['id'],{'version':reviewed['version'],'text':'作者刚补的新句子。\n\n保持分段。'})
        result=self.save(edited);r=self.store.revision(self.pid,self.bid,result['revision_id'])
        self.assertEqual(r['text'],edited['text']);self.assertEqual(r['save_info']['review_status'],'not_reviewed')

    def test_formal_revision_can_be_saved_and_old_version_is_retained(self):
        first=self.save();chapter=self.h.snap()['state']['chapters'][0]
        edit=self.store.create_draft(self.pid,self.bid,{'chapter_id':chapter['id'],'expected_head':first['head']})
        edit=self.store.update_draft(self.pid,self.bid,edit['id'],{'version':edit['version'],'text':'灯已经熄了。'})
        result=self.save(edit)
        self.assertEqual(self.h.snap()['counts']['chapters'],1);self.assertNotEqual(result['revision_id'],first['revision_id'])
        self.assertEqual(self.store.revision(self.pid,self.bid,first['revision_id'])['text'],self.d['text'])
        self.assertEqual(self.store.revision(self.pid,self.bid,result['revision_id'])['text'],'灯已经熄了。')

    def test_newer_formal_revision_cannot_be_overwritten_by_an_old_edit_copy(self):
        first=self.save();chapter=self.h.snap()['state']['chapters'][0]
        edit=self.store.create_draft(self.pid,self.bid,{'chapter_id':chapter['id'],'expected_head':first['head']})
        with self.store.transaction() as db:
            row=dict(db.execute('SELECT * FROM drafts WHERE id=?',(edit['id'],)).fetchone());payload=json.loads(row['payload']);other=uid('draft');payload['id']=other
            db.execute('INSERT INTO drafts VALUES(?,?,?,?,?,?,?,?,?)',(other,self.pid,self.bid,row['base_commit'],dump(payload),row['version'],'draft',row['created_at'],row['updated_at']))
        edit=self.store.update_draft(self.pid,self.bid,edit['id'],{'version':edit['version'],'text':'新的正式内容。'});self.save(edit)
        with self.assertRaises(AppError) as error:self.save(self.store.draft(self.pid,self.bid,other))
        self.assertEqual(error.exception.code,'STALE_MANUSCRIPT');self.assertEqual(self.h.snap()['counts']['chapters'],1)

    def test_empty_stale_version_and_wrong_branch_saves_are_rejected(self):
        empty=self.store.update_draft(self.pid,self.bid,self.d['id'],{'version':self.d['version'],'text':'  \n'})
        with self.assertRaises(AppError) as error:self.save(empty)
        self.assertEqual(error.exception.code,'EMPTY_MANUSCRIPT')
        updated=self.store.update_draft(self.pid,self.bid,empty['id'],{'version':empty['version'],'text':'新的文字。'})
        with self.assertRaises(AppError):self.save(empty)
        fork=self.store.fork(self.pid,self.bid,updated['base_commit'],'另一分支')
        with self.assertRaises(AppError):self.store.save_manuscript(self.pid,fork['branch_id'],updated['id'],{'version':updated['version'],'expected_head':fork['head']})
        self.assertEqual(self.h.snap()['counts']['chapters'],0)

    def test_repeated_save_is_idempotent(self):
        first=self.save();second=self.save();self.assertEqual(first['revision_id'],second['revision_id']);self.assertTrue(second['already_accepted']);self.assertEqual(self.h.snap()['counts']['chapters'],1)

    def test_manual_api_does_not_disable_automatic_quality_gates(self):
        with self.assertRaises(AppError) as error:self.store.accept_draft(self.pid,self.bid,self.d['id'],{'version':self.d['version'],'expected_head':self.d['base_commit']})
        self.assertEqual(error.exception.code,'CHAPTER_TOO_SHORT')
        with self.assertRaises(AppError):self.save(automatic=True)
        self.assertEqual(self.h.snap()['counts']['chapters'],0)

    def test_review_operation_cannot_publish_even_with_legacy_automatic_mode(self):
        self.provider.review=Mock(return_value=(copy.deepcopy(fixture.GOOD),USAGE))
        self.worker.create_run(self.pid,self.bid,{'idempotency_key':'review','expected_head':self.d['base_commit'],'engine':'api','operation':'review','draft_id':self.d['id'],'mode':'automatic','budget':10})
        self.worker.tick();self.worker.tick();self.assertEqual(self.h.snap()['counts']['chapters'],0)
        self.assertEqual(self.worker.list_runs(self.pid,self.bid)[0]['status'],'completed')
        self.save();self.provider.review.assert_called_once();self.assertEqual(self.h.snap()['counts']['chapters'],1)

    def test_save_during_processing_is_rejected(self):
        self.worker.create_run(self.pid,self.bid,{'idempotency_key':'review','expected_head':self.d['base_commit'],'engine':'api','operation':'review','draft_id':self.d['id'],'budget':10})
        with self.assertRaises(AppError) as error:self.save()
        self.assertEqual(error.exception.code,'DRAFT_BUSY');self.assertEqual(self.h.snap()['counts']['chapters'],0)

    def test_manual_save_of_batch_chapter_pauses_remaining_writing(self):
        self.store.trash_draft(self.pid,self.bid,self.d['id'],self.d['version'])
        self.provider.generate=Mock(return_value=({'title':'第一章 灯下','text':fixture.TEXT,'changes':[]},USAGE))
        self.provider.review=Mock(return_value=(copy.deepcopy(fixture.GOOD),USAGE))
        self.worker.create_run(self.pid,self.bid,{'idempotency_key':'batch','expected_head':self.h.snap()['branch']['head'],'engine':'api','operation':'generate','mode':'collaborative','max_chapters':3,'budget':10,'use_dice':False})
        self.worker.tick();run=self.worker.list_runs(self.pid,self.bid)[0];d=self.store.draft(self.pid,self.bid,run['jobs'][0]['payload']['draft_id'])
        result=self.save(d);self.assertTrue(result['remaining_tasks_paused']);self.worker.tick()
        self.provider.generate.assert_called_once();self.assertEqual(self.worker.list_runs(self.pid,self.bid)[0]['status'],'paused')
        self.assertEqual(self.h.snap()['counts']['chapters'],1)

