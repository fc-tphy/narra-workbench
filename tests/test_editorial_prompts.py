"""Author requirements flow through creation; execution methods stay in their phase."""
import copy
import hashlib
import json
import re
import unittest
from pathlib import Path
from unittest.mock import patch

import test_prose_policy as fixture
from planning_fixtures import fake_plan
from novel_app.editorial_prompts import SPECS, EDITORIAL_KEYS
from novel_app.logic import AppError, dump, uid
from novel_app.provider import Provider


CUSTOM = {kind: '本作品独立要求-' + kind + '\n保留完整的多行内容。' for kind in SPECS}
PROSE = '贯穿全过程的去 AI 味要求标记'
EMOTION = '贯穿全过程的人物情感要求标记'


class EditorialPromptTests(unittest.TestCase):
    def test_planning_field_keeps_target_identity_outside_general_memory_selection(self):
        context = {'contract':{'story_outline':'新全书方向'*500},'planning_mode':'story_workspace',
                   'author_character_profiles':[{'id':'early','name':'开篇人物','role':'开篇作用'},
                     {'id':'late','name':'远期人物','role':'守护海域的修士','voice':'直截了当','planned_arc':'远期计划'}],
                   'all_saved_chapters':[{'text':'不可发送的历史正文'}]}
        target = {'key':'character:late:planned_arc','kind':'character','target_id':'late','field':'planned_arc'}
        with patch.object(self.provider,'_request',return_value=({},{})) as request:
            self.provider.complete_planning(context,[target],'重做该人物发展')
        data = request.call_args.args[1]
        self.assertEqual([p['id'] for p in data['target_character_profiles']],['late'])
        self.assertEqual(data['target_character_profiles'][0]['role'],'守护海域的修士')
        self.assertEqual(data['author_book_direction'],context['contract']['story_outline'])
        self.assertNotIn('不可发送的历史正文',json.dumps(data,ensure_ascii=False))

    def setUp(self):
        self.h = fixture.ProsePolicyTests(methodName='runTest'); self.h.setUp()
        self.store, self.provider = self.h.store, self.h.provider
        self.pid, self.bid = self.h.pid, self.h.bid

    def tearDown(self):
        self.h.tearDown()

    def save(self, kind, prompt=None, enabled=True):
        return self.store.mutate(self.pid, self.bid, self.h.snap()['branch']['head'], kind + '_policy',
                                 {'prompt': CUSTOM[kind] if prompt is None else prompt, 'enabled': enabled})

    def configure(self):
        for kind in SPECS:
            self.save(kind)
        self.h.save(PROSE)
        self.store.mutate(self.pid, self.bid, self.h.snap()['branch']['head'], 'emotion_policy',
                          {'prompt': EMOTION, 'enabled': True})

    def assert_routing(self, system, data, task):
        for marker in (CUSTOM['language'], PROSE, EMOTION):
            self.assertEqual(system.count(marker), 1, (task, marker))
            self.assertNotIn(marker, dump(data))
        expected = {'review': task == 'model_review', 'memory': task != 'planning', 'revision': task == 'rewriting'}
        for kind, present in expected.items():
            self.assertEqual(system.count(CUSTOM[kind]), int(present), (task, kind))
            self.assertNotIn(CUSTOM[kind], dump(data))
        for key in EDITORIAL_KEYS:
            self.assertNotIn(key, dump(data))

    def test_existing_books_expose_defaults_without_mutation_or_new_task(self):
        before = self.h.snap(); after = self.h.snap()
        self.assertEqual(before['branch'], after['branch'])
        self.assertEqual(before['state'], after['state'])
        for kind, (keys, default, _) in SPECS.items():
            policy = after[kind + '_policy']
            self.assertEqual(policy['prompt'], default)
            self.assertTrue(policy['enabled']); self.assertFalse(policy['configured'])
            self.assertTrue(all(key not in after['state']['contract'] for key in keys))
        self.assertEqual(self.h.worker.list_runs(self.pid, self.bid), [])

    def test_default_modules_preserve_the_approved_prompt_without_duplicate_paragraphs(self):
        # Content regression, not a claim about generated literary quality.
        # This frozen source was verified against the accepted 1000-character
        # sample's actual system message, before the later repeated expansion.
        from novel_app.prose import DEFAULT_PROSE_PROMPT
        source = Path(__file__).resolve().parents[1] / 'prompts/baselines/approved-style-20261119.txt'
        approved = source.read_text(encoding='utf-8')
        self.assertEqual(hashlib.sha256(approved.encode()).hexdigest(),
                         'd1fdfd91ebe594957a48a6bfdd5aae23e0baf1498bad2d57192a12acab80fa55')
        paragraphs = [line for line in approved.splitlines()[1:]
                      if line.strip() and not re.match(r'^[一二三四五六七八九]、', line)]
        combined = DEFAULT_PROSE_PROMPT + '\n' + SPECS['language'][1]
        prompts = [self.provider.system_prompt({}, phase)
                   for phase in ('planning', 'writing', 'rewriting', 'model_review')]
        prompts += [self.provider.repair_prompt({}), self.provider.planning_completion_prompt({})]
        # Three dialogue paragraphs and the adult-attraction paragraph were
        # explicitly revised by the author. All other approved language stays
        # protected, and the revised requirements still reach every path once.
        authorized_replacements = {
            '每句对白都接着对方刚说的话、': '先明确说话者正在回应什么，在意什么，',
            '例如对方只请人带路，回答': '不要为保住一句现成台词，临时补造人物动机、误会、旧交或新事实。',
            '俏皮、反话、古雅口气与言外之意': '普通交谈可以平常。招呼、请求、解释、答应和拒绝，',
            '依据作者选择的男频、女频等阅读取向，成年人物的外貌': '充分表现成年人物的容貌、体态、声音与举止带来的吸引',
        }
        replaced = 0
        for paragraph in paragraphs:
            replacement = next((new for old, new in authorized_replacements.items() if paragraph.startswith(old)), None)
            replaced += int(replacement is not None)
            self.assertEqual(combined.count(paragraph), 0 if replacement else 1, paragraph)
            for prompt in prompts:
                self.assertEqual(prompt.count(paragraph), 0 if replacement else 1, paragraph)
                if replacement:
                    self.assertEqual(prompt.count(replacement), 1)
        self.assertEqual(replaced, 4)
        for requirement in (
            '人物对白应来自当下的交流，而不是把需要交代的信息改成问答。',
            '“不用”表示不必，“不要”或“先别”表示制止，不能混用。',
            '刚添过热茶，就不能不加交代地沿用“都快凉了”的催喝台词',
            '“没裂”“好”“别动”等短答，在对象清楚、用意明确时完全可以成立。',
            '这些例子不是禁词表。保留已经自然、准确、有情境依据的表达，',
        ):
            self.assertEqual(combined.count(requirement), 1)
            for prompt in prompts:
                self.assertEqual(prompt.count(requirement), 1)

    def test_settings_are_independent_validated_and_protect_existing_manuscripts(self):
        draft = self.store.create_draft(self.pid, self.bid, {'title': '灯下', 'text': fixture.TEXT, 'target_chars': 100})
        self.store.save_manuscript(self.pid, self.bid, draft['id'], {'version': draft['version'], 'expected_head': draft['base_commit']})
        for kind in SPECS:
            before = self.h.snap(); self.save(kind); after = self.h.snap()
            self.assertEqual(after[kind + '_policy']['prompt'], CUSTOM[kind])
            for key in before['state']:
                if key not in ('contract', 'style_version', 'plan_version'):
                    self.assertEqual(before['state'][key], after['state'][key], key)
            self.assertEqual(after['state']['style_version'], before['state']['style_version'] + 1)
            self.assertEqual(after['state']['plan_version'], before['state']['plan_version'] + (kind == 'language'))
            for other in SPECS:
                if other != kind:
                    self.assertEqual(after[other + '_policy'], before[other + '_policy'])
            self.assertTrue(self.save(kind)['unchanged'])
            for invalid in ({'prompt': None}, {'prompt': []}, {'enabled': 1}, {'enabled': 'true'}):
                with self.subTest(kind=kind, invalid=invalid), self.assertRaises(AppError):
                    self.store.mutate(self.pid, self.bid, after['branch']['head'], kind + '_policy', invalid)
            with self.assertRaises(AppError) as caught:
                self.store.mutate(self.pid, self.bid, before['branch']['head'], kind + '_policy', {'prompt': '过期'})
            self.assertEqual(caught.exception.code, 'STALE_HEAD')

    def test_requirements_reach_all_actual_request_paths_once_and_methods_do_not_leak(self):
        self.configure(); context = self.h.context(); context['workspace'] = copy.deepcopy(self.h.snap()['state'])
        before = copy.deepcopy(context)
        calls = [('planning', lambda: Provider.plan_next(self.provider, context, {'start_day': 0, 'volume_progress': {}, 'volume_ending': False})),
                 ('planning', lambda: self.provider.complete_planning(context, [])),
                 ('writing', lambda: self.provider.generate(context, None)),
                 ('model_review', lambda: self.provider.review(context, fixture.CHAPTER, 1)),
                 ('rewriting', lambda: self.provider.rewrite(context, None, fixture.CHAPTER, '按所选问题修改', 1)),
                 ('rewriting', lambda: self.provider.repair(context, None, fixture.CHAPTER, {'repair_targets': []}, 1))]
        with patch.object(self.provider, '_request', return_value=({}, {})) as request:
            for task, call in calls:
                call(); system, data = request.call_args.args[:2]
                self.assert_routing(system, data, task)
            context['structural_revision'] = {'instruction': '仅重构本章'}
            self.provider.rewrite(context, None, fixture.CHAPTER, '获批重构', 1)
            self.assert_routing(*request.call_args.args[:2], 'rewriting')
            context.pop('structural_revision')
        self.assertEqual(context, before)

    def test_disabled_or_empty_settings_do_not_fall_back_or_leak_through_nested_context(self):
        for kind, (keys, default, _) in SPECS.items():
            for prompt, enabled in ((CUSTOM[kind], False), ('', True)):
                with self.subTest(kind=kind, enabled=enabled):
                    self.save(kind, prompt, enabled)
                    context = self.h.context(); context['workspace'] = copy.deepcopy(self.h.snap()['state'])
                    for task in ('planning', 'writing', 'rewriting', 'model_review', 'style_learning'):
                        system = self.provider.system_prompt(context, task)
                        self.assertNotIn(CUSTOM[kind], system); self.assertNotIn(default, system)
                        wire = dump(self.provider.prompt_context(context, task))
                        self.assertTrue(all(key not in wire for key in keys)); self.assertNotIn(CUSTOM[kind], wire)
                    self.assertNotIn(CUSTOM[kind], self.provider.repair_prompt(context))
                    self.assertNotIn(default, self.provider.planning_completion_prompt(context))

    def test_round_trip_branch_isolation_and_review_signature_follow_current_requirements(self):
        self.configure(); first = self.h.snap()
        signature = self.provider.review_contract(self.h.context())
        fork = self.store.fork(self.pid, self.bid, first['branch']['head'], '另一路线')
        self.save('review', '新的审核重点')
        self.assertNotEqual(signature, self.provider.review_contract(self.h.context()))
        self.assertEqual(self.h.snap(fork['branch_id'])['review_policy']['prompt'], CUSTOM['review'])
        package = json.loads(Path(self.store.export(self.pid, self.bid)['path']).read_text())
        restored = self.store.import_package(package)
        actual = self.store.snapshot(restored['project_id'], restored['branch_id'])
        for kind in SPECS:
            self.assertEqual(actual[kind + '_policy'], self.h.snap()[kind + '_policy'])
        for kind, (keys, _, _) in SPECS.items():
            project = self.store.create_project({'title': '新书-' + kind, keys[0]: CUSTOM[kind], keys[1]: False})
            policy = self.store.snapshot(project['project_id'], project['branch_id'])[kind + '_policy']
            self.assertEqual(policy['prompt'], CUSTOM[kind]); self.assertFalse(policy['enabled'])

    def test_batch_planning_writing_and_review_use_same_requirements_with_phase_methods(self):
        self.configure(); self.provider.plan_next = Provider.plan_next.__get__(self.provider)
        self.h.worker.create_run(self.pid, self.bid, {'idempotency_key': uid('run'), 'expected_head': self.h.snap()['branch']['head'],
                                 'engine': 'api', 'mode': 'automatic', 'max_chapters': 2, 'budget': 10, 'use_dice': False})
        def response(data):
            if 'next_chapter' in data: return fake_plan(data['context'], data['next_chapter'])[0]
            return fixture.GOOD if 'chapter' in data else fixture.CHAPTER
        self.h.invoke(lambda: [self.h.worker.tick() for _ in range(6)], [response] * 12)
        self.assertEqual(self.h.snap()['counts']['chapters'], 2)
        phases = []
        for request in self.h.requests:
            data = json.loads(request['messages'][1]['content'])
            phase = 'planning' if 'next_chapter' in data else 'model_review' if 'chapter' in data else 'writing'
            phases.append(phase); self.assert_routing(request['messages'][0]['content'], data, phase)
        self.assertEqual(phases.count('planning'), 2)
        self.assertEqual(phases.count('writing'), 2)
        self.assertEqual(phases.count('model_review'), 2)

    def test_new_book_defaults_have_shared_requirements_but_not_review_or_memory_execution(self):
        from novel_app.prose import DEFAULT_PROSE_PROMPT
        from novel_app.emotion_policy import DEFAULT_EMOTION_PROMPT
        from novel_app.planning_policy import DEFAULT_PLANNING_PROMPT
        for marker in ('写作阶段：', '记忆阶段：', '审核阶段：', '修改阶段：', '生成、整章修订或审核返回的 JSON'):
            self.assertNotIn(marker, DEFAULT_PLANNING_PROMPT)
        with patch.object(self.provider, '_request', return_value=({}, {})) as request:
            for field in ('all', 'title', 'genre', 'theme', 'conflict'):
                self.provider.ideate({'volume_count': 1}, field, 'seed')
                system = request.call_args.args[0]
                for prompt in (SPECS['language'][1], DEFAULT_PROSE_PROMPT, DEFAULT_EMOTION_PROMPT):
                    self.assertEqual(system.count(prompt), 1)
                for kind in ('review', 'memory', 'revision'):
                    self.assertNotIn(SPECS[kind][1], system)


if __name__ == '__main__':
    unittest.main()
