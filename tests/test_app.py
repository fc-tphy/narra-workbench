from planning_fixtures import fake_plan
import copy
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

from novel_app.store import Store
from novel_app.provider import Provider
from novel_app.jobs import Worker
from novel_app.logic import AppError, digest, count_chars, timeline_validate, meaning_risks, dump

ROOT=Path(__file__).resolve().parents[1]
TMP=ROOT/'.cache'/'tests'
TMP.mkdir(parents=True,exist_ok=True)


class NovelTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=str(TMP))
        self.root=Path(self.tmp.name)
        self.store=Store(self.root)
        self.project=self.store.create_project({},demo=True)
        self.pid=self.project['project_id']
        self.bid=self.project['branch_id']
        self.provider=Provider(self.root)
        self.provider.plan_next=Mock(side_effect=fake_plan)
        self.worker=Worker(self.store,self.provider)

    def tearDown(self):
        self.tmp.cleanup()

    def snapshot(self,bid=None):
        return self.store.snapshot(self.pid,bid or self.bid)

    def draft(self,text='林舟把账簿交到沈棠手里。',chapter_id=None):
        data={'plan_id':'plan_next'} if not chapter_id else {'chapter_id':chapter_id}
        draft=self.store.create_draft(self.pid,self.bid,data)
        return self.store.update_draft(self.pid,self.bid,draft['id'],{'version':draft['version'],'text':text})

    def accept(self,draft,**extra):
        draft=self.store.review_draft(self.pid,self.bid,draft['id'])
        return self.store.accept_draft(self.pid,self.bid,draft['id'],{'expected_head':draft['base_commit'],'version':draft['version'],**extra})

    def create_run(self,**overrides):
        data={'idempotency_key':'test-run','expected_head':self.snapshot()['branch']['head'],'plan_id':'plan_next','engine':'demo','mode':'collaborative','max_chapters':1}
        data.update(overrides)
        return self.worker.create_run(self.pid,self.bid,data)

    def test_character_count_is_unicode_not_title_or_tokens(self):
        self.assertEqual(count_chars('甲 乙\n，😀\tA'),5)
        state=self.snapshot()
        total=sum(self.store.revision(self.pid,self.bid,c['revision_id'])['chars'] for c in state['state']['chapters'])
        self.assertEqual(total,state['counts']['chars'])

    def test_draft_does_not_change_formal_state(self):
        before=self.snapshot()
        self.draft()
        after=self.snapshot()
        self.assertEqual(before['branch']['head'],after['branch']['head'])
        self.assertEqual(before['state'],after['state'])
        self.assertEqual(after['counts']['drafts'],1)

    def test_accept_is_atomic_and_idempotent(self):
        d=self.draft()
        result=self.accept(d)
        repeated=self.store.accept_draft(self.pid,self.bid,d['id'],{})
        self.assertEqual(result['head'],repeated['head'])
        self.assertTrue(repeated['already_accepted'])
        self.assertEqual(self.snapshot()['counts']['chapters'],4)
        with self.store.connect() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM outbox WHERE commit_id=?',(result['head'],)).fetchone()[0],1)

    def test_partial_commit_rolls_back_revision_and_world_state(self):
        d=self.store.review_draft(self.pid,self.bid,self.draft()['id'])
        before=self.snapshot()
        with self.store.connect() as db:
            count=db.execute('SELECT COUNT(*) FROM revisions').fetchone()[0]
        with patch.object(self.store,'_commit',side_effect=RuntimeError('injected failure')):
            with self.assertRaises(RuntimeError):
                self.store.accept_draft(self.pid,self.bid,d['id'],{'version':d['version'],'expected_head':d['base_commit']})
        self.assertEqual(before['state'],self.snapshot()['state'])
        with self.store.connect() as db:
            self.assertEqual(count,db.execute('SELECT COUNT(*) FROM revisions').fetchone()[0])
        self.assertEqual(self.store.draft(self.pid,self.bid,d['id'])['status'],'draft')

    def test_two_drafts_based_on_same_head_cannot_both_commit(self):
        one=self.draft('第一份正文。')
        other=self.store.create_draft(self.pid,self.bid,{'text':'第二份正文。','expected_head':one['base_commit']})
        two=self.store.review_draft(self.pid,self.bid,other['id'])
        self.accept(one)
        with self.assertRaises(AppError) as error:
            self.store.accept_draft(self.pid,self.bid,two['id'],{'version':two['version'],'expected_head':two['base_commit']})
        self.assertEqual(error.exception.code,'STALE_HEAD')
        self.assertEqual(self.snapshot()['counts']['chapters'],4)

    def test_draft_version_race_is_rejected(self):
        d=self.draft()
        self.store.update_draft(self.pid,self.bid,d['id'],{'version':d['version'],'text':'新稿。'})
        with self.assertRaises(AppError) as e:
            self.store.update_draft(self.pid,self.bid,d['id'],{'version':d['version'],'text':'覆盖。'})
        self.assertEqual(e.exception.code,'STALE_DRAFT')

    def test_branch_inherits_only_fork_ancestors(self):
        old=self.snapshot()
        child=self.store.fork(self.pid,self.bid,old['branch']['head'],'另一条路')['branch_id']
        self.accept(self.draft())
        self.assertEqual(old['state'],self.snapshot(child)['state'])
        self.assertEqual(len(self.store.history(self.pid,child)),1)
        self.assertEqual(len(self.store.history(self.pid,self.bid)),2)

    def test_replaced_evidence_is_removed_only_on_modified_branch(self):
        before=self.snapshot()
        child=self.store.fork(self.pid,self.bid,before['branch']['head'],'保留旧稿')['branch_id']
        last=before['state']['chapters'][-1]
        oldfacts=[f for f in before['state']['facts'] if f['source'].get('revision_id')==last['revision_id']]
        self.assertTrue(oldfacts)
        d=self.draft('四十七石的货物是什么，我们还不知道。\n\n林舟合上账。',last['id'])
        self.accept(d,confirm_impact=True)
        self.assertFalse(any(f['source'].get('revision_id')==last['revision_id'] for f in self.snapshot()['state']['facts']))
        self.assertTrue(any(f['source'].get('revision_id')==last['revision_id'] for f in self.snapshot(child)['state']['facts']))
        self.assertNotEqual(self.snapshot()['state']['chapters'][-1]['revision_id'],last['revision_id'])

    def test_time_feasibility_reports_exact_fourteen_day_deficit(self):
        state=copy.deepcopy(self.snapshot()['state'])
        m=state['milestones'][2]
        m['requirements']=[{'id':'q','title':'资格','duration':5,'after':[]},{'id':'t','title':'旅行','duration':12,'after':['q']}]
        result=next(r for r in timeline_validate(state,177)['results'] if r['id']==m['id'])
        self.assertEqual(result['status'],'blocked')
        self.assertEqual(result['slack'],-14)
        self.assertIn('14',result['message'])

    def test_parallel_prerequisites_are_not_added_as_sequential(self):
        state=copy.deepcopy(self.snapshot()['state'])
        m=state['milestones'][2]
        m['requirements']=[{'id':'a','title':'甲','duration':5,'after':[]},{'id':'b','title':'乙','duration':12,'after':[]}]
        result=next(r for r in timeline_validate(state,164)['results'] if r['id']==m['id'])
        self.assertEqual(result['slack'],4)

    def test_cycle_is_reported(self):
        state=copy.deepcopy(self.snapshot()['state'])
        m=state['milestones'][2]
        m['requirements']=[{'id':'a','duration':1,'after':['b']},{'id':'b','duration':1,'after':['a']}]
        result=next(r for r in timeline_validate(state)['results'] if r['id']==m['id'])
        self.assertEqual(result['status'],'blocked')
        self.assertIn('循环',result['message'])

    def test_locked_fields_require_explicit_reason(self):
        snap=self.snapshot()
        m=copy.deepcopy(snap['state']['milestones'][2])
        m['day']=190
        with self.assertRaises(AppError) as e:
            self.store.mutate(self.pid,self.bid,snap['branch']['head'],'milestone',m)
        self.assertEqual(e.exception.code,'LOCKED_FIELD')
        m['unlock_reason']='作者决定推迟会盟，已核对其他锁定项。'
        self.store.mutate(self.pid,self.bid,snap['branch']['head'],'milestone',m)
        self.assertEqual(self.snapshot()['state']['milestones'][2]['day'],190)
        self.assertTrue(self.snapshot()['state']['milestones'][2]['locks']['core_event'])

    def test_future_outline_is_not_a_fact(self):
        snap=self.snapshot()
        plan=copy.deepcopy(snap['state']['plans'][0])
        plan['goal']='证人获救，会盟成功。'
        self.store.mutate(self.pid,self.bid,snap['branch']['head'],'plan',plan)
        self.assertEqual(snap['state']['facts'],self.snapshot()['state']['facts'])
        self.assertIsNone(self.snapshot()['state']['milestones'][2]['occurred_chapter_id'])

    def test_pov_context_excludes_unknown_secret(self):
        context=self.store.context(self.pid,self.bid,'plan_next')
        self.assertNotIn('白塔',dump(context['character_knowledge']))
        self.assertNotIn('fact_secret',dump(context['manifest']))
        author=self.store.search(self.pid,self.bid,'白塔')
        pov=self.store.search(self.pid,self.bid,'白塔','char_linzhou')
        self.assertTrue(author['results'])
        self.assertFalse(pov['results'])

    def test_unknown_knowledge_cannot_be_found_by_raw_passage_fallback(self):
        result=self.store.search(self.pid,self.bid,'账簿','char_witness')
        self.assertFalse(any(r['kind']=='passage' for r in result['results']))

    def test_foreign_project_reference_is_rejected(self):
        p=self.store.create_project({'title':'另一本书'})
        with self.assertRaises(AppError):
            self.store.snapshot(self.pid,p['branch_id'])
        with self.assertRaises(AppError):
            self.store.draft(p['project_id'],p['branch_id'],self.draft()['id'])

    def test_source_hash_must_match_real_paragraph(self):
        snap=self.snapshot()
        fact=copy.deepcopy(snap['state']['facts'][-1])
        fact['id']='bad-evidence'
        fact['source']['source_hash']='0'*64
        with self.assertRaises(AppError) as e:
            self.store.mutate(self.pid,self.bid,snap['branch']['head'],'fact',fact)
        self.assertEqual(e.exception.code,'INVALID_EVIDENCE')

    def test_fulfilled_promise_requires_actual_prose(self):
        snap=self.snapshot()
        promise=copy.deepcopy(snap['state']['promises'][0])
        promise['status']='兑现'
        with self.assertRaises(AppError) as e:
            self.store.mutate(self.pid,self.bid,snap['branch']['head'],'promise',promise)
        self.assertEqual(e.exception.code,'MISSING_REQUIRED_EVIDENCE')

    def test_flashback_does_not_rewind_world_clock(self):
        d=self.draft('他记起第六十天的那场雨。')
        d=self.store.update_draft(self.pid,self.bid,d['id'],{'version':d['version'],'world_start':60,'world_end':60})
        self.accept(d)
        self.assertEqual(self.snapshot()['state']['world_day'],164)

    def test_protected_sentence_cannot_be_removed_by_language_patch(self):
        last=self.snapshot()['state']['chapters'][-1]
        d=self.draft(chapter_id=last['id'])
        before='四十七石的货物是什么，我们还不知道。'
        # First return to protected original in the draft.
        d=self.store.update_draft(self.pid,self.bid,d['id'],{'version':d['version'],'text':before})
        with self.assertRaises(AppError) as e:
            self.store.apply_patch(self.pid,self.bid,d['id'],{'version':d['version'],'before':before,'after':'货物是铁器。','confirm_meaning':True})
        self.assertEqual(e.exception.code,'PROTECTED_MEANING')

    def test_promise_strength_change_requires_explicit_confirmation(self):
        d=self.draft('“我一定回来。”')
        with self.assertRaises(AppError) as e:
            self.store.apply_patch(self.pid,self.bid,d['id'],{'version':d['version'],'before':'一定','after':'尽量'})
        self.assertEqual(e.exception.code,'MEANING_REVIEW_REQUIRED')
        changed=self.store.apply_patch(self.pid,self.bid,d['id'],{'version':d['version'],'before':'一定','after':'尽量','confirm_meaning':True})
        self.assertIn('尽量',changed['text'])
        self.assertIsNone(changed['review'])

    def test_hard_issues_cannot_be_ignored(self):
        snap=self.snapshot()
        self.store.mutate(self.pid,self.bid,snap['branch']['head'],'style',{'description':'明确禁用词','scope':'全书','term':'违禁词','replacement':'','priority':'must_fix','exceptions':''})
        d=self.store.review_draft(self.pid,self.bid,self.draft('违禁词。')['id'])
        item=next(i for i in d['review']['issues'] if i['severity']=='must_fix')
        with self.assertRaises(AppError) as e:
            self.store.resolve_issue(self.pid,self.bid,d['id'],{'version':d['version'],'issue_id':item['issue_id'],'reason':'不想改'})
        self.assertEqual(e.exception.code,'HARD_ISSUES')

    def test_scope_exception_is_review_not_automatic_error(self):
        snap=self.snapshot()
        self.store.mutate(self.pid,self.bid,snap['branch']['head'],'style',{'description':'旁白避免词项','scope':'旁白','term':'显然','replacement':'','priority':'must_fix','exceptions':'正式文书可以使用'})
        d=self.store.review_draft(self.pid,self.bid,self.draft('“显然如此。”')['id'])
        item=next(i for i in d['review']['issues'] if i['category']=='language')
        self.assertEqual(item['severity'],'review')
        self.assertEqual(item['evidence_status'],'insufficient')

    def test_changed_prose_invalidates_old_review(self):
        d=self.store.review_draft(self.pid,self.bid,self.draft()['id'])
        changed=self.store.update_draft(self.pid,self.bid,d['id'],{'version':d['version'],'text':'沈棠没有回答。'})
        self.assertIsNone(changed['review'])
        with self.assertRaises(AppError) as e:
            self.store.accept_draft(self.pid,self.bid,d['id'],{'version':changed['version'],'expected_head':d['base_commit']})
        self.assertEqual(e.exception.code,'REVIEW_REQUIRED')

    def test_dice_and_run_request_are_idempotent(self):
        run=self.create_run()
        repeat=self.create_run()
        self.assertEqual(run['run_id'],repeat['run_id'])
        self.assertTrue(repeat['reused'])
        self.worker.tick()
        saved=self.worker.list_runs(self.pid,self.bid)[0]
        job=saved['jobs'][0]
        first=job['dice']
        self.assertEqual(first,self.worker.draw(job['id'],self.bid,self.snapshot()['branch']['head']))
        self.assertEqual(saved['jobs'][0]['status'],'awaiting_accept')
        with self.assertRaises(AppError) as e:
            self.create_run(max_chapters=2)
        self.assertEqual(e.exception.code,'IDEMPOTENCY_CONFLICT')

    def test_automatic_batch_reads_each_previous_commit(self):
        self.create_run(mode='automatic',max_chapters=3)
        for _ in range(5):self.worker.tick()
        run=self.worker.list_runs(self.pid,self.bid)[0]
        self.assertEqual(run['status'],'completed')
        self.assertEqual(self.snapshot()['counts']['chapters'],6)
        self.assertEqual(len({j['payload']['base_commit'] for j in run['jobs']}),3)
        self.assertEqual(len({j['dice']['id'] for j in run['jobs']}),3)
        self.assertEqual(self.snapshot()['counts']['confirmed_facts'],5)

    def test_cancel_after_generation_blocks_automatic_commit(self):
        self.create_run()
        self.worker.tick()
        run=self.worker.list_runs(self.pid,self.bid)[0]
        d=self.store.draft(self.pid,self.bid,run['jobs'][0]['payload']['draft_id'])
        self.worker.control(self.pid,self.bid,run['id'],'cancel')
        with self.assertRaises(AppError) as e:
            self.store.accept_draft(self.pid,self.bid,d['id'],{'expected_head':d['base_commit'],'version':d['version'],'automatic':True})
        self.assertEqual(e.exception.code,'RUN_NOT_ACTIVE')
        self.assertEqual(self.snapshot()['counts']['chapters'],3)

    def test_project_export_import_preserves_text_states_and_branches(self):
        snap=self.snapshot()
        child=self.store.fork(self.pid,self.bid,snap['branch']['head'],'支线')['branch_id']
        self.accept(self.draft())
        exported=self.store.export(self.pid,self.bid)
        package=json.loads(Path(exported['path']).read_text())
        restored=self.store.import_package(package)
        other=self.store.snapshot(restored['project_id'],restored['branch_id'])
        original=self.snapshot()
        self.assertEqual(other['counts']['chars'],original['counts']['chars'])
        self.assertEqual(other['counts']['chapters'],original['counts']['chapters'])
        self.assertEqual(other['counts']['confirmed_facts'],original['counts']['confirmed_facts'])
        self.assertEqual(len(other['branches']),2)
        self.assertEqual([c['id'] for c in other['state']['chapters']],[c['id'] for c in original['state']['chapters']])
        original_hashes=[c['source_hash'] for c in original['state']['chapters']]
        self.assertEqual(original_hashes,[c['source_hash'] for c in other['state']['chapters']])

    def test_corrupt_package_is_rejected_without_partial_project(self):
        export=self.store.export(self.pid,self.bid)
        package=json.loads(Path(export['path']).read_text())
        package['revisions'][0]['payload']['text']='偷偷改稿'
        before=len(self.store.projects())
        with self.assertRaises(AppError) as e:self.store.import_package(package)
        self.assertEqual(e.exception.code,'HASH_MISMATCH')
        self.assertEqual(before,len(self.store.projects()))

    def test_database_backup_restores_exact_head_and_task(self):
        self.create_run()
        self.worker.tick()
        d=self.draft()
        backup=self.store.backup()
        recovered=self.root/'restored'
        (recovered/'.data').mkdir(parents=True)
        (recovered/'.data'/'novel.sqlite3').write_bytes(Path(backup['path']).read_bytes())
        restored=Store(recovered)
        other=restored.snapshot(self.pid,self.bid)
        self.assertEqual(other['branch']['head'],self.snapshot()['branch']['head'])
        self.assertEqual(other['state'],self.snapshot()['state'])
        self.assertEqual(restored.draft(self.pid,self.bid,d['id'])['text'],d['text'])
        jobs=Worker(restored,Provider(recovered)).list_runs(self.pid,self.bid)
        self.assertEqual(jobs[0]['jobs'][0]['status'],'awaiting_accept')

    def test_restore_creates_new_commit_and_keeps_history(self):
        before=self.snapshot()
        self.accept(self.draft())
        current=self.snapshot()
        restored=self.store.restore(self.pid,self.bid,current['branch']['head'],before['branch']['head'])
        after=self.snapshot()
        self.assertEqual(before['state'],after['state'])
        self.assertNotEqual(restored['head'],before['branch']['head'])
        self.assertEqual(len(self.store.history(self.pid,self.bid)),3)

    def test_text_export_is_exact_and_has_no_structured_reports(self):
        snap=self.snapshot()
        path=self.store.export(self.pid,self.bid,'txt')['path']
        text=Path(path).read_text()
        for c in snap['state']['chapters']:
            rev=self.store.revision(self.pid,self.bid,c['revision_id'])
            self.assertIn(rev['text'],text)
        self.assertNotIn('context_manifest',text)

    def test_credentials_never_appear_in_public_config_or_export(self):
        key='test-secret-not-real'
        public=self.provider.save({'base_url':'https://example.com/v1','model':'unit-model','api_key':key,'input_price':1,'output_price':2})
        self.assertNotIn(key,dump(public))
        self.assertTrue(public['has_key'])
        key_path = self.root/'.data'/'provider.json'
        if os.name == 'nt':
            self.assertTrue(os.access(key_path, os.R_OK | os.W_OK))
        else:
            self.assertEqual(key_path.stat().st_mode&0o777,0o600)
        data=Path(self.store.export(self.pid,self.bid)['path']).read_text()
        self.assertNotIn(key,data)
        self.assertNotIn('api_key',data)

    def test_raw_provider_response_is_schema_checked_and_usage_recorded(self):
        self.provider.save({'base_url':'https://example.com/v1','model':'unit-model','api_key':'not-real','input_price':1,'output_price':2})
        class Response:
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def read(self,size):return json.dumps({'id':'response_1','choices':[{'finish_reason':'stop','message':{'content':'{"title":"章","text":"正文。","changes":[]}'}}],'usage':{'prompt_tokens':100,'completion_tokens':200}}).encode()
        class Opener:
            def open(self,*args,**kwargs):return Response()
        with patch('urllib.request.build_opener',return_value=Opener()):
            output,usage=self.provider.generate(self.store.context(self.pid,self.bid,'plan_next'),None)
        self.assertEqual(output['text'],'正文。')
        self.assertAlmostEqual(usage['cost'],0.0005)

    def test_truncated_response_is_not_accepted_and_keeps_usage(self):
        self.provider.save({'base_url':'https://example.com/v1','model':'unit-model','api_key':'not-real','input_price':1,'output_price':2})
        class Response:
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def read(self,size):return json.dumps({'id':'response_2','choices':[{'finish_reason':'length','message':{'content':'{"title":"被截断'}}],'usage':{'prompt_tokens':100,'completion_tokens':200}}).encode()
        class Opener:
            def open(self,*args,**kwargs):return Response()
        with patch('urllib.request.build_opener',return_value=Opener()):
            with self.assertRaises(AppError) as e:self.provider.generate({},None)
        self.assertEqual(e.exception.code,'INCOMPLETE_MODEL_OUTPUT')
        self.assertEqual(e.exception.details['usage']['input_tokens'],100)
        self.assertEqual(self.snapshot()['counts']['chapters'],3)

    def test_cache_tokens_are_not_counted_twice_or_mispriced(self):
        self.provider.save({'base_url':'https://example.com/v1','model':'unit-model','api_key':'not-real','input_price':1,'output_price':2})
        class Response:
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def read(self,size):return json.dumps({'choices':[{'finish_reason':'stop','message':{'content':'{"title":"章","text":"文。","changes":[]}'}}],'usage':{'prompt_tokens':100,'completion_tokens':50,'prompt_tokens_details':{'cached_tokens':80}}}).encode()
        class Opener:
            def open(self,*args,**kwargs):return Response()
        with patch('urllib.request.build_opener',return_value=Opener()):
            _,usage=self.provider.generate({},None)
        self.assertEqual(usage['input_tokens'],100)
        self.assertEqual(usage['cached_input_tokens'],80)
        self.assertAlmostEqual(usage['cost'],0.0002)
        self.assertTrue(usage['cost_is_estimate'])

    def test_api_budget_stops_before_external_call(self):
        self.provider.save({'base_url':'https://example.com/v1','model':'unit-model','api_key':'not-real','input_price':100,'output_price':100})
        self.create_run(engine='api',budget=0.000001)
        with patch.object(self.provider,'generate',side_effect=AssertionError('must not call')):
            self.worker.tick()
        run=self.worker.list_runs(self.pid,self.bid)[0]
        self.assertEqual(run['jobs'][0]['error']['code'],'BUDGET_LIMIT_REACHED')
        self.assertEqual(self.snapshot()['counts']['chapters'],3)

    def test_existing_text_import_does_not_invent_world_facts(self):
        snap=self.snapshot()
        self.store.import_text(self.pid,self.bid,snap['branch']['head'],'第一章 初见\n\n她见到了陌生人。\n\n第二章 离开\n\n她踏上旅途。')
        after=self.snapshot()
        self.assertEqual(after['counts']['chapters'],5)
        self.assertEqual(snap['state']['facts'],after['state']['facts'])

    def test_outbox_can_be_rebuilt_without_changing_canon(self):
        before=self.snapshot()
        processed=self.store.process_outbox()
        self.assertGreater(processed,0)
        self.assertEqual(before['state'],self.snapshot()['state'])
        self.assertEqual(before['branch']['head'],self.snapshot()['branch']['head'])

    def configure_api(self):
        self.provider.save({'base_url':'https://example.com/v1','model':'unit-model','api_key':'not-real','input_price':1,'output_price':2})

    def test_saved_api_output_resumes_without_another_model_call(self):
        self.configure_api()
        self.create_run(engine='api',budget=100)
        output={'title':'复用响应','text':'林舟在纸上标出一个问号。','changes':[]}
        usage={'engine':'api','input_tokens':100,'output_tokens':50,'cost':0.1}
        with patch.object(self.provider,'generate',return_value=(output,usage)) as call, patch.object(self.store,'create_draft',side_effect=RuntimeError('injected crash')), patch('traceback.print_exc'):
            self.worker.tick()
            self.assertEqual(call.call_count,1)
        run=self.worker.list_runs(self.pid,self.bid)[0]
        self.assertEqual(run['jobs'][0]['payload']['output'],output)
        self.worker.control(self.pid,self.bid,run['id'],'resume')
        with patch.object(self.provider,'generate',side_effect=AssertionError('must reuse response')):
            self.worker.tick()
        job=self.worker.list_runs(self.pid,self.bid)[0]['jobs'][0]
        self.assertEqual(job['status'],'awaiting_accept')
        self.assertEqual(len(job['payload']['attempts']),2)

    def test_retry_cost_includes_failed_and_successful_calls(self):
        self.configure_api()
        self.create_run(engine='api',budget=100)
        error=AppError('INVALID_MODEL_OUTPUT','结构化结果不完整。',502,details={'usage':{'engine':'api','input_tokens':10,'output_tokens':10,'cost':0.1},'response':{'id':'bad-response'}})
        with patch.object(self.provider,'generate',side_effect=error):self.worker.tick()
        run=self.worker.list_runs(self.pid,self.bid)[0]
        self.worker.control(self.pid,self.bid,run['id'],'resume')
        output={'title':'第二次尝试','text':'窗外的灯灭了。','changes':[]}
        usage={'engine':'api','input_tokens':20,'output_tokens':20,'cost':0.2}
        with patch.object(self.provider,'generate',return_value=(output,usage)):self.worker.tick()
        job=self.worker.list_runs(self.pid,self.bid)[0]['jobs'][0]
        self.assertEqual(job['status'],'awaiting_accept')
        self.assertEqual(len(job['payload']['attempts']),3)
        self.assertAlmostEqual(job['payload']['usage']['cost'],0.3)
        self.assertEqual(job['payload']['usage']['input_tokens'],30)

    def test_interrupted_api_call_becomes_unknown_and_requires_confirmation(self):
        self.configure_api()
        self.create_run(engine='api',budget=100)
        run=self.worker.list_runs(self.pid,self.bid)[0]
        job=run['jobs'][0]
        with self.store.transaction() as db:
            db.execute("UPDATE jobs SET status='writing',phase='writing',payload=? WHERE id=?",(dump({'engine':'api'}),job['id']))
        self.worker.recover()
        recovered=self.worker.list_runs(self.pid,self.bid)[0]['jobs'][0]
        self.assertEqual(recovered['status'],'result_unknown')
        self.assertIsNone(recovered['payload']['usage']['cost'])
        with self.assertRaises(AppError) as e:self.worker.control(self.pid,self.bid,run['id'],'resume')
        self.assertEqual(e.exception.code,'UPSTREAM_RESULT_UNKNOWN')
        self.worker.reconcile_usage(self.pid,self.bid,job['id'],{'confirmed_cost':0.25,'reason':'供应商测试账单已核对'})
        self.worker.control(self.pid,self.bid,run['id'],'resume',confirm_unknown=True)

    def test_cancel_during_external_call_keeps_late_result_as_draft(self):
        self.configure_api()
        result=self.create_run(engine='api',mode='automatic',budget=100)
        def late_output(*args):
            self.worker.control(self.pid,self.bid,result['run_id'],'cancel')
            return {'title':'晚到的响应','text':'林舟没有再说话。','changes':[]},{'engine':'api','input_tokens':10,'output_tokens':10,'cost':0.1}
        with patch.object(self.provider,'generate',side_effect=late_output):self.worker.tick()
        run=self.worker.list_runs(self.pid,self.bid)[0]
        self.assertEqual(run['status'],'cancelled')
        self.assertEqual(run['jobs'][0]['status'],'cancelled')
        self.assertEqual(self.snapshot()['counts']['chapters'],3)
        self.assertEqual(self.snapshot()['counts']['drafts'],1)

    def test_dice_ledger_survives_import_and_reexport(self):
        self.create_run()
        self.worker.tick()
        original=json.loads(Path(self.store.export(self.pid,self.bid)['path']).read_text())
        self.assertEqual(len(original['dice_results']),1)
        imported=self.store.import_package(original)
        exported=json.loads(Path(self.store.export(imported['project_id'],imported['branch_id'])['path']).read_text())
        self.assertEqual(len(exported['dice_results']),1)
        self.assertEqual(original['dice_results'][0]['id'],exported['dice_results'][0]['id'])
        self.assertEqual(json.loads(original['dice_results'][0]['payload'])['selected'],json.loads(exported['dice_results'][0]['payload'])['selected'])

    def test_import_rejects_markup_in_stable_ids(self):
        package=json.loads(Path(self.store.export(self.pid,self.bid)['path']).read_text())
        package['commits'][0]['state']['characters'][0]['id']='bad"><img src=x>'
        package['manifest']['content_hash']=digest({k:v for k,v in package.items() if k!='manifest'})
        with self.assertRaises(AppError) as e:self.store.import_package(package)
        self.assertEqual(e.exception.code,'INVALID_ID')

    def test_selected_final_text_change_has_valid_evidence(self):
        draft=self.draft('林舟把钥匙交给沈棠，亲眼看着她收进衣袋。')
        with self.store.transaction() as db:
            row=self.store.one(db,'SELECT payload FROM drafts WHERE id=?',(draft['id'],))
            payload=json.loads(row['payload'])
            payload['changes']=[{'id':'change_key','text':'沈棠持有钥匙。','kind':'world','entity_id':'char_shentang','property':'key_holder','value':'沈棠','known_by':['char_linzhou','char_shentang'],'quote':'林舟把钥匙交给沈棠'}]
            db.execute('UPDATE drafts SET payload=? WHERE id=?',(dump(payload),draft['id']))
        result=self.accept(draft,confirm_changes=['change_key'])
        fact=self.snapshot()['state']['facts'][-1]
        self.assertEqual(fact['source']['revision_id'],result['revision_id'])
        revision=self.store.revision(self.pid,self.bid,result['revision_id'])
        self.assertIn(fact['source']['quote'],revision['text'])
        self.assertEqual(self.snapshot()['counts']['confirmed_facts'],6)

    def test_current_character_projection_uses_world_time_and_evidence(self):
        snap=self.snapshot()
        fact={'kind':'world','text':'林舟在第165天抵达北岸。','entity_id':'char_linzhou','property':'location','value':'北岸','known_by':['char_linzhou'],'world_day':165,'acquired_day':165,'source':{'type':'author','note':'测试作者确认状态'}}
        self.store.mutate(self.pid,self.bid,snap['branch']['head'],'fact',fact)
        snap=self.snapshot()
        self.assertEqual(next(c for c in snap['current_characters'] if c['id']=='char_linzhou')['location'],'青石渡')
        self.store.mutate(self.pid,self.bid,snap['branch']['head'],'world_day',{'day':166,'reason':'作者确认两天时间跳跃'})
        snap=self.snapshot()
        char=next(c for c in snap['current_characters'] if c['id']=='char_linzhou')
        self.assertEqual(char['location'],'北岸')
        self.assertTrue(char['effective_state_sources']['location'])
        historical=self.store.canon(self.pid,self.bid,163)
        self.assertEqual(next(c for c in historical['characters'] if c['id']=='char_linzhou')['location'],'该历史时点尚未确认')

    def test_belief_does_not_change_objective_location(self):
        snap=self.snapshot()
        self.store.mutate(self.pid,self.bid,snap['branch']['head'],'fact',{'kind':'belief','text':'有人猜测林舟到了白塔。','entity_id':'char_linzhou','property':'location','value':'白塔','known_by':['char_witness'],'world_day':164,'acquired_day':164,'source':{'type':'author','note':'只是人物猜测'}})
        char=next(c for c in self.snapshot()['current_characters'] if c['id']=='char_linzhou')
        self.assertEqual(char['location'],'青石渡')

    def test_unknown_acquisition_date_is_not_assumed_known_in_historical_context(self):
        snap=self.snapshot()
        self.store.mutate(self.pid,self.bid,snap['branch']['head'],'fact',{'kind':'author','text':'白塔里的另一把钥匙。','known_by':['char_linzhou'],'world_day':100,'acquired_day':None,'source':{'type':'author','note':'获知时间还没有确认'}})
        context=self.store.context(self.pid,self.bid,'plan_next')
        self.assertNotIn('另一把钥匙',dump(context['character_knowledge']))

    def test_replacing_source_withdraws_projected_location(self):
        draft=self.draft('林舟在清晨抵达北岸。')
        with self.store.transaction() as db:
            row=self.store.one(db,'SELECT payload FROM drafts WHERE id=?',(draft['id'],))
            payload=json.loads(row['payload'])
            payload['changes']=[{'id':'change_location','text':'林舟抵达北岸。','kind':'world','entity_id':'char_linzhou','property':'location','value':'北岸','known_by':['char_linzhou'],'quote':'林舟在清晨抵达北岸'}]
            db.execute('UPDATE drafts SET payload=? WHERE id=?',(dump(payload),draft['id']))
        self.accept(draft,confirm_changes=['change_location'])
        self.assertEqual(next(c for c in self.snapshot()['current_characters'] if c['id']=='char_linzhou')['location'],'北岸')
        revision=self.draft('林舟仍留在客栈。',chapter_id=draft['chapter_id'])
        self.accept(revision,confirm_impact=True)
        self.assertEqual(next(c for c in self.snapshot()['current_characters'] if c['id']=='char_linzhou')['location'],'青石渡')

    def test_volume_budget_recomputes_total(self):
        snap=self.snapshot()
        volume=copy.deepcopy(snap['state']['volumes'][2])
        volume['target_chars']=300000
        self.store.mutate(self.pid,self.bid,snap['branch']['head'],'volume',volume)
        state=self.snapshot()['state']
        self.assertEqual(state['contract']['target_chars'],sum(v['target_chars'] for v in state['volumes']))
        self.assertEqual(state['contract']['target_chars'],3160000)

    def test_global_budget_allocation_has_no_rounding_loss(self):
        snap=self.snapshot()
        self.store.mutate(self.pid,self.bid,snap['branch']['head'],'contract',{'target_chars':3000001})
        state=self.snapshot()['state']
        self.assertEqual(sum(v['target_chars'] for v in state['volumes']),3000001)

    def test_count_policy_explicit_whitespace_matches_frontend(self):
        self.assertEqual(count_chars('甲\u0085乙\ufeff'),3)
        self.assertEqual(count_chars('甲\u001c乙\u3000'),2)

    def test_manuscript_generated_by_job_can_be_revised_without_duplicate_job_commit(self):
        self.create_run(mode='automatic')
        self.worker.tick()
        chapter=self.snapshot()['state']['chapters'][-1]
        draft=self.draft('林舟把那页纸放回了信封。',chapter['id'])
        self.assertNotIn('job_id',draft)
        self.accept(draft,confirm_impact=True)
        self.assertEqual(self.snapshot()['counts']['chapters'],4)
        self.assertEqual(len(self.store.history(self.pid,self.bid)),3)

    def test_run_idempotency_is_branch_scoped(self):
        self.create_run()
        child=self.store.fork(self.pid,self.bid,self.snapshot()['branch']['head'],'另一条路')['branch_id']
        with self.assertRaises(AppError) as e:
            self.worker.create_run(self.pid,child,{'idempotency_key':'test-run','expected_head':self.snapshot()['branch']['head'],'plan_id':'plan_next','engine':'demo','mode':'collaborative','max_chapters':1})
        self.assertEqual(e.exception.code,'IDEMPOTENCY_CONFLICT')

    def test_real_continuous_run_prepares_every_chapter_plan(self):
        self.configure_api()
        self.create_run(engine='api',mode='automatic',budget=100,max_chapters=2)
        output={'title':'向前一步','text':'林舟把窗关上，坐下来整理账目。','changes':[]}
        usage={'engine':'api','input_tokens':10,'output_tokens':10,'cost':0.1}
        with patch.object(self.provider,'generate',return_value=(output,usage)) as call:
            self.worker.tick()
            self.worker.tick()
            self.assertEqual(call.call_count,2)
        run=self.worker.list_runs(self.pid,self.bid)[0]
        self.assertEqual(run['jobs'][0]['status'],'completed')
        self.assertEqual(run['jobs'][1]['status'],'completed')
        self.assertEqual(self.provider.plan_next.call_count,2)
        self.assertEqual(self.snapshot()['counts']['chapters'],5)

    def test_initial_volume_budgets_match_requested_total(self):
        p=self.store.create_project({'title':'非整除预算','volume_count':12,'target_chars':3000001})
        state=self.store.snapshot(p['project_id'],p['branch_id'])['state']
        self.assertEqual(sum(v['target_chars'] for v in state['volumes']),3000001)

    def test_workspace_reset_is_empty_and_database_backup_restores_all_records(self):
        self.create_run()
        self.worker.tick()
        self.accept(self.draft())
        before=self.snapshot()
        before_dice=self.worker.list_runs(self.pid,self.bid)[0]['jobs'][0]['dice']
        result=self.store.reset_workspace()
        self.assertEqual(self.store.projects(),[])
        with self.store.connect() as db:
            for table in result['cleared_records']:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0],0,table)
        restored_root=self.root/'recovered-reset'
        (restored_root/'.data').mkdir(parents=True)
        (restored_root/'.data/novel.sqlite3').write_bytes(Path(result['backup_path']).read_bytes())
        restored=Store(restored_root)
        recovered=restored.snapshot(self.pid,self.bid)
        self.assertEqual(recovered['branch']['head'],before['branch']['head'])
        self.assertEqual(recovered['state'],before['state'])
        self.assertEqual(Worker(restored,Provider(restored_root)).list_runs(self.pid,self.bid)[0]['jobs'][0]['dice'],before_dice)
        self.assertGreater(result['cleared_records']['dice'],0)

    def test_workspace_reset_keeps_model_settings_and_archives_exports_and_receipts(self):
        self.configure_api()
        key_before=self.provider.path.read_bytes()
        source=self.root/'app.py'
        source.write_text('source must stay intact',encoding='utf-8')
        exported=Path(self.store.export(self.pid,self.bid,'txt')['path'])
        export_text=exported.read_bytes()
        receipt=self.root/'.data/import_test.json'
        receipt.write_text('{"test":true}',encoding='utf-8')
        result=self.store.reset_workspace()
        backup=Path(result['backup_directory'])
        self.assertEqual(self.provider.path.read_bytes(),key_before)
        self.assertEqual(source.read_text(encoding='utf-8'),'source must stay intact')
        self.assertEqual((backup/'exports'/exported.name).read_bytes(),export_text)
        self.assertEqual((backup/'import-receipts/import_test.json').read_text(encoding='utf-8'),'{"test":true}')
        self.assertTrue((self.root/'exports').is_dir())
        self.assertEqual(list((self.root/'exports').iterdir()),[])
        self.assertFalse(receipt.exists())

    def test_workspace_reset_refuses_to_remove_a_write_not_in_backup(self):
        fingerprint=self.store._workspace_fingerprint
        injected=[]
        def concurrent_write(db,tables):
            value=fingerprint(db,tables)
            filename=db.execute('PRAGMA database_list').fetchone()[2]
            if '.backups' in filename and not injected:
                injected.append(self.store.create_project({'title':'备份后的新写入'}))
            return value
        with patch.object(self.store,'_workspace_fingerprint',side_effect=concurrent_write):
            with self.assertRaises(AppError) as error:self.store.reset_workspace()
        self.assertEqual(error.exception.code,'WORKSPACE_CHANGED')
        self.assertEqual(len(self.store.projects()),2)
        self.assertEqual(self.snapshot()['counts']['chapters'],3)


if __name__=='__main__':unittest.main(verbosity=2)
