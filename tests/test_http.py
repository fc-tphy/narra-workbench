import json
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import base64
from unittest.mock import Mock, patch
from pathlib import Path

from novel_app.store import Store
from novel_app.provider import Provider
from novel_app.jobs import Worker
from novel_app.http import LocalServer, make_handler
from novel_app.samples import SampleService
from novel_app.ideas import IdeaService
from novel_app.plan_completion import PlanningService

ROOT=Path(__file__).resolve().parents[1]


class HTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp_root=ROOT/'.cache'/'tests'
        tmp_root.mkdir(parents=True,exist_ok=True)
        cls.tmp=tempfile.TemporaryDirectory(dir=tmp_root)
        cls.root=Path(cls.tmp.name)
        cls.store=Store(cls.root)
        # Copy to the isolated project; Windows needs no symlink privileges.
        shutil.copytree(ROOT/'web', cls.root/'web')
        cls.provider=Provider(cls.root)
        cls.worker=Worker(cls.store,cls.provider)
        cls.samples=SampleService(cls.store,cls.provider)
        cls.samples._submit=Mock()
        cls.ideas=IdeaService(cls.store,cls.provider)
        cls.planning=PlanningService(cls.store,cls.provider)
        cls.planning._submit=Mock()
        cls.server=LocalServer(('127.0.0.1',0),None)
        cls.server.RequestHandlerClass=make_handler(cls.store,cls.worker,cls.provider,cls.server.server_port,cls.ideas,cls.samples,cls.planning)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True)
        cls.thread.start()
        cls.url='http://127.0.0.1:'+str(cls.server.server_port)
        cls.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)
        cls.tmp.cleanup()

    def setUp(self):
        self.project=self.store.create_project({},demo=True)
        self.scope={'project_id':self.project['project_id'],'branch_id':self.project['branch_id']}

    def test_story_planning_preview_and_project_recycle_routes(self):
        head=self.store.snapshot(**self.scope)['branch']['head']
        status,data,_=self.request('/api/story-planning/preview',{**self.scope,'expected_head':head,'chapters_per_volume':2})
        self.assertEqual(status,200);self.assertTrue(data['stages']);self.assertNotIn('context',data)
        status,data,_=self.request('/api/projects/delete',{**self.scope,'title':'北境来信'})
        self.assertEqual(status,200);self.assertTrue(data['recoverable'])
        status,data,_=self.request('/api/projects/trash');self.assertEqual(status,200)
        self.assertTrue(any(p['project_id']==self.scope['project_id'] for p in data['projects']))
        status,_,_=self.request('/api/projects/restore',self.scope);self.assertEqual(status,200)
        self.assertTrue(self.store.snapshot(**self.scope))

    def test_planning_prompt_can_be_saved_independently_through_settings(self):
        status,before,_=self.request(self.query('/api/state'));self.assertEqual(status,200)
        self.assertTrue(before['planning_policy']['default_prompt']);self.assertFalse(before['planning_policy']['configured'])
        body={**self.scope,'expected_head':before['branch']['head'],'op':'planning_policy','data':{'prompt':'人物逐步登场。\n本卷先铺垫再兑现。','enabled':True}}
        status,result,_=self.request('/api/mutate',body);self.assertEqual(status,200)
        status,after,_=self.request(self.query('/api/state'));self.assertEqual(status,200)
        self.assertEqual(after['planning_policy']['prompt'],body['data']['prompt']);self.assertEqual(after['branch']['head'],result['head'])
        self.assertEqual(after['prose_policy'],before['prose_policy']);self.assertEqual(after['state']['chapters'],before['state']['chapters'])
        status,_,_=self.request('/api/mutate',{**body,'expected_head':result['head'],'data':{'enabled':'yes'}});self.assertEqual(status,400)
        status,_,_=self.request('/api/mutate',{**body,'data':{'prompt':'过期设置'}});self.assertEqual(status,409)

    def test_emotion_prompt_settings_are_separate_and_do_not_start_authoring(self):
        status,before,_=self.request(self.query('/api/state'));self.assertEqual(status,200)
        self.assertTrue(before['emotion_policy']['enabled']);self.assertFalse(before['emotion_policy']['configured'])
        self.assertIn('人物情感因果',before['emotion_policy']['default_prompt'])
        body={**self.scope,'expected_head':before['branch']['head'],'op':'emotion_policy','data':{'prompt':'允许有内容的心理描写。\n情绪影响选择。','enabled':True}}
        status,result,_=self.request('/api/mutate',body);self.assertEqual(status,200)
        status,after,_=self.request(self.query('/api/state'));self.assertEqual(status,200)
        self.assertEqual(after['emotion_policy']['prompt'],body['data']['prompt'])
        for key in ('prose_policy','planning_policy','drafts'):
            self.assertEqual(after[key],before[key])
        self.assertEqual(after['state']['chapters'],before['state']['chapters'])
        self.assertEqual(self.worker.list_runs(**self.scope),[])
        status,_,_=self.request('/api/mutate',{**body,'expected_head':result['head'],'data':{'enabled':'yes'}});self.assertEqual(status,400)
        status,_,_=self.request('/api/mutate',body);self.assertEqual(status,409)

    def test_language_review_memory_and_revision_settings_are_independent(self):
        for kind in ('language','review','memory','revision'):
            with self.subTest(kind=kind):
                status,before,_=self.request(self.query('/api/state'));self.assertEqual(status,200)
                policy=before[kind+'_policy']
                self.assertTrue(policy['enabled']);self.assertTrue(policy['default_prompt'])
                body={**self.scope,'expected_head':before['branch']['head'],'op':kind+'_policy',
                      'data':{'prompt':kind+' 专用要求\n保留换行。','enabled':True}}
                status,result,_=self.request('/api/mutate',body);self.assertEqual(status,200)
                status,after,_=self.request(self.query('/api/state'));self.assertEqual(status,200)
                self.assertEqual(after[kind+'_policy']['prompt'],body['data']['prompt'])
                self.assertEqual(after['branch']['head'],result['head'])
                self.assertEqual(after['state']['chapters'],before['state']['chapters'])
                for other in ('prose','emotion','planning','language','review','memory','revision'):
                    if other!=kind:self.assertEqual(before[other+'_policy'],after[other+'_policy'])
                self.assertEqual(self.worker.list_runs(**self.scope),[])
                status,_,_=self.request('/api/mutate',{**body,'expected_head':result['head'],'data':{'enabled':'yes'}})
                self.assertEqual(status,400)
                status,_,_=self.request('/api/mutate',body);self.assertEqual(status,409)

    def test_legacy_planning_scope_can_be_reduced_without_model_or_manuscript_changes(self):
        from story_scope_fixtures import legacy_job
        task_id, payload = legacy_job(self.store, **{'pid': self.scope['project_id'], 'bid': self.scope['branch_id']})
        body = {**self.scope, 'id': task_id, 'action': 'outline'}
        with patch.object(self.provider, 'complete_planning', side_effect=AssertionError('No model call')):
            status, result, _ = self.request('/api/story-planning/control', body)
        self.assertEqual(status, 200); self.assertEqual(result['status'], 'completed')
        status, detail, _ = self.request(self.query('/api/story-planning', {'id': task_id}))
        self.assertEqual(status, 200); self.assertEqual(detail['step'], 1)
        self.assertEqual(detail['attempts'], payload['attempts']); self.assertNotIn('scope_history', detail)
        self.assertEqual(self.store.snapshot(**self.scope)['branch']['head'], payload['base_head'])
        other = self.store.create_project({'title': '别的作品'})
        status, _, _ = self.request('/api/story-planning/control', {**body, 'project_id': other['project_id'], 'branch_id': other['branch_id']})
        self.assertEqual(status, 404)
        running, _ = legacy_job(self.store, self.scope['project_id'], self.scope['branch_id'], status='running')
        status, _, _ = self.request('/api/story-planning/control', {**body, 'id': running})
        self.assertEqual(status, 409)

    def test_story_task_summary_and_detail_are_read_only_and_scoped(self):
        from novel_app.story_workspace import StoryWorkspaceService
        service=StoryWorkspaceService(self.store,self.provider)
        service.submit=Mock()
        head=self.store.snapshot(**self.scope)['branch']['head']
        with patch.object(self.provider,'require_tasks'),patch.object(self.provider,'route_snapshot',return_value={}):
            job=service.start(self.scope['project_id'],self.scope['branch_id'],{'expected_head':head,'idempotency_key':'task-entry','budget':1})
        query=urllib.parse.urlencode(self.scope)
        status,data,_=self.request('/api/story-planning?'+query+'&compact=1');self.assertEqual(status,200)
        row=next(j for j in data['jobs'] if j['id']==job['id'])
        self.assertIn('stage_count',row);self.assertNotIn('stages',row);self.assertNotIn('working_state',row)
        status,detail,_=self.request('/api/story-planning?'+query+'&id='+job['id'])
        self.assertEqual(status,200);self.assertTrue(detail['stages']);self.assertNotIn('context',detail)
        other=self.store.create_project({},demo=True)
        status,_,_=self.request('/api/story-planning?'+urllib.parse.urlencode({'project_id':other['project_id'],'branch_id':other['branch_id'],'id':job['id']}))
        self.assertEqual(status,404);self.assertEqual(self.store.snapshot(**self.scope)['branch']['head'],head)
        service.control(self.scope['project_id'],self.scope['branch_id'],job['id'],'cancel',{})

    def test_task_center_lists_and_increases_a_live_budget_without_starting_work(self):
        from novel_app.story_workspace import StoryWorkspaceService
        service=StoryWorkspaceService(self.store,self.provider);service.submit=Mock()
        head=self.store.snapshot(**self.scope)['branch']['head']
        with patch.object(self.provider,'require_tasks'),patch.object(self.provider,'route_snapshot',return_value={}):
            job=service.start(self.scope['project_id'],self.scope['branch_id'],{'expected_head':head,'idempotency_key':'budget-center','budget':1})
        status,data,_=self.request(self.query('/api/tasks'));self.assertEqual(status,200)
        summary=next(t for t in data['tasks'] if t['id']==job['id'])
        self.assertEqual(summary['kind'],'story');self.assertEqual(summary['budget']['limit'],1)
        body={**self.scope,'kind':'story','id':job['id'],'budget':3}
        status,data,_=self.request('/api/tasks/budget',body)
        self.assertEqual(status,200);self.assertEqual(data['budget']['limit'],3);self.assertEqual(data['status'],'running')
        status,_,_=self.request('/api/tasks/budget',{**body,'budget':2});self.assertEqual(status,409)
        other=self.store.create_project({},demo=True)
        status,_,_=self.request('/api/tasks/budget',{**body,'project_id':other['project_id'],'branch_id':other['branch_id']});self.assertEqual(status,404)
        status,data,_=self.request(self.query('/api/tasks',{'kind':'story','id':job['id']}))
        self.assertEqual(status,200);self.assertNotIn('context',data);self.assertNotIn('model_routes',data)
        self.assertEqual(self.store.snapshot(**self.scope)['branch']['head'],head);service.submit.assert_called_once()
        service.control(self.scope['project_id'],self.scope['branch_id'],job['id'],'cancel',{})

    def test_task_deletion_route_guards_running_and_cross_scope_then_preserves_costs(self):
        from novel_app.story_workspace import StoryWorkspaceService
        service=StoryWorkspaceService(self.store,self.provider);service.submit=Mock()
        before=self.store.snapshot(**self.scope)
        with patch.object(self.provider,'require_tasks'),patch.object(self.provider,'route_snapshot',return_value={}):
            job=service.start(self.scope['project_id'],self.scope['branch_id'],{'expected_head':before['branch']['head'],'idempotency_key':'delete-center','budget':1})
        body={**self.scope,'kind':'story','id':job['id']}
        status,data,_=self.request('/api/tasks/delete',body)
        self.assertEqual(status,409);self.assertEqual(data['error']['code'],'TASK_BUSY')
        other=self.store.create_project({},demo=True)
        status,_,_=self.request('/api/tasks/delete',{**body,'project_id':other['project_id'],'branch_id':other['branch_id']})
        self.assertEqual(status,404)
        service.control(self.scope['project_id'],self.scope['branch_id'],job['id'],'cancel',{})
        _,before_tasks,_=self.request(self.query('/api/tasks'))
        status,data,_=self.request('/api/tasks/delete',body)
        self.assertEqual(status,200);self.assertTrue(data['usage_preserved'])
        status,after_tasks,_=self.request(self.query('/api/tasks'))
        self.assertEqual(after_tasks['totals'],before_tasks['totals']);self.assertNotIn(job['id'],[t['id'] for t in after_tasks['tasks']])
        status,_,_=self.request(self.query('/api/tasks',{'kind':'story','id':job['id']}));self.assertEqual(status,404)
        status,_,_=self.request('/api/tasks/resume',body);self.assertEqual(status,404)
        self.assertEqual(self.store.snapshot(**self.scope)['branch']['head'],before['branch']['head'])
        service.submit.assert_called_once()

    def test_online_title_search_is_read_only_and_import_queues_full_learning(self):
        with patch('novel_app.online_books.search_books',return_value={'results':[],'warnings':[]}):
            status,data,_=self.request('/api/books/search?title=test')
        self.assertEqual(status,200);self.assertEqual(data['results'],[])
        status,data,_=self.request('/api/samples/import-book',{**self.scope,'book':{'source':'gutenberg','book_id':11},'analyze':False,'category':'language','budget':1})
        self.assertEqual(status,202);self.assertEqual(data['status'],'processing')
        sample=self.samples.list(**self.scope)[0]
        self.assertEqual(sample['analysis_mode'],'full')

    def test_web_novel_preview_import_pause_and_resume_routes(self):
        book={'source':'web','kind':'chapters','url':'https://serial.example/book/','title':'山门','chapters':[{'title':'第一章','url':'https://serial.example/book/1'}]}
        with patch('novel_app.web_novels.inspect_book',return_value=book):
            status,data,_=self.request('/api/books/inspect',{**self.scope,'url':book['url'],'catalog_pages':5})
        self.assertEqual(status,200);self.assertEqual(data['chapters'],book['chapters'])
        status,data,_=self.request('/api/samples/import-book',{**self.scope,'book':book,'analyze':False,'apply':False})
        self.assertEqual(status,202);sample_id=data['id']
        status,data,_=self.request('/api/samples/pause-download',{**self.scope,'id':sample_id});self.assertEqual(status,200)
        status,data,_=self.request('/api/samples/resume-download',{**self.scope,'id':sample_id});self.assertEqual(status,202)
        status,_,_=self.request('/api/samples/resume-download',{**self.scope,'branch_id':'wrong','id':sample_id});self.assertEqual(status,404)

    def test_web_novel_private_url_rejected_before_queue(self):
        status,data,_=self.request('/api/samples/import-book',{**self.scope,'book':{'source':'web','kind':'file','format':'txt','url':'http://127.0.0.1/private'},'analyze':False})
        self.assertEqual(status,400);self.assertEqual(data['error']['code'],'INVALID_BOOK_SOURCE')

    def test_planning_preview_history_and_single_field_routes_are_scoped(self):
        import urllib.parse
        snap=self.store.snapshot(**self.scope);head=snap['branch']['head'];volume=snap['state']['volumes'][0]['id']
        query=urllib.parse.urlencode({**self.scope,'scope':'volume','target_id':volume,'expected_head':head})
        status,preview,_=self.request('/api/planning/preview?'+query)
        self.assertEqual(status,200);self.assertTrue(preview['targets'])
        self.provider.save({'base_url':'https://example.invalid/v1','model':'test','api_key':'fake','input_price':1,'output_price':2,'max_output_tokens':1000})
        body={**self.scope,'scope':'volume','target_id':volume,'field':'ending','form':{'summary':'修仙主线'},'expected_head':head,'auto_apply':False,'budget':10,'idempotency_key':'field-'+self.scope['project_id']}
        status,field,_=self.request('/api/planning/preview',body);self.assertEqual(status,200);self.assertEqual(len(field['targets']),1)
        status,task,_=self.request('/api/planning/completions',body);self.assertEqual(status,202)
        status,listing,_=self.request('/api/planning/completions?'+urllib.parse.urlencode(self.scope));self.assertEqual(status,200);self.assertEqual(listing['jobs'][0]['id'],task['id'])
        status,_,_=self.request('/api/planning/completions?'+urllib.parse.urlencode({**self.scope,'id':task['id'],'branch_id':'foreign'}));self.assertEqual(status,404)
        status,_,_=self.request('/api/planning/completions/apply',{**self.scope,'id':task['id'],'expected_head':head});self.assertEqual(status,400)

    def test_undo_ai_endpoint_rejects_missing_history_without_changing_text(self):
        draft=self.store.create_draft(**self.scope,data={'title':'试写','text':'保留原文。'})
        status,body,_=self.request('/api/draft/undo-ai',{**self.scope,'id':draft['id'],'version':draft['version'],'expected_head':draft['base_commit']})
        self.assertEqual(status,409);self.assertEqual(body['error']['code'],'NO_EDIT_HISTORY')
        self.assertEqual(self.store.draft(**self.scope,draft_id=draft['id'])['text'],'保留原文。')

    def request(self,path,body=None,headers=None,raw=None):
        headers=dict(headers or {})
        if body is not None or raw is not None:
            headers.setdefault('Content-Type','application/json')
            payload=raw if raw is not None else json.dumps(body,ensure_ascii=False).encode()
        else:payload=None
        req=urllib.request.Request(self.url+path,data=payload,headers=headers)
        try:res=self.opener.open(req,timeout=5)
        except urllib.error.HTTPError as e:res=e
        data=res.read()
        is_json='application/json' in res.headers.get('Content-Type','')
        return res.status,json.loads(data) if is_json else data,res.headers

    def query(self,path,extra=None):
        import urllib.parse
        return path+'?'+urllib.parse.urlencode({**self.scope,**(extra or {})})

    def test_health_and_no_external_cors(self):
        status,data,headers=self.request('/api/health')
        self.assertEqual(status,200)
        self.assertEqual(data['status'],'ok')
        self.assertNotIn('Access-Control-Allow-Origin',headers)

    def test_model_management_crud_routes_and_secret_privacy(self):
        before = self.provider.path.read_bytes() if self.provider.path.exists() else None
        try:
            status, original, _ = self.request('/api/models'); self.assertEqual(status, 200)
            status, saved, _ = self.request('/api/models', {'action': 'save_profile', 'expected_revision': original['revision'], 'profile': {
                'name': '单独审核', 'base_url': 'https://review.example.invalid/v1', 'model': 'review-model', 'api_key': 'private-fixture-key', 'input_price': 1, 'output_price': 2, 'max_output_tokens': 200000}})
            self.assertEqual(status, 200); pid = saved['saved_profile_id']
            self.assertNotIn('private-fixture-key', json.dumps(saved)); self.assertNotIn('api_key', json.dumps(saved))
            status, assigned, _ = self.request('/api/models', {'action': 'set_routes', 'expected_revision': saved['revision'], 'routes': {'model_review': pid}})
            self.assertEqual(status, 200); self.assertEqual(assigned['tasks']['model_review']['model'], 'review-model')
            self.assertEqual(assigned['tasks']['writing']['profile_id'], original['default_profile_id'])
            status, _, _ = self.request('/api/models', {'action': 'set_routes', 'expected_revision': saved['revision'], 'routes': {}})
            self.assertEqual(status, 409)
            status, deleted, _ = self.request('/api/models', {'action': 'delete_profile', 'id': pid, 'replacement_id': original['default_profile_id']})
            self.assertEqual(status, 200); self.assertEqual(deleted['tasks']['model_review']['profile_id'], original['default_profile_id'])
        finally:
            if before is None: self.provider.path.unlink(missing_ok=True)
            else: self.provider.path.write_bytes(before)

    def test_model_routes_reject_invalid_types_without_internal_error(self):
        status, original, _ = self.request('/api/models'); self.assertEqual(status, 200)
        for fields in ({'routes': {'writing': []}}, {'routes': {'wrong-task': 'default'}}, {'default_profile_id': {}}, {'routes': None}):
            status, body, _ = self.request('/api/models', {'action': 'set_routes', **fields})
            self.assertEqual(status, 400); self.assertEqual(body['error']['code'], 'INVALID_MODEL_ROUTE')
        self.assertEqual(self.request('/api/models')[1], original)

    def test_automatic_memory_and_planning_preview_are_available_without_model_calls(self):
        status,snapshot,_=self.request(self.query('/api/state'))
        self.assertEqual(status,200);self.assertEqual(snapshot['memory_status']['chapters'],3)
        self.assertTrue(snapshot['automatic_memories'])
        status,context,_=self.request(self.query('/api/context',{'plan_id':'plan_next'}))
        self.assertEqual(status,200);self.assertEqual(context['story_planning']['current_unit']['id'],'unit_north')
        self.assertIn('memory_retrieval',context)
        status,search,_=self.request(self.query('/api/search',{'q':'四十七石'}))
        self.assertEqual(status,200);self.assertTrue(any(r.get('automatic') for r in search['results']))

    def test_unknown_planning_preview_does_not_silently_use_a_different_plan(self):
        status,data,_=self.request(self.query('/api/context',{'plan_id':'another-project-plan'}))
        self.assertEqual(status,404);self.assertEqual(data['error']['code'],'INVALID_PLAN')

    def test_manual_publication_http_needs_no_review_or_model_task(self):
        project=self.store.create_project({'title':'独立保存','chapter_target':3000})
        scope={'project_id':project['project_id'],'branch_id':project['branch_id']}
        d=self.store.create_draft(scope['project_id'],scope['branch_id'],{'title':'第一章','text':'未经模型审核的原文。'})
        body={**scope,'id':d['id'],'version':d['version'],'expected_head':d['base_commit']}
        status,result,_=self.request('/api/draft/publish',body)
        self.assertEqual(status,200);self.assertEqual(result['save_info']['review_status'],'not_reviewed')
        rev=self.store.revision(scope['project_id'],scope['branch_id'],result['revision_id']);self.assertEqual(rev['text'],d['text'])
        self.assertEqual(self.worker.list_runs(scope['project_id'],scope['branch_id']),[])
        status,again,_=self.request('/api/draft/publish',body);self.assertEqual(status,200);self.assertTrue(again['already_accepted'])

    def test_manual_publication_cannot_bypass_proposal_adoption(self):
        source,proposal=self.make_rewrite_proposal()
        status,data,_=self.request('/api/draft/publish',{**self.scope,'id':proposal['id'],'version':proposal['version'],'expected_head':proposal['base_commit']})
        self.assertEqual(status,409);self.assertEqual(data['error']['code'],'DRAFT_CLOSED')
        original=self.store.draft(self.scope['project_id'],self.scope['branch_id'],source['id']);self.assertEqual(original['text'],source['text'])

    def make_rewrite_proposal(self):
        pid,bid=self.scope['project_id'],self.scope['branch_id']
        source=self.store.create_draft(pid,bid,{'title':'第一章 灯下','text':'她把灯放在桌上。'})
        run=self.worker.create_run(pid,bid,{'idempotency_key':'proposal-'+source['id'],'expected_head':source['base_commit'],'engine':'demo','operation':'rewrite','draft_id':source['id']})
        job=next(r for r in self.worker.list_runs(pid,bid) if r['id']==run['run_id'])['jobs'][0]
        proposal=self.store.create_rewrite_proposal(pid,bid,source['id'],job['id'])
        proposal=self.store.save_generated_output(pid,bid,proposal['id'],{'title':source['title'],'text':'她把灯放上桌，收好火折子。','changes':[]},proposal['version'],job['id'])
        self.worker.event(job['id'],'awaiting_accept','候选待确认。')
        return source,proposal

    def test_rewrite_proposal_preview_and_explicit_apply_http(self):
        source,proposal=self.make_rewrite_proposal()
        status,data,_=self.request(self.query('/api/rewrite-proposal',{'id':proposal['id']}))
        self.assertEqual(status,200);self.assertTrue(data['can_apply']);self.assertEqual(data['source']['text'],source['text'])
        _,snapshot,_=self.request(self.query('/api/state'));self.assertEqual(len(snapshot['drafts']),1)
        status,updated,_=self.request('/api/rewrite-proposal/apply',{**self.scope,'id':proposal['id'],'source_version':source['version'],'proposal_version':proposal['version'],'expected_head':source['base_commit']})
        self.assertEqual(status,200);self.assertEqual(updated['text'],proposal['text']);self.assertEqual(updated['rewrite_history'][-1]['text'],source['text'])
        self.assertEqual(updated['status'],'draft');self.assertEqual(updated['rewrite_proposals'],[])

    def test_rewrite_proposal_rejects_wrong_scope_and_stale_original_then_can_discard(self):
        source,proposal=self.make_rewrite_proposal();other=self.store.create_project({'title':'另一作品'})
        import urllib.parse
        status,_,_=self.request('/api/rewrite-proposal?'+urllib.parse.urlencode({**other,'id':proposal['id']}));self.assertEqual(status,404)
        self.store.update_draft(self.scope['project_id'],self.scope['branch_id'],source['id'],{'version':source['version'],'text':'作者刚改的原稿。'})
        status,data,_=self.request('/api/rewrite-proposal/apply',{**self.scope,'id':proposal['id'],'source_version':source['version'],'proposal_version':proposal['version'],'expected_head':source['base_commit']})
        self.assertEqual(status,409);self.assertEqual(data['error']['code'],'STALE_REWRITE_SOURCE')
        status,kept,_=self.request('/api/rewrite-proposal/discard',{**self.scope,'id':proposal['id'],'proposal_version':proposal['version']})
        self.assertEqual(status,200);self.assertEqual(kept['text'],'作者刚改的原稿。')

    def test_editable_prose_prompt_round_trip_is_project_scoped(self):
        pid,bid=self.scope['project_id'],self.scope['branch_id'];before=self.store.snapshot(pid,bid)
        status,data,_=self.request(self.query('/api/state'));self.assertEqual(status,200);self.assertTrue(data['prose_policy']['default_prompt']);self.assertFalse(data['prose_policy']['configured'])
        prompt='只用具体的物件和动作呈现场景。\n对白保留人物自己的习惯。'
        status,_,_=self.request('/api/mutate',{**self.scope,'op':'prose_policy','expected_head':before['branch']['head'],'data':{'prompt':prompt,'enabled':True}});self.assertEqual(status,200)
        _,saved,_=self.request(self.query('/api/state'));self.assertEqual(saved['prose_policy']['prompt'],prompt);self.assertEqual(saved['state']['contract']['anti_ai_prompt'],prompt)
        self.assertEqual(saved['state']['chapters'],before['state']['chapters'])
        status,_,_=self.request('/api/mutate',{**self.scope,'op':'prose_policy','expected_head':saved['branch']['head'],'data':{'prompt':'','enabled':False}});self.assertEqual(status,200)
        _,disabled,_=self.request(self.query('/api/state'));self.assertEqual(disabled['prose_policy']['prompt'],'');self.assertFalse(disabled['prose_policy']['enabled'])
        other=self.store.create_project({'title':'另一部作品'});self.assertNotEqual(self.store.snapshot(other['project_id'],other['branch_id'])['prose_policy']['prompt'],prompt)

    def test_review_records_update_without_a_formal_head_change(self):
        from novel_app.provider import REVIEW_VERSION
        pid,bid=self.scope['project_id'],self.scope['branch_id'];before=self.store.snapshot(pid,bid)
        draft=self.store.create_draft(pid,bid,{'plan_id':'plan_next','text':'她把一天的药装进纸包，放在门边。'})
        _,early,_=self.request(self.query('/api/state'))
        self.assertIsNone(next(d for d in early['drafts'] if d['id']==draft['id'])['review'])
        output={'passed':False,'summary':'需要核对用药剂量。','layers':{key:{'passed':key!='continuity','summary':'本层已检查。'} for key in ('language','narrative','continuity')},'issues':[{'severity':'must_fix','category':'logic','quote':'一天的药','explanation':'前后剂量需要核对。'}],'changes':[]}
        saved=self.store.save_model_review(pid,bid,draft['id'],output,draft['version'],before['branch']['head'],'mock-model',REVIEW_VERSION)
        _,latest,_=self.request(self.query('/api/state'));entry=next(d for d in latest['drafts'] if d['id']==draft['id'])
        self.assertEqual(latest['branch']['head'],before['branch']['head']);self.assertGreater(entry['version'],draft['version'])
        self.assertEqual(entry['review']['model_summary'],'需要核对用药剂量。');self.assertEqual(len(entry['review']['issues']),1)
        self.assertEqual([l['id'] for l in entry['review']['layers']],['language','narrative','continuity']);self.assertTrue(entry['review']['layers'][0]['passed']);self.assertFalse(entry['review']['layers'][2]['passed'])
        self.assertFalse(entry['is_processing']);self.assertTrue(entry['has_unpublished_changes'])
        _,detail,_=self.request(self.query('/api/draft',{'id':draft['id']}));self.assertEqual(detail['review'],saved['review'])

    def test_review_retry_setting_round_trip_and_validation(self):
        try:
            for value in (0,7):
                status,data,_=self.request('/api/provider',{'review_retry_limit':value});self.assertEqual(status,200);self.assertEqual(data['review_retry_limit'],value)
            status,data,_=self.request('/api/provider',{'review_retry_limit':-1});self.assertEqual(status,400);self.assertEqual(data['error']['code'],'INVALID_REVIEW_RETRY_LIMIT')
            _,data,_=self.request('/api/provider');self.assertEqual(data['review_retry_limit'],7)
        finally:self.provider.save({'review_retry_limit':2})

    def test_plan_draft_creation_reuses_content_and_reports_unpublished_state(self):
        snap=self.store.snapshot(self.scope['project_id'],self.scope['branch_id']);plan=snap['state']['plans'][0]
        body={**self.scope,'plan_id':plan['id'],'expected_head':snap['branch']['head']}
        status,first,_=self.request('/api/drafts',body);self.assertEqual(status,200)
        self.request('/api/draft/save',{**self.scope,'id':first['id'],'version':first['version'],'text':'保留这份已写的草稿。'})
        status,reopened,_=self.request('/api/drafts',body);self.assertEqual(status,200);self.assertEqual(first['id'],reopened['id']);self.assertEqual(reopened['text'],'保留这份已写的草稿。')
        self.assertTrue(reopened['has_unpublished_changes']);self.assertTrue(reopened['reused'])

    def test_candidate_revision_route_keeps_one_logical_chapter(self):
        from novel_app.logic import uid,dump
        pid,bid=self.scope['project_id'],self.scope['branch_id'];snap=self.store.snapshot(pid,bid)
        d=self.store.create_draft(pid,bid,{'plan_id':snap['state']['plans'][0]['id'],'expected_head':snap['branch']['head'],'text':'第一份稿件。'})
        with self.store.transaction() as db:
            row=dict(self.store.one(db,'SELECT * FROM drafts WHERE id=?',(d['id'],)));payload=json.loads(row['payload']);new=uid('draft');payload.update(id=new,chapter_id=uid('chapter'),text='保留另一份候选稿。');row.update(id=new,payload=dump(payload))
            db.execute('INSERT INTO drafts VALUES(?,?,?,?,?,?,?,?,?)',tuple(row[k] for k in ('id','project_id','branch_id','base_commit','payload','version','status','created_at','updated_at')))
        reviewed=self.store.review_draft(pid,bid,d['id']);saved=self.store.accept_draft(pid,bid,d['id'],{'expected_head':reviewed['base_commit'],'version':reviewed['version']})
        status,revised,_=self.request('/api/draft/revise-candidate',{**self.scope,'id':new,'version':row['version'],'expected_head':saved['head']})
        self.assertEqual(status,200);self.assertEqual(revised['text'],'保留另一份候选稿。');self.assertEqual(revised['chapter_id'],d['chapter_id']);self.assertTrue(revised['has_unpublished_changes']);self.assertIsNone(revised['model_review'])

    def test_workspace_activity_route_has_actual_chapter_and_safe_summary(self):
        snap=self.store.snapshot(self.scope['project_id'],self.scope['branch_id'])
        status,created,_=self.request('/api/runs',{**self.scope,'idempotency_key':'workspace-activity','expected_head':snap['branch']['head'],'engine':'demo','mode':'automatic','max_chapters':7})
        self.assertEqual(status,202)
        status,data,_=self.request(self.query('/api/runs/activity'))
        self.assertEqual(status,200);self.assertEqual(data['project_id'],self.scope['project_id'])
        run=next(r for r in data['runs'] if r['id']==created['run_id'])
        self.assertEqual(run['current_job']['seq'],1)
        self.assertEqual(run['current_job']['chapter']['seq'],max(c['seq'] for c in snap['state']['chapters'])+1)
        self.assertEqual(run['progress']['requested_new_chapters'],7)
        self.assertNotIn('text',run['current_job']['chapter'])
        self.assertNotIn('payload',run['current_job'])

    def test_sequential_run_routes_large_goal_delete_and_compact_usage(self):
        snap=self.store.snapshot(self.scope['project_id'],self.scope['branch_id'])
        status,created,_=self.request('/api/runs',{**self.scope,'idempotency_key':'large-batch','expected_head':snap['branch']['head'],'max_chapters':27,'engine':'demo','mode':'automatic','auto_plan':True,'writing_scope':'chapters','volume_id':snap['state']['plans'][0]['volume_id']})
        self.assertEqual(status,202)
        status,listed,_=self.request(self.query('/api/runs'))
        self.assertEqual(status,200)
        run=next(r for r in listed['runs'] if r['id']==created['run_id'])
        self.assertEqual(run['payload']['max_chapters'],27);self.assertEqual(len(run['jobs']),1)
        self.assertIn('totals',listed)
        status,deleted,_=self.request('/api/runs/delete',{**self.scope,'run_id':created['run_id']})
        self.assertEqual(status,409);self.assertEqual(deleted['error']['code'],'TASK_BUSY')
        self.request('/api/runs/control',{**self.scope,'run_id':created['run_id'],'action':'pause'})
        status,deleted,_=self.request('/api/runs/delete',{**self.scope,'run_id':created['run_id']})
        self.assertEqual(status,200);self.assertTrue(deleted['chapters_preserved'])
        _,listed,_=self.request(self.query('/api/runs'))
        self.assertNotIn(created['run_id'],[r['id'] for r in listed['runs']])
        self.assertEqual(self.store.snapshot(self.scope['project_id'],self.scope['branch_id'])['state']['chapters'],snap['state']['chapters'])

    def test_volume_run_and_resume_options_survive_http(self):
        snap=self.store.snapshot(self.scope['project_id'],self.scope['branch_id'])
        status,created,_=self.request('/api/runs',{**self.scope,'idempotency_key':'volume-goal','expected_head':snap['branch']['head'],'engine':'demo','mode':'collaborative','auto_plan':False,'writing_scope':'volume','volume_id':snap['state']['volumes'][0]['id'],'volume_target_chars':500000})
        self.assertEqual(status,202)
        self.request('/api/runs/control',{**self.scope,'run_id':created['run_id'],'action':'pause'})
        status,_,_=self.request('/api/runs/control',{**self.scope,'run_id':created['run_id'],'action':'resume','mode':'automatic','auto_plan':True})
        self.assertEqual(status,200)
        _,listed,_=self.request(self.query('/api/runs'))
        run=next(r for r in listed['runs'] if r['id']==created['run_id'])
        self.assertIsNone(run['payload']['max_chapters']);self.assertEqual(run['payload']['volume_target_chars'],500000)
        self.assertEqual(run['payload']['mode'],'automatic');self.assertTrue(run['payload']['auto_plan'])
        self.request('/api/runs/control',{**self.scope,'run_id':created['run_id'],'action':'cancel'})
        self.request('/api/runs/delete',{**self.scope,'run_id':created['run_id']})

    def test_provider_token_settings_round_trip_above_old_ceiling(self):
        values={'max_output_tokens':262144,'writing_max_output_tokens':400000,'rewriting_max_output_tokens':300000,'review_max_output_tokens':150000,'idea_max_output_tokens':200000,'field_max_output_tokens':12000,'analysis_max_output_tokens':90000}
        try:
            status,public,_=self.request('/api/provider',values)
            self.assertEqual(status,200)
            for key,value in values.items():self.assertEqual(public[key],value)
            self.assertNotIn('api_key',public)
            status,saved,_=self.request('/api/provider')
            self.assertEqual(status,200)
            for key,value in values.items():self.assertEqual(saved[key],value)
        finally:
            self.provider.save({'max_output_tokens':6000,**{key:None for key in values if key!='max_output_tokens'}})

    def test_chapter_delete_restore_routes(self):
        snap=self.store.snapshot(self.scope['project_id'],self.scope['branch_id'])
        chapter=snap['state']['chapters'][0]
        status,result,_=self.request('/api/chapter/delete',{**self.scope,'chapter_id':chapter['id'],'expected_head':snap['branch']['head']})
        self.assertEqual(status,200)
        status,trash,_=self.request(self.query('/api/trash'))
        self.assertEqual(len(trash['items']),1)
        status,_,_=self.request('/api/trash/restore',{**self.scope,'id':result['id'],'kind':'chapter','expected_head':result['head']})
        self.assertEqual(status,200)
        self.assertEqual(self.store.snapshot(self.scope['project_id'],self.scope['branch_id'])['counts']['chapters'],3)

    def test_draft_delete_route_and_scope(self):
        d=self.store.create_draft(self.scope['project_id'],self.scope['branch_id'],{})
        status,_,_=self.request('/api/draft/delete',{**self.scope,'id':d['id'],'version':d['version']})
        self.assertEqual(status,200)
        status,result,_=self.request(self.query('/api/trash'))
        self.assertEqual(result['items'][0]['kind'],'draft')

    def test_sample_upload_parse_and_listing_routes(self):
        status,sample,_=self.request('/api/samples/upload',{**self.scope,'name':'样本.txt','content_base64':base64.b64encode('她收好信，走向码头。'.encode()).decode(),'category':'narrative','analyze':False})
        self.assertEqual(status,202)
        self.samples._process(self.scope['project_id'],sample['id'],False)
        status,result,_=self.request(self.query('/api/samples'))
        self.assertEqual(status,200)
        self.assertEqual(result['samples'][0]['category'],'narrative')
        self.assertEqual(result['samples'][0]['status'],'uploaded')

    def test_sample_invalid_category_and_cross_project_are_rejected(self):
        status,result,_=self.request('/api/samples/upload',{**self.scope,'name':'a.txt','category':'bad','content_base64':'eA=='})
        self.assertEqual(status,400)
        self.assertEqual(result['error']['code'],'INVALID_CATEGORY')
        status,_,_=self.request('/api/samples/apply',{**self.scope,'id':'foreign-sample','enabled':True})
        self.assertEqual(status,404)

    def test_ai_title_route_works_without_project_scope(self):
        self.provider.save({'base_url':'https://example.invalid/v1','model':'test','api_key':'fake','input_price':1,'output_price':1})
        with patch.object(self.ideas,'_run',return_value=None):
            status,result,_=self.request('/api/ideas',{'field':'title','preferences':{'genre':'科幻'},'budget':1,'idempotency_key':'http-idea'})
        self.assertEqual(status,202)
        with patch.object(self.provider,'ideate',return_value=({'title':'雨港'}, {'cost':.001})):
            self.ideas._run(result['id'])
        status,idea,_=self.request('/api/ideas?id='+result['id'])
        self.assertEqual(status,200)
        self.assertEqual(idea['output']['title'],'雨港')

    def test_theme_and_conflict_routes_preserve_target_and_reader(self):
        self.provider.save({'base_url':'https://example.invalid/v1','model':'test','api_key':'fake','input_price':1,'output_price':1})
        for field in ('theme','conflict'):
            with self.subTest(field=field):
                with patch.object(self.ideas,'_run',return_value=None):
                    status,result,_=self.request('/api/ideas',{'field':field,'preferences':{'audience':'修仙小说读者','title':'担山'},'budget':1,'idempotency_key':'http-'+field})
                self.assertEqual(status,202)
                with patch.object(self.provider,'ideate',return_value=({field:'修士争取修行资格'},{'cost':.001})):
                    self.ideas._run(result['id'])
                status,idea,_=self.request('/api/ideas?id='+result['id'])
                self.assertEqual(status,200);self.assertEqual(idea['field'],field)
                self.assertEqual(idea['preferences']['audience'],'修仙小说读者')
                self.assertEqual(list(idea['output']),[field])

    def test_missing_idea_target_is_rejected(self):
        status,result,_=self.request('/api/ideas',{'preferences':{},'budget':1,'idempotency_key':'no-target'})
        self.assertEqual(status,400);self.assertEqual(result['error']['code'],'INVALID_FIELD')

    def test_frontend_assets_are_served_with_correct_mime_and_csp(self):
        for path,mime in [('/','text/html'),('/app.js','text/javascript'),('/models.js','text/javascript'),('/styles.css','text/css'),('/favicon.svg','image/svg+xml')]:
            status,data,headers=self.request(path)
            self.assertEqual(status,200,path)
            self.assertIn(mime,headers['Content-Type'])
            self.assertIn("connect-src 'self'",headers['Content-Security-Policy'])
            self.assertGreater(len(data),30)

    def test_private_data_and_traversal_are_not_served(self):
        for path in ['/../.data/novel.sqlite3','/%2e%2e/.data/provider.json','/.data/novel.sqlite3','/exports/%2e%2e/.data/novel.sqlite3']:
            status,_,_=self.request(path)
            self.assertIn(status,(403,404),path)

    def test_cross_origin_mutation_is_rejected(self):
        status,data,_=self.request('/api/projects',{'title':'恶意来源'},headers={'Origin':'https://elsewhere.invalid'})
        self.assertEqual(status,403)
        self.assertEqual(data['error']['code'],'INVALID_ORIGIN')

    def test_unexpected_host_is_rejected(self):
        status,data,_=self.request('/api/health',headers={'Host':'unexpected.invalid'})
        self.assertEqual(status,403)
        self.assertEqual(data['error']['code'],'INVALID_HOST')

    def test_non_finite_json_is_rejected(self):
        status,data,_=self.request('/api/projects',raw=b'{"title":"bad","target_chars":NaN}')
        self.assertEqual(status,400)
        self.assertEqual(data['error']['code'],'INVALID_JSON')

    def test_draft_review_accept_round_trip_and_repeat(self):
        status,draft,_=self.request('/api/drafts',{**self.scope,'expected_head':self.project['head'],'plan_id':'plan_next'})
        self.assertEqual(status,200)
        status,draft,_=self.request('/api/draft/save',{**self.scope,'id':draft['id'],'version':draft['version'],'text':'林舟把纸递给沈棠，等待她看完。'})
        self.assertEqual(status,200)
        status,draft,_=self.request('/api/draft/review',{**self.scope,'id':draft['id']})
        self.assertEqual(status,200)
        body={**self.scope,'id':draft['id'],'version':draft['version'],'expected_head':self.project['head']}
        status,accepted,_=self.request('/api/draft/accept',body)
        self.assertEqual(status,200)
        status,repeated,_=self.request('/api/draft/accept',body)
        self.assertEqual(status,200)
        self.assertEqual(accepted['revision_id'],repeated['revision_id'])
        status,state,_=self.request(self.query('/api/state'))
        self.assertEqual(state['counts']['chapters'],4)

    def test_generation_route_returns_202_and_pollable_state(self):
        body={**self.scope,'idempotency_key':'http-'+self.project['project_id'],'expected_head':self.project['head'],'plan_id':'plan_next','engine':'demo','mode':'collaborative','max_chapters':1}
        status,result,_=self.request('/api/runs',body)
        self.assertEqual(status,202)
        self.worker.tick()
        status,runs,_=self.request(self.query('/api/runs'))
        run=next(r for r in runs['runs'] if r['id']==result['run_id'])
        self.assertEqual(run['jobs'][0]['status'],'awaiting_accept')
        self.assertTrue(run['jobs'][0]['payload']['draft_id'])

    def test_wrong_project_draft_scope_returns_404(self):
        draft=self.store.create_draft(self.scope['project_id'],self.scope['branch_id'],{})
        p=self.store.create_project({'title':'隔离工程'})
        status,_,_=self.request('/api/draft?project_id='+p['project_id']+'&branch_id='+p['branch_id']+'&id='+draft['id'])
        self.assertEqual(status,404)

    def test_stale_head_uses_conflict_status(self):
        status,data,_=self.request('/api/mutate',{**self.scope,'expected_head':'wrong_head','op':'contract','data':{'title':'不应覆盖'}})
        self.assertEqual(status,409)
        self.assertEqual(data['error']['code'],'STALE_HEAD')

    def test_export_is_saved_in_current_project_only(self):
        status,data,_=self.request('/api/export',{**self.scope,'format':'project'})
        self.assertEqual(status,200)
        self.assertTrue(Path(data['path']).is_relative_to(self.root/'exports'))
        status,package,_=self.request(data['url'])
        self.assertEqual(status,200)
        self.assertEqual(package['manifest']['format'],'narra-project')
        self.assertNotIn('api_key',json.dumps(package))

    def test_review_resolution_route_records_author_reason(self):
        draft=self.store.create_draft(self.scope['project_id'],self.scope['branch_id'],{})
        draft=self.store.update_draft(self.scope['project_id'],self.scope['branch_id'],draft['id'],{'version':draft['version'],'text':'突然之间，风停了。'})
        draft=self.store.review_draft(self.scope['project_id'],self.scope['branch_id'],draft['id'])
        item=draft['review']['issues'][0]
        status,data,_=self.request('/api/draft/resolve',{**self.scope,'id':draft['id'],'version':draft['version'],'issue_id':item['issue_id'],'reason':'这是人物有意模仿旧文书。'})
        self.assertEqual(status,200)
        self.assertEqual(data['review']['issues'][0]['resolution'],'kept')

if __name__=='__main__':unittest.main(verbosity=2)
