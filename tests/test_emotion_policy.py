"""Independent emotional guidance reaches paid request paths without editing stored prose."""
import copy
import json
import unittest
from pathlib import Path
import test_prose_policy as fixture
from novel_app.emotion_policy import DEFAULT_EMOTION_PROMPT
from novel_app.logic import AppError, dump, uid
from novel_app.provider import Provider
from planning_fixtures import fake_plan

CUSTOM = '人物情感规范：允许直接心理叙述。\n人物因期待落空而改变选择，冷漠也可以符合其经历。'


class EmotionPolicyTests(unittest.TestCase):
    def setUp(self):
        self.h = fixture.ProsePolicyTests(methodName='runTest'); self.h.setUp()
        self.store, self.provider, self.worker = self.h.store, self.h.provider, self.h.worker
        self.pid, self.bid = self.h.pid, self.h.bid

    def tearDown(self):
        self.h.tearDown()

    def save(self, prompt=CUSTOM, enabled=True):
        return self.store.mutate(self.pid, self.bid, self.h.snap()['branch']['head'], 'emotion_policy', {'prompt': prompt, 'enabled': enabled})

    def test_default_is_available_to_existing_books_without_a_commit_or_new_task(self):
        before = self.h.snap()
        after = self.h.snap()
        self.assertEqual(before['branch']['head'], after['branch']['head'])
        self.assertEqual(before['state'], after['state'])
        self.assertNotIn('emotion_prompt', after['state']['contract'])
        self.assertFalse(after['emotion_policy']['configured'])
        self.assertTrue(after['emotion_policy']['enabled'])
        self.assertEqual(after['emotion_policy']['prompt'], DEFAULT_EMOTION_PROMPT)
        for task in ('writing', 'rewriting', 'model_review', 'planning'):
            self.assertEqual(self.provider.system_prompt(self.h.context(), task).count(DEFAULT_EMOTION_PROMPT), 1)
        self.assertEqual(self.worker.list_runs(self.pid, self.bid), [])

    def test_saving_changes_only_settings_and_versions_and_preserves_manuscripts(self):
        draft = self.store.create_draft(self.pid, self.bid, {'title':'灯下', 'text':fixture.TEXT, 'target_chars':100})
        self.store.save_manuscript(self.pid, self.bid, draft['id'], {'version':draft['version'], 'expected_head':draft['base_commit']})
        before = self.h.snap()
        original = self.store.revision(self.pid, self.bid, before['state']['chapters'][0]['revision_id'])
        self.save(); after = self.h.snap()
        self.assertEqual(after['emotion_policy']['prompt'], CUSTOM)
        for key in before['state']:
            if key not in ('contract', 'style_version', 'plan_version'):
                self.assertEqual(before['state'][key], after['state'][key], key)
        self.assertEqual(after['prose_policy'], before['prose_policy'])
        self.assertEqual(after['planning_policy'], before['planning_policy'])
        for key in ('style_version', 'plan_version'):
            self.assertEqual(after['state'][key], before['state'][key]+1)
        self.assertEqual(self.store.revision(self.pid, self.bid, original['revision_id']), original)
        self.assertTrue(self.save()['unchanged'])
        self.assertEqual(self.h.snap()['branch']['head'], after['branch']['head'])
        self.assertTrue(any(m['type']=='emotion_policy' for m in self.h.context()['manifest']))

    def test_configuration_is_validated_and_stale_forms_cannot_overwrite_it(self):
        head = self.h.snap()['branch']['head']
        for data in ({'prompt':None}, {'prompt':[]}, {'enabled':'true'}, {'enabled':0}):
            with self.subTest(data=data), self.assertRaises(AppError):
                self.store.mutate(self.pid, self.bid, head, 'emotion_policy', data)
        with self.assertRaises(AppError):
            self.store.mutate(self.pid, self.bid, head, 'contract', {'emotion_prompt_enabled':'yes'})
        self.assertEqual(self.h.snap()['branch']['head'], head)
        self.save()
        with self.assertRaises(AppError) as caught:
            self.store.mutate(self.pid, self.bid, head, 'emotion_policy', {'prompt':'旧表单'})
        self.assertEqual(caught.exception.code, 'STALE_HEAD')
        self.assertEqual(self.h.snap()['emotion_policy']['prompt'], CUSTOM)
        book = self.store.create_project({'title':'自定义作品', 'emotion_prompt':CUSTOM, 'emotion_prompt_enabled':False})
        policy = self.store.snapshot(book['project_id'], book['branch_id'])['emotion_policy']
        self.assertEqual(policy['prompt'], CUSTOM); self.assertFalse(policy['enabled'])

    def test_branch_and_export_keep_the_independent_setting(self):
        self.save()
        fork = self.store.fork(self.pid, self.bid, self.h.snap()['branch']['head'], '另一分支')
        self.save('另一套情感要求')
        self.assertEqual(self.h.snap(fork['branch_id'])['emotion_policy']['prompt'], CUSTOM)
        book = self.store.create_project({'title':'新作品'})
        self.assertEqual(self.store.snapshot(book['project_id'], book['branch_id'])['emotion_policy']['prompt'], DEFAULT_EMOTION_PROMPT)
        package = json.loads(Path(self.store.export(self.pid, self.bid)['path']).read_text())
        restored = self.store.import_package(package)
        self.assertEqual(self.store.snapshot(restored['project_id'], restored['branch_id'])['emotion_policy'], self.h.snap()['emotion_policy'])
        self.save(DEFAULT_EMOTION_PROMPT)
        self.assertTrue(self.h.snap()['emotion_policy']['using_default'])

    def test_writing_review_rewrite_and_selected_repair_receive_one_copy(self):
        self.save(); self.h.save('另一项创作方法')
        context = self.h.context(); context['workspace'] = copy.deepcopy(self.h.snap()['state'])
        original = copy.deepcopy(context)
        chapter = {'title':'门边', 'text':'她仍在等回信。门外有人敲门。', 'changes':[]}
        before = copy.deepcopy(chapter)
        targets = [{'issue_id':'selected-emotion', 'source_spans':[{'quote':'她仍在等回信。'}]}]
        edits = {'edits':[{'issue_ids':['selected-emotion'], 'before':'她仍在等回信。', 'after':'她仍在等回信，迟迟不肯答应新的邀约。', 'explanation':'让期待影响眼前选择。'}]}
        self.h.invoke(lambda:self.provider.generate(context, None), [chapter])
        self.h.invoke(lambda:self.provider.review(context, chapter, 1), [copy.deepcopy(fixture.GOOD)])
        self.h.invoke(lambda:self.provider.rewrite(context, None, chapter, '仅调整表达', 1), [chapter])
        self.h.invoke(lambda:self.provider.repair(context, None, chapter, {'repair_targets':targets}, 1), [edits])
        for request in self.h.requests:
            self.assertEqual(request['messages'][0]['content'].count(CUSTOM), 1)
            self.assertNotIn(DEFAULT_EMOTION_PROMPT, request['messages'][0]['content'])
            self.assertNotIn(CUSTOM, request['messages'][1]['content'])
            self.assertNotIn('emotion_prompt', request['messages'][1]['content'])
        self.assertEqual(self.h.requests[1]['messages'][0]['content'].count('另一项创作方法'), 1)
        self.assertNotIn('另一项创作方法', self.h.requests[1]['messages'][1]['content'])
        self.assertEqual(json.loads(self.h.requests[-1]['messages'][1]['content'])['repair_targets'], targets)
        self.assertEqual(context, original); self.assertEqual(chapter, before)

    def test_disabled_and_empty_settings_do_not_leak_or_restore_the_default(self):
        for prompt, enabled in ((CUSTOM,False), ('',True)):
            with self.subTest(prompt=prompt, enabled=enabled):
                self.save(prompt,enabled)
                context = self.h.context(); context['workspace'] = copy.deepcopy(self.h.snap()['state'])
                original = copy.deepcopy(context)
                for task in ('writing','rewriting','model_review','planning','style_learning'):
                    system = self.provider.system_prompt(context, task)
                    self.assertNotIn(CUSTOM,system); self.assertNotIn(DEFAULT_EMOTION_PROMPT,system)
                    wire = dump(self.provider.prompt_context(context,task))
                    self.assertNotIn('emotion_prompt',wire); self.assertNotIn(CUSTOM,wire)
                self.assertNotIn(CUSTOM, self.provider.planning_completion_prompt(context))
                self.assertNotIn(DEFAULT_EMOTION_PROMPT, self.provider.planning_completion_prompt(context))
                self.assertEqual(context,original)
        self.save(); context = self.h.context()
        self.assertNotIn(CUSTOM, self.provider.system_prompt(context,'style_learning'))
        self.assertEqual(self.provider.planning_completion_prompt(context).count(CUSTOM), 1)

    def test_batch_planning_writing_and_review_retries_keep_the_same_policy(self):
        self.save(); self.provider.plan_next = Provider.plan_next.__get__(self.provider)
        self.worker.create_run(self.pid,self.bid,{'idempotency_key':uid('run'),'expected_head':self.h.snap()['branch']['head'],'engine':'api','mode':'automatic','max_chapters':2,'budget':10,'use_dice':False})
        reviews = []
        def response(data):
            if 'next_chapter' in data:
                return fake_plan(data['context'],data['next_chapter'])[0]
            if 'chapter' in data:
                reviews.append(data)
                return copy.deepcopy(fixture.BAD if len(reviews)==1 else fixture.GOOD)
            return copy.deepcopy(fixture.CHAPTER)
        self.h.invoke(lambda:[self.worker.tick() for _ in range(6)], [response]*12)
        self.assertEqual(self.h.snap()['counts']['chapters'], 2)
        self.assertEqual(len(reviews), 3)
        self.assertIn('review_retry_feedback', reviews[1])
        for request in self.h.requests:
            self.assertEqual(request['messages'][0]['content'].count(CUSTOM), 1)
            self.assertNotIn(CUSTOM,request['messages'][1]['content'])
        self.assertEqual(len(self.h.requests), 7)  # two plans, two chapters, three reviews

    def test_long_guidance_is_counted_in_review_budget_and_sent_without_duplication(self):
        prompt = CUSTOM*1200
        self.save(prompt); context = self.h.context()
        enabled = self.provider.estimate(context, task='model_review')
        self.h.invoke(lambda:self.provider.review(context, fixture.CHAPTER, 100), [copy.deepcopy(fixture.GOOD)])
        self.assertEqual(self.h.requests[-1]['messages'][0]['content'].count(prompt), 1)
        self.assertNotIn(prompt,self.h.requests[-1]['messages'][1]['content'])
        self.save(prompt,False)
        self.assertGreater(enabled,self.provider.estimate(self.h.context(),task='model_review'))
