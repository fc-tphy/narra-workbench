"""Keep sample analysis, prose guidance and structural revision scopes separate."""
import copy
import json
import unittest

import test_prose_policy as fixture
from novel_app.emotion_policy import DEFAULT_EMOTION_PROMPT
from novel_app.genre_policy import GENRE_PROMPT
from novel_app.provider import ANALYSIS_PROMPT, WORLD_SYNC, REWRITE_INSTRUCTION
from novel_app.prose import DEFAULT_PROSE_PROMPT


PASSAGES = [{'text': '船进了港。她已经看见岸边等候的母亲。'}]
ANALYSIS = {
    'summary': '先交代抵达，再把注意转向人物。',
    'techniques': [{'name': '场景与目光', 'description': '由船到人。',
                    'application': '按视角人物的关注安排信息。', 'quote': '船进了港。'}],
    'writing_notes': '转接须符合实际视角。',
    'review_points': ['目光是否具有当前场景依据？'],
}


class PromptAlignmentTests(unittest.TestCase):
    def setUp(self):
        self.h = fixture.ProsePolicyTests(methodName='runTest')
        self.h.setUp()
        self.provider = self.h.provider

    def tearDown(self):
        self.h.tearDown()

    def learn(self, context):
        result, _ = self.h.invoke(
            lambda: self.provider.analyze_sample(PASSAGES, 'language', context),
            [copy.deepcopy(ANALYSIS)],
        )
        self.assertEqual(result, ANALYSIS)
        request = self.h.requests[-1]
        data = json.loads(request['messages'][1]['content'])
        self.assertEqual(data['passages'], PASSAGES)
        return request['messages'][0]['content'], data

    def test_learning_observes_the_sample_without_the_default_writing_manifesto(self):
        before = self.h.snap()
        context = self.h.context()
        original = copy.deepcopy(context)
        system, data = self.learn(context)
        self.assertEqual(system, ANALYSIS_PROMPT)
        for prompt in (DEFAULT_PROSE_PROMPT, DEFAULT_EMOTION_PROMPT, GENRE_PROMPT):
            self.assertNotIn(prompt, system)
            self.assertNotIn(prompt, json.dumps(data, ensure_ascii=False))
        self.assertEqual(context, original)
        self.assertEqual(self.h.snap()['branch']['head'], before['branch']['head'])
        self.assertEqual(self.h.snap()['state'], before['state'])
        self.assertEqual(self.h.worker.list_runs(self.h.pid, self.h.bid), [])

    def test_learning_preserves_custom_application_preferences_and_disabled_settings(self):
        custom = '用船工的口吻讲故事，保留停顿。'
        for prompt, enabled, expected in (
            (custom, True, custom), (custom, False, ''), ('', True, ''),
            (DEFAULT_PROSE_PROMPT, True, ''),
        ):
            with self.subTest(enabled=enabled, custom=prompt == custom, empty=not prompt):
                context = self.h.context()
                context['contract'].update(anti_ai_prompt=prompt, anti_ai_enabled=enabled)
                context['workspace'] = {'contract': copy.deepcopy(context['contract'])}
                context['language_rules'] = [{'id': 'dialogue', 'description': '对白写出人物身份'}]
                original = copy.deepcopy(context)
                system, data = self.learn(context)
                if expected:
                    self.assertEqual(system.count(expected), 1)
                    self.assertIn('仅用于应用建议', system)
                else:
                    self.assertEqual(system, ANALYSIS_PROMPT)
                self.assertNotIn(DEFAULT_PROSE_PROMPT, system)
                wire = json.dumps(data, ensure_ascii=False)
                self.assertNotIn(custom, wire)
                self.assertNotIn('anti_ai_prompt', wire)
                self.assertEqual(data['context']['language_rules'], context['language_rules'])
                self.assertEqual(context, original)

    def test_structural_rewrite_keeps_sync_guidance_and_author_policy_without_continuing(self):
        before = self.h.snap()
        custom = '作者要求：对白随关系变化，保留有内容的心理。'
        for fields, expected in (
            ({}, DEFAULT_PROSE_PROMPT),
            ({'anti_ai_prompt': custom}, custom),
            ({'anti_ai_prompt': custom, 'anti_ai_enabled': False}, ''),
            ({'anti_ai_prompt': ''}, ''),
        ):
            with self.subTest(fields=fields):
                context = self.h.context()
                context['contract'].update(fields)
                context['structural_revision'] = {'instruction': '按作者批准的新卷纲重构本章'}
                original = copy.deepcopy(context)
                chapter = copy.deepcopy(fixture.CHAPTER)
                result, _ = self.h.invoke(
                    lambda: self.provider.rewrite(context, None, chapter, '执行获批范围', 1),
                    [copy.deepcopy(chapter)],
                )
                request = self.h.requests[-1]
                system = request['messages'][0]['content']
                data = json.loads(request['messages'][1]['content'])
                for guidance in (WORLD_SYNC, GENRE_PROMPT, DEFAULT_EMOTION_PROMPT):
                    self.assertEqual(system.count(guidance), 1)
                self.assertNotIn(REWRITE_INSTRUCTION, system)
                if expected:
                    self.assertEqual(system.count(expected), 1)
                if expected != DEFAULT_PROSE_PROMPT:
                    self.assertNotIn(DEFAULT_PROSE_PROMPT, system)
                if expected != custom:
                    self.assertNotIn(custom, system)
                else:
                    self.assertIn('作者设置的去 AI 味提示词', system)
                self.assertNotIn('anti_ai_prompt', request['messages'][1]['content'])
                self.assertEqual(data['source_chapter']['text'], chapter['text'])
                self.assertEqual(data['source_chapter']['title'], chapter['title'])
                self.assertEqual(result['title'], chapter['title'])
                self.assertEqual(context, original)
                self.assertEqual(chapter, fixture.CHAPTER)
        self.assertEqual(self.h.snap()['branch']['head'], before['branch']['head'])
        self.assertEqual(self.h.snap()['state'], before['state'])
        self.assertEqual(self.h.worker.list_runs(self.h.pid, self.h.bid), [])


if __name__ == '__main__':
    unittest.main()
