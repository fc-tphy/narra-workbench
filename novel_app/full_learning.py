"""Read every extracted character, checkpoint each segment, then synthesize methods."""
import copy
import json
from .logic import dump, now, require
from .task_budget import merge_budget, refresh_budget
from .usage import aggregate_usage


def full_segments(text, size):
    return [{'index': i // size + 1, 'start': i, 'end': min(i + size, len(text)), 'text': text[i:i + size]}
            for i in range(0, len(text), size)]


class FullLearningMixin:
    def _sample_checkpoint(self, project_id, sample_id, payload):
        with self.store.transaction() as db:
            self.store.branch(db, project_id, payload['branch_id'])
            row = self.store.one(db, 'SELECT payload FROM style_samples WHERE id=? AND project_id=?', (sample_id, project_id))
            require(json.loads(row['payload']).get('processing_id') == payload.get('processing_id'), 'SAMPLE_REMOVED', '样本已开始另一轮处理，旧结果已停止。', 409)
            merge_budget(db, 'sample', sample_id, payload)
            changed = db.execute("UPDATE style_samples SET payload=?,status='analyzing',updated_at=? WHERE id=? AND status IN ('processing','analyzing')", (dump(payload), now(), sample_id)).rowcount
            require(changed, 'SAMPLE_REMOVED', '样本分析已停止。', 409)

    def _analyze_full(self, project_id, sample_id, category, payload):
        segments = full_segments(payload['text'], payload.get('segment_chars', 12000))
        learned = payload.setdefault('segment_analyses', [])
        context = self.store.context(project_id, payload['branch_id'])
        with self.provider.using_routes(payload.get('model_routes')):
            cfg = self.provider.config('style_learning')
            with self.provider.using_config('style_learning', cfg):
                self.provider.require_tasks(['style_learning'])
                def call(passages, instruction, summaries=None):
                    reference = copy.deepcopy(context)
                    reference['learning_instruction'] = instruction
                    if summaries is not None:
                        reference['segment_methods'] = summaries
                    reserve = self.provider.estimate({'category': category, 'passages': passages, 'context': self.provider.prompt_context(reference, 'style_learning')},
                                                     system=self.provider.system_prompt(reference, 'style_learning'), task='style_learning')
                    refresh_budget(self.store, 'sample', sample_id, payload)
                    spent = sum(a['usage'].get('cost') if a['usage'].get('cost') is not None else a.get('reservation', 0) for a in payload.get('attempts', []))
                    require(reserve is not None and spent + reserve <= payload['budget'], 'BUDGET_LIMIT_REACHED', '全文学习达到本次预算；已学分段保留，增加预算后继续。', 409)
                    payload.update(active_call=True, active_connection=self.provider.identity(cfg), active_reservation=reserve)
                    self._sample_checkpoint(project_id, sample_id, payload)
                    result, usage = self.provider.analyze_sample(passages, category, context=reference)
                    payload.setdefault('attempts', []).append({'usage': usage, 'reservation': reserve, 'created_at': now()})
                    payload.update(active_call=False, usage=aggregate_usage(payload))
                    return result
                for index in range(len(learned), len(segments)):
                    segment = segments[index]
                    payload['learning_progress'] = {'stage': 'reading', 'completed': index, 'total': len(segments), 'read_chars': segment['start'], 'total_chars': len(payload['text'])}
                    result = call([segment], '通读本分段的全部文字，如实分析所选类别的方法、实际效果与适用条件。结合上下文说明用词、语气、人物选择及阅读节奏，不只摘取孤立台词。引用来自样本；先描述样本方法，再结合作者偏好给出应用建议，不把偏好或任务提示词当成样本证据。')
                    learned.append(result)
                    payload['learning_progress'].update(completed=index+1, read_chars=segment['end'])
                    self._sample_checkpoint(project_id, sample_id, payload)
                # Reduce in bounded groups; every segment contributes, even for a long book.
                level = payload.setdefault('synthesis_level', copy.deepcopy(learned))
                completed = payload.setdefault('synthesis_done', [])
                while len(level) > 1:
                    groups = [level[i:i+8] for i in range(0, len(level), 8)]
                    for index in range(len(completed), len(groups)):
                        group = groups[index]
                        payload['learning_progress']['stage'] = 'synthesizing'
                        quotes = [{'text': technique['quote']} for analysis in group for technique in analysis['techniques']]
                        result = call(quotes, '综合 segment_methods 的所有分段结论，比较前中后期的变化、共性、适用情境与例外，形成全书可迁移的创作方法。保留分段分析中的上下文和条件，不把局部句式变成全书禁令或通用模板；作者偏好仅用于应用建议。引用从所附分析证据中选择，不能由结论反造原句。', group)
                        completed.append(result)
                        self._sample_checkpoint(project_id, sample_id, payload)
                    level = copy.deepcopy(completed)
                    payload['synthesis_level'] = level
                    completed = []; payload['synthesis_done'] = completed
                    self._sample_checkpoint(project_id, sample_id, payload)
                payload['learning_progress'].update(stage='completed', completed=len(segments), read_chars=len(payload['text']))
                return level[0], aggregate_usage(payload)
