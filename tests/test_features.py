from quality_fixtures import fake_repair
from planning_fixtures import fake_plan, complete_plan
"""Chapter editing, model quality gates, ideation, and uploaded style references."""
import base64
import copy
import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

from novel_app.store import Store
from novel_app.provider import Provider, SYSTEM_PROMPT, REVIEW_PROMPT, REVIEW_VERSION
from novel_app.jobs import Worker
from novel_app.ideas import IdeaService
from novel_app.samples import SampleService
from novel_app.documents import extract_document, select_passages
from novel_app.logic import AppError, count_chars, digest, dump

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / '.cache' / 'tests'
CACHE.mkdir(parents=True, exist_ok=True)
USAGE = {'engine': 'api', 'model': 'test-model', 'input_tokens': 100, 'output_tokens': 100, 'cached_input_tokens': 0, 'cost': .001}
LONG = '雨水沿着窗框流下来。她把信折好，放进外套内袋，走向码头。' * 5
REVIEW = {'passed': True, 'summary': '场景完整，语言与人物行动一致。', 'issues': [], 'changes': []}
PROFILE = {'summary': '以动作推进场景。', 'techniques': [{'name': '动作承载情绪', 'description': '用可见动作表现犹豫。', 'application': '在关键选择前写一个迟疑的动作。', 'quote': '她把信折好'}], 'writing_notes': '关注人物的具体行动。', 'review_points': ['对白是否有具体目的']}


def archive(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buffer.getvalue()


class FeatureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=CACHE)
        self.root = Path(self.tmp.name)
        self.store = Store(self.root)
        self.provider = Provider(self.root)
        self.provider.save({'base_url': 'https://example.invalid/v1', 'model': 'test-model', 'api_key': 'test-secret', 'input_price': 1, 'output_price': 1, 'max_output_tokens': 6000})
        self.provider.plan_next=Mock(side_effect=fake_plan)
        self.worker = Worker(self.store, self.provider)
        p = self.store.create_project({'title': '雨港', 'volume_count': 1, 'chapter_target': 100, 'target_chars': 1000})
        self.pid, self.bid = p['project_id'], p['branch_id']
        self.samples = SampleService(self.store, self.provider)
        self.samples._submit = Mock()

    def tearDown(self):
        self.tmp.cleanup()

    def snap(self, bid=None):
        return self.store.snapshot(self.pid, bid or self.bid)

    def draft(self, text=LONG):
        d = self.store.create_draft(self.pid, self.bid, {'expected_head': self.snap()['branch']['head']})
        return self.store.update_draft(self.pid, self.bid, d['id'], {'version': d['version'], 'text': text})

    def reviewed(self, d):
        return self.store.save_model_review(self.pid, self.bid, d['id'], copy.deepcopy(REVIEW), d['version'], d['base_commit'], 'test-model', REVIEW_VERSION)

    def accept(self, d, **extras):
        return self.store.accept_draft(self.pid, self.bid, d['id'], {'expected_head': d['base_commit'], 'version': d['version'], **extras})

    def run_task(self, **extra):
        data = {'idempotency_key': 'run-'+str(len(self.worker.list_runs(self.pid, self.bid))), 'expected_head': self.snap()['branch']['head'], 'engine': 'api', 'mode': 'automatic', 'max_chapters': 1, 'budget': 5, 'use_dice': False}
        data.update(extra)
        r = self.worker.create_run(self.pid, self.bid, data)
        self.worker.tick()
        return next(x for x in self.worker.list_runs(self.pid, self.bid) if x['id'] == r['run_id'])

    def sample(self, category='language', analyze=False):
        r = self.samples.upload(self.pid, self.bid, {'name': '样本.txt', 'category': category, 'content_base64': base64.b64encode(LONG.encode()).decode(), 'analyze': analyze, 'apply': True, 'budget': 2})
        self.samples._process(self.pid, r['id'], False)
        return self.samples.list(self.pid, self.bid)[0]

    def test_real_chapter_requires_minimum_length(self):
        d = self.reviewed(self.draft('风。'))
        with self.assertRaises(AppError) as ctx:
            self.accept(d)
        self.assertEqual(ctx.exception.code, 'CHAPTER_TOO_SHORT')
        self.assertEqual(self.snap()['counts']['chapters'], 0)
        self.assertTrue(any(i['category'] == 'word_count' for i in d['review']['issues']))

    def test_local_checks_cannot_replace_model_review(self):
        d = self.draft()
        d = self.store.review_draft(self.pid, self.bid, d['id'])
        with self.assertRaises(AppError) as ctx:
            self.accept(d)
        self.assertEqual(ctx.exception.code, 'MODEL_REVIEW_REQUIRED')

    def test_unchanged_target_preserves_review_but_edit_invalidates(self):
        d = self.reviewed(self.draft())
        d = self.store.update_draft(self.pid, self.bid, d['id'], {'version': d['version'], 'target_chars': 100})
        self.assertTrue(d['model_review']['passed'])
        d = self.store.update_draft(self.pid, self.bid, d['id'], {'version': d['version'], 'text': LONG+'她停下。'})
        self.assertIsNone(d['review'])
        self.assertIsNone(d['model_review'])

    def test_changed_target_invalidates_model_review(self):
        d = self.reviewed(self.draft())
        d = self.store.update_draft(self.pid, self.bid, d['id'], {'version': d['version'], 'target_chars': 120})
        self.assertIsNone(d['model_review'])

    def test_short_generated_chapter_is_rewritten_and_reviewed_again(self):
        self.provider.generate = Mock(return_value=({'title': '码头', 'text': '她收起信。', 'changes': []}, USAGE))
        self.provider.rewrite = Mock(return_value=({'title': '码头', 'text': LONG, 'changes': []}, USAGE))
        self.provider.review = Mock(return_value=(copy.deepcopy(REVIEW), USAGE))
        r = self.run_task()
        j = r['jobs'][0]
        self.assertEqual(j['status'], 'completed', j['error'])
        self.assertEqual(self.provider.review.call_count, 2)
        self.assertEqual(self.provider.rewrite.call_count, 1)
        self.assertEqual(len(j['payload']['attempts']), 5)
        self.assertAlmostEqual(j['payload']['usage']['cost'], .004)
        self.assertGreaterEqual(self.snap()['counts']['chars'], 100)
        d = self.store.draft(self.pid, self.bid, j['payload']['draft_id'])
        self.assertTrue(d['model_review']['passed'])
        self.assertEqual(d['rewrite_history'][0]['text'], '她收起信。')

    def test_failed_editorial_review_rewrites_even_when_length_met(self):
        bad = {'passed': False, 'summary': '动作重复。', 'issues': [{'category': 'language', 'severity': 'must_fix', 'quote': '她把信折好', 'explanation': '动作需要服务于场景推进。'}], 'changes': []}
        self.provider.generate = Mock(return_value=({'title': '码头', 'text': LONG, 'changes': []}, USAGE))
        self.provider.review = Mock(side_effect=lambda ctx, d, n: ({**copy.deepcopy(REVIEW), 'repair_checks': [{'issue_id': t['issue_id'], 'resolved': True, 'explanation': '已核对动作', 'quote': '她又核对了一遍。'} for t in ctx['repair_targets']]} if ctx.get('repair_targets') else bad, USAGE))
        self.provider.repair = Mock(side_effect=fake_repair)
        r = self.run_task()
        self.assertEqual(r['jobs'][0]['status'], 'completed')
        self.assertEqual(self.provider.repair.call_count, 1)
        self.assertEqual(self.snap()['state']['chapters'][0]['title'], '码头')

    def test_rewrite_cap_keeps_draft_and_stops_calls(self):
        out = {'title': '码头', 'text': '雨停了。', 'changes': []}
        self.provider.generate = Mock(return_value=(out, USAGE))
        self.provider.rewrite = Mock(return_value=(out, USAGE))
        self.provider.review = Mock(return_value=(copy.deepcopy(REVIEW), USAGE))
        r = self.run_task()
        self.assertEqual(r['jobs'][0]['error']['code'], 'CHAPTER_TOO_SHORT')
        self.assertEqual(self.provider.rewrite.call_count, 2)
        self.assertEqual(self.snap()['counts']['chapters'], 0)
        self.assertEqual(self.snap()['counts']['drafts'], 1)

    def test_quality_budget_stops_before_external_review(self):
        self.provider.generate = Mock(return_value=({'title': '码头', 'text': LONG, 'changes': []}, dict(USAGE, cost=.049)))
        self.provider.review = Mock()
        self.provider.estimate = Mock(return_value=.01)
        r = self.run_task(budget=.05)
        self.assertEqual(r['jobs'][0]['error']['code'], 'BUDGET_LIMIT_REACHED')
        self.provider.review.assert_not_called()
        self.assertEqual(self.snap()['counts']['drafts'], 1)

    def test_manual_draft_model_review_and_publish(self):
        d = self.draft()
        self.provider.review = Mock(return_value=(copy.deepcopy(REVIEW), USAGE))
        r = self.run_task(operation='review', draft_id=d['id'], draft_version=d['version'])
        self.assertEqual(r['jobs'][0]['status'], 'completed', r['jobs'][0]['error'])
        self.assertEqual(self.snap()['counts']['chapters'], 0)
        current=self.store.draft(self.pid,self.bid,d['id'])
        self.store.save_manuscript(self.pid,self.bid,d['id'],{'version':current['version'],'expected_head':current['base_commit']})
        self.assertEqual(self.snap()['counts']['chapters'],1)
        self.provider.review.assert_called_once()

    def test_explicit_rewrite_is_reviewed(self):
        d = self.draft()
        self.provider.review = Mock(return_value=(copy.deepcopy(REVIEW), USAGE))
        self.provider.rewrite = Mock(return_value=({'title': d['title'], 'text': LONG+'她登上船。', 'changes': []}, USAGE))
        r = self.run_task(operation='rewrite', draft_id=d['id'], draft_version=d['version'])
        self.assertEqual(r['jobs'][0]['status'], 'awaiting_accept', r['jobs'][0]['error'])
        self.assertEqual(self.store.draft(self.pid,self.bid,d['id'])['text'],d['text'])
        self.assertEqual(self.snap()['counts']['chapters'],0)
        candidate=self.store.draft(self.pid,self.bid,r['jobs'][0]['payload']['proposal_id'])
        self.assertEqual(candidate['text'],LONG+'她登上船。')
        self.assertTrue(candidate['model_review']['passed'])
        self.provider.rewrite.assert_called_once()
        self.provider.review.assert_called_once()

    def test_saved_quality_response_is_reused_after_apply_interruption(self):
        d = self.draft()
        self.provider.review = Mock(return_value=(copy.deepcopy(REVIEW), USAGE))
        with patch.object(self.store, 'save_model_review', side_effect=AppError('TEST_INTERRUPTION', '模拟保存前中断', 409)):
            r = self.run_task(operation='review', draft_id=d['id'], draft_version=d['version'])
        self.assertEqual(r['jobs'][0]['status'], 'blocked')
        self.worker.control(self.pid, self.bid, r['id'], 'resume')
        self.worker.tick()
        self.provider.review.assert_called_once()
        self.assertEqual(self.snap()['counts']['chapters'], 0)

    def test_paid_rewrite_response_is_reused_before_draft_apply(self):
        self.provider.generate=Mock(return_value=({'title':'雨港','text':'雨停了。','changes':[]},USAGE))
        self.provider.review=Mock(return_value=(copy.deepcopy(REVIEW),USAGE))
        self.provider.rewrite=Mock(return_value=({'title':'雨港','text':LONG,'changes':[]},USAGE))
        with patch.object(self.store,'save_generated_output',side_effect=AppError('APPLY_INTERRUPTED','模拟保存前中断',409)):
            run=self.run_task()
        self.assertEqual(run['jobs'][0]['status'],'blocked')
        self.worker.control(self.pid,self.bid,run['id'],'resume')
        self.worker.tick()
        self.provider.rewrite.assert_called_once()
        self.assertEqual(self.snap()['counts']['chapters'],1)

    def test_model_review_is_stale_after_reference_change(self):
        d = self.reviewed(self.draft())
        self.store.mutate(self.pid, self.bid, d['base_commit'], 'contract', {'style': '对白更短。'})
        d = self.store.review_draft(self.pid, self.bid, d['id'])
        self.assertFalse(d['review'].get('model_checked', False))

    def test_delete_restore_chapter_and_branch_isolation(self):
        result = self.accept(self.reviewed(self.draft()))
        chapter = self.snap()['state']['chapters'][0]
        branch = self.store.fork(self.pid, self.bid, result['head'], '另一条路')['branch_id']
        deleted = self.store.trash_chapter(self.pid, self.bid, chapter['id'], result['head'])
        self.assertEqual(self.snap()['counts']['chapters'], 0)
        self.assertEqual(self.snap(branch)['counts']['chapters'], 1)
        self.store.restore_trash(self.pid, self.bid, deleted['id'], 'chapter', deleted['head'])
        self.assertEqual(self.snap()['state']['chapters'][0]['revision_id'], chapter['revision_id'])

    def test_draft_delete_is_recoverable_and_cannot_be_accepted(self):
        d = self.reviewed(self.draft())
        self.store.trash_draft(self.pid, self.bid, d['id'], d['version'])
        with self.assertRaises(AppError) as ctx:
            self.accept(d)
        self.assertEqual(ctx.exception.code, 'DRAFT_CLOSED')
        self.store.restore_trash(self.pid, self.bid, d['id'], 'draft', d['base_commit'])
        self.assertEqual(self.store.draft(self.pid, self.bid, d['id'])['status'], 'draft')

    def test_current_chapter_reuses_editing_copy_and_order_is_versioned(self):
        self.accept(self.reviewed(self.draft()))
        self.accept(self.reviewed(self.draft(LONG+'她回头看了一眼。')))
        ch = self.snap()['state']['chapters'][1]
        d1 = self.store.create_draft(self.pid, self.bid, {'chapter_id': ch['id'], 'reuse': True})
        d2 = self.store.create_draft(self.pid, self.bid, {'chapter_id': ch['id'], 'reuse': True})
        self.assertEqual(d1['id'], d2['id'])
        before = self.snap()['branch']['head']
        self.store.move_chapter(self.pid, self.bid, ch['id'], 'up', before)
        self.assertEqual(sorted(self.snap()['state']['chapters'], key=lambda c:c['seq'])[0]['id'], ch['id'])
        self.assertNotEqual(self.snap()['branch']['head'], before)

    def test_chapter_trash_survives_export_import(self):
        self.accept(self.reviewed(self.draft()))
        ch = self.snap()['state']['chapters'][0]
        self.store.trash_chapter(self.pid, self.bid, ch['id'], self.snap()['branch']['head'])
        package = json.loads(Path(self.store.export(self.pid, self.bid, 'project')['path']).read_text())
        restored = self.store.import_package(package)
        trash = self.store.trash(restored['project_id'], restored['branch_id'])
        self.assertEqual(len(trash), 1)
        snap = self.store.snapshot(restored['project_id'], restored['branch_id'])
        self.store.restore_trash(restored['project_id'], restored['branch_id'], trash[0]['id'], 'chapter', snap['branch']['head'])
        self.assertEqual(self.store.snapshot(restored['project_id'], restored['branch_id'])['counts']['chapters'], 1)

    def test_uploaded_sample_stays_separate_from_manuscript(self):
        s = self.sample()
        self.assertEqual(s['status'], 'uploaded')
        self.assertEqual(s['chars'], count_chars(LONG))
        self.assertEqual(self.snap()['counts']['chapters'], 0)
        other = self.store.create_project({'title': '别的作品'})
        self.assertEqual(self.samples.list(other['project_id'], other['branch_id']), [])

    def test_three_reference_categories_reach_writer_context(self):
        self.provider.analyze_sample = Mock(return_value=(copy.deepcopy(PROFILE), USAGE))
        for cat in ('language', 'narrative', 'character'):
            self.sample(cat, analyze=True)
        context = self.store.context(self.pid, self.bid)
        self.assertEqual({x['category'] for x in context['style_references']}, {'language','narrative','character'})
        self.assertEqual(len([x for x in context['manifest'] if x['type']=='style_reference']), 3)
        self.assertIn('style_references', SYSTEM_PROMPT)
        self.assertIn('style_references', REVIEW_PROMPT)
        self.assertEqual(self.snap()['counts']['chapters'], 0)

    def test_sample_enable_disable_is_branch_specific(self):
        self.provider.analyze_sample = Mock(return_value=(copy.deepcopy(PROFILE), USAGE))
        s = self.sample(analyze=True)
        b = self.store.fork(self.pid, self.bid, self.snap()['branch']['head'], '测试分支')['branch_id']
        self.samples.apply(self.pid, self.bid, s['id'], False)
        self.assertFalse(self.samples.list(self.pid, self.bid)[0]['active'])
        self.assertTrue(self.samples.list(self.pid, b)[0]['active'])

    def test_sample_raw_bytes_profiles_and_hashes_roundtrip(self):
        self.provider.analyze_sample = Mock(return_value=(copy.deepcopy(PROFILE), USAGE))
        original = self.sample(analyze=True)
        package = json.loads(Path(self.store.export(self.pid, self.bid, 'project')['path']).read_text())
        p = self.store.import_package(package)
        samples = self.samples.list(p['project_id'], p['branch_id'])
        self.assertTrue(samples[0]['active'])
        self.assertNotEqual(samples[0]['id'], original['id'])
        self.assertEqual(samples[0]['file_hash'], hashlib.sha256(LONG.encode()).hexdigest())
        with self.store.connect() as db:
            self.assertEqual(db.execute('SELECT data FROM sample_files WHERE hash=?', (samples[0]['file_hash'],)).fetchone()['data'], LONG.encode())
        self.assertNotIn('test-secret', json.dumps(package))

    def test_failed_sample_analysis_keeps_text_and_usage(self):
        self.provider.analyze_sample = Mock(side_effect=AppError('INVALID_MODEL_OUTPUT', '分析格式有误', 502, details={'usage': USAGE}))
        s = self.sample(analyze=True)
        self.assertEqual(s['status'], 'failed')
        self.assertTrue(s['passages'])
        self.assertEqual(s['usage']['cost'], .001)
        self.assertEqual(self.store.context(self.pid,self.bid)['style_references'], [])

    def test_sample_budget_prevents_model_call(self):
        self.provider.estimate = Mock(return_value=10)
        self.provider.analyze_sample = Mock()
        s = self.sample(analyze=True)
        self.assertEqual(s['status'], 'failed')
        self.provider.analyze_sample.assert_not_called()

    def test_recovery_records_uncertain_sample_call(self):
        s = self.sample()
        with self.store.transaction() as db:
            row = db.execute('SELECT payload FROM style_samples WHERE id=?', (s['id'],)).fetchone()
            p = json.loads(row['payload']);p['active_call']=True
            db.execute("UPDATE style_samples SET status='analyzing',payload=? WHERE id=?", (dump(p),s['id']))
        self.samples.recover()
        self.assertEqual(self.samples.list(self.pid,self.bid)[0]['status'],'result_unknown')
        with self.assertRaises(AppError):
            self.samples.analyze(self.pid,self.bid,s['id'],{'budget':1})

    def test_ai_field_suggestion_is_durable_and_idempotent(self):
        ideas = IdeaService(self.store, self.provider)
        data = {'field':'title','preferences':{'genre':'科幻','title':'临时名字','volume_count':1},'budget':1,'idempotency_key':'idea-1'}
        self.provider.ideate = Mock(return_value=({'title':'雨的回声'},USAGE))
        with patch('novel_app.ideas.threading.Thread.start'):
            a=ideas.start(data);b=ideas.start(data)
        self.assertEqual(a['id'],b['id'])
        ideas._run(a['id']);saved=ideas.get(a['id'])
        self.assertEqual(saved['output'],{'title':'雨的回声'})
        self.assertEqual(saved['preferences']['genre'],'科幻')
        self.assertNotIn('test-secret',json.dumps(saved))

    def test_interrupted_rewriting_call_is_recovered_as_unknown(self):
        d=self.draft()
        r=self.worker.create_run(self.pid,self.bid,{'idempotency_key':'interrupt-rewrite','expected_head':d['base_commit'],'engine':'api','operation':'rewrite','draft_id':d['id'],'budget':1})
        job=self.worker.list_runs(self.pid,self.bid)[0]['jobs'][0]
        self.worker.event(job['id'],'rewriting','正在重写。')
        self.worker.save_payload(job['id'],{'active_call':{'stage':'rewriting'}})
        self.worker.recover()
        saved=self.worker.list_runs(self.pid,self.bid)[0]['jobs'][0]
        self.assertEqual(saved['status'],'result_unknown')
        self.assertIsNone(saved['payload']['usage']['cost'])

    def test_minor_edit_keeps_unchanged_paragraph_memory(self):
        first='她把信折好，放进外套内袋。'
        result=self.accept(self.reviewed(self.draft(first+'\n\n'+LONG)))
        chapter=self.snap()['state']['chapters'][0]
        rev=self.store.revision(self.pid,self.bid,result['revision_id']);p=rev['paragraphs'][0]
        fact={'kind':'world','text':'信收在她的外套内袋。','known_by':[],'world_day':0,'acquired_day':0,'source':{'type':'text','revision_id':result['revision_id'],'paragraph_id':p['id'],'source_hash':p['source_hash'],'quote':first}}
        self.store.mutate(self.pid,self.bid,self.snap()['branch']['head'],'fact',fact)
        d=self.store.create_draft(self.pid,self.bid,{'chapter_id':chapter['id']})
        d=self.store.update_draft(self.pid,self.bid,d['id'],{'version':d['version'],'text':d['text']+'\n\n她走下台阶。'})
        updated=self.accept(self.reviewed(d),confirm_impact=True)
        memory=self.snap()['state']['facts'][0]
        self.assertEqual(memory['source']['revision_id'],updated['revision_id'])
        self.assertEqual(memory['source']['paragraph_id'],p['id'])

    def test_model_quote_validation_preserves_usage_on_rejection(self):
        bad=dict(REVIEW,passed=False,issues=[{'severity':'review','quote':'样本中根本没有这一句','explanation':'无效引用'}])
        class Response:
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def read(self,_):return json.dumps({'choices':[{'finish_reason':'stop','message':{'content':json.dumps(bad)}}],'usage':{'prompt_tokens':10,'completion_tokens':10}}).encode()
        with patch('urllib.request.build_opener') as opener:
            opener.return_value.open.return_value=Response()
            with self.assertRaises(AppError) as ctx:self.provider.review({}, {'title':'雨港','text':LONG},100)
        self.assertEqual(ctx.exception.code,'INVALID_MODEL_OUTPUT')
        self.assertEqual(ctx.exception.details['usage']['input_tokens'],10)

    def test_sample_analysis_rejects_invented_reference_quote(self):
        bad=copy.deepcopy(PROFILE);bad['techniques'][0]['quote']='根本没有这句话'
        class Response:
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def read(self,_):return json.dumps({'choices':[{'finish_reason':'stop','message':{'content':json.dumps(bad)}}],'usage':{'prompt_tokens':10,'completion_tokens':10}}).encode()
        with patch('urllib.request.build_opener') as opener:
            opener.return_value.open.return_value=Response()
            with self.assertRaises(AppError):self.provider.analyze_sample(select_passages(LONG),'language')

    def test_reset_backup_preserves_uploaded_binary(self):
        sample=self.sample()
        report=self.store.reset_workspace()
        self.assertEqual(self.store.projects(),[])
        import sqlite3
        with sqlite3.connect(str(Path(report['backup_directory'])/'novel.sqlite3')) as db:
            self.assertEqual(db.execute('SELECT data FROM sample_files WHERE hash=?',(sample['file_hash'],)).fetchone()[0],LONG.encode())

    def test_tampered_sample_bytes_fail_import_without_new_project(self):
        self.sample()
        package=json.loads(Path(self.store.export(self.pid,self.bid,'project')['path']).read_text())
        package['sample_files'][0]['data']='eA=='
        package['manifest']['content_hash']=digest({k:v for k,v in package.items() if k!='manifest'})
        before=len(self.store.projects())
        with self.assertRaises(AppError):self.store.import_package(package)
        self.assertEqual(before,len(self.store.projects()))

    def test_confirmed_full_idea_seeds_characters_and_story(self):
        ideas=IdeaService(self.store,self.provider)
        output={'title':'潮汐','genre':'幻想','theme':'归乡','conflict':'港口即将消失','audience':'成人读者','pov':'第三人称限知','style':'简洁','characters':[{'name':'小雨','role':'主角','goal':'找回家人'}],'volumes':[{'title':'雨港','event_title':'渡船到港','core_event':'渡船到港','cause':'潮水上涨','day':3}],'world_rules':['渡船每日到港一次。'],'opening':{'title':'雨停之前','goal':'找到船票','scenes':[]}}
        self.provider.ideate=Mock(return_value=(output,USAGE))
        with patch('novel_app.ideas.threading.Thread.start'):
            task=ideas.start({'field':'all','preferences':{'volume_count':1},'budget':1,'idempotency_key':'full'})
        ideas._run(task['id'])
        p=self.store.create_project({'title':'作者改过的书名','volume_count':1,'idea_id':task['id']})
        state=self.store.snapshot(p['project_id'],p['branch_id'])['state']
        self.assertEqual(state['contract']['title'],'作者改过的书名')
        self.assertEqual(state['characters'][0]['name'],'小雨')
        self.assertEqual(state['milestones'][0]['title'],'渡船到港')
        self.assertEqual(state['plans'][0]['title'],'雨停之前')


class DocumentTests(unittest.TestCase):
    def test_text_encodings_and_markdown(self):
        for raw in ('她把信折好。'.encode('utf-8'),'她把信折好。'.encode('gb18030'),'她把信折好。'.encode('utf-16')):
            self.assertEqual(extract_document('sample.txt',raw)[0],'她把信折好。')
        self.assertIn('# 章节',extract_document('sample.md','# 章节\n她把信折好。'.encode())[0])

    def test_html_scripts_are_removed(self):
        text,_=extract_document('sample.html',b'<script>alert(1)</script><style>body{}</style><p>one</p><p>two</p>')
        self.assertIn('one',text);self.assertIn('two',text);self.assertNotIn('alert',text)

    def test_docx_and_odt(self):
        raw=archive({'word/document.xml':'<w:document xmlns:w="urn:w"><w:p><w:r><w:t>她把信</w:t></w:r><w:r><w:t>折好。</w:t></w:r></w:p><w:p><w:r><w:t>走向码头。</w:t></w:r></w:p></w:document>'})
        self.assertEqual(extract_document('sample.docx',raw)[0],'她把信折好。\n\n走向码头。')
        odt=archive({'content.xml':'<root xmlns:t="urn:t"><t:p>她把信折好。</t:p><t:p>走向码头。</t:p></root>'})
        self.assertIn('走向码头。',extract_document('sample.odt',odt)[0])

    def test_epub_uses_spine_order(self):
        raw=archive({'META-INF/container.xml':'<container><rootfile full-path="OEBPS/book.opf"/></container>','OEBPS/book.opf':'<package><manifest><item id="b" href="b.xhtml"/><item id="a" href="a.xhtml"/></manifest><spine><itemref idref="b"/><itemref idref="a"/></spine></package>','OEBPS/a.xhtml':'<p>第二段</p>','OEBPS/b.xhtml':'<p>第一段</p>'})
        self.assertEqual(extract_document('sample.epub',raw)[0],'第一段\n\n第二段')

    def test_rtf_unicode_and_legacy_ansi(self):
        self.assertEqual(extract_document('sample.rtf',br'{\rtf1\ansi\uc1\u22905?\u25226?\u20449?\par end}')[0],'她把信\n end'.replace('\n ','\n'))
        self.assertIn('你好',extract_document('sample.rtf',br"{\rtf1\ansi\ansicpg936 \'c4\'e3\'ba\'c3}")[0])

    def test_pdf_import_preserves_both_pages_and_source_file(self):
        source = ROOT / 'tests' / 'fixtures' / 'import-sample.pdf'
        original = source.read_bytes()
        text, metadata = extract_document(source.name, original)
        self.assertEqual(metadata['pages'], 2)
        self.assertEqual(text.split(), 'Narra test page one. Narra test page two.'.split())
        self.assertEqual(source.read_bytes(), original)

    @unittest.skipUnless((ROOT / '长篇小说创作系统项目构建说明书_v1.0.pdf').is_file(), 'local source document is optional')
    def test_original_project_pdf_can_be_read_without_modification(self):
        file=ROOT/'长篇小说创作系统项目构建说明书_v1.0.pdf'
        raw=file.read_bytes();before=hashlib.sha256(raw).hexdigest()
        text,meta=extract_document(file.name,raw)
        self.assertGreater(len(text),1000)
        self.assertEqual(meta['pages'],40)
        self.assertEqual(hashlib.sha256(file.read_bytes()).hexdigest(),before)

    def test_unsupported_corrupt_empty_documents(self):
        for name,raw in [('old.doc',b'legacy'),('bad.docx',b'not zip'),('empty.txt',b'  \n '),('empty.pdf',b'not pdf')]:
            with self.assertRaises(AppError):extract_document(name,raw)

    def test_passages_are_bounded_and_cover_start_and_end(self):
        text='\n'.join(str(i)+':'+('这是一段足够长的叙事文本。'*30) for i in range(100))
        p=select_passages(text)
        self.assertLessEqual(sum(len(x['text']) for x in p),12000)
        self.assertTrue(p[0]['text'].startswith('0:'))
        self.assertTrue(p[-1]['text'].startswith('99:'))
        self.assertTrue(all(x['text'] in text for x in p))

    def test_single_line_novel_samples_beginning_middle_and_end(self):
        text=('起始场景。'*3000)+('中段场景。'*3000)+('终章场景。'*3000)
        p=select_passages(text)
        self.assertLessEqual(sum(len(x['text']) for x in p),12000)
        self.assertIn('起始场景',p[0]['text'])
        self.assertTrue(any('中段场景' in x['text'] for x in p))
        self.assertIn('终章场景',p[-1]['text'])

if __name__=='__main__':unittest.main()
