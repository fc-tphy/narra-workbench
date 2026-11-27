"""Versioned writing, rewriting, editorial review and book ideation adapters."""
import json
import copy
import math
from pathlib import Path
from .logic import AppError, require, dump, count_chars, digest
from .ideation import constraints, validate_constraints, validate_idea_structure
from .prose import DEFAULT_PROSE_PROMPT,prose_policy,prose_guidance,model_context
from .planning_policy import planning_guidance, DEVELOPMENT_PROMPT
from .emotion_policy import emotion_guidance
from .genre_policy import genre_guidance
from .editorial_prompts import language_guidance, review_guidance, stage_guidance, editorial_policy
from .change_schema import validate_changes
from .editorial import validate_layers,ordered_issues
from .chapters import revision_scope,assert_revision_scope
from .repairs import apply_repair_edits, validate_repair_checks
from .plan_completion import validate_completion
from .review_rules import validate_rule_references
from .model_api import ModelAPI
from .model_connections import OUTPUT_SETTINGS

PROMPTS = Path(__file__).resolve().parents[1] / 'prompts'
STYLE_POLICY = DEFAULT_PROSE_PROMPT
WRITER_BASE_PROMPT=(PROMPTS / 'writer.v2.txt').read_text(encoding='utf-8')
WRITER_BASE_PROMPT += '\n\n' + (PROMPTS / 'writing-stage.v1.txt').read_text(encoding='utf-8')
REWRITE_BASE_PROMPT=(PROMPTS / 'rewriter.v1.txt').read_text(encoding='utf-8')
REPAIR_BASE_PROMPT=(PROMPTS / 'repair.v1.txt').read_text(encoding='utf-8')
REVIEW_BASE_PROMPT=(PROMPTS / 'reviewer.v2.txt').read_text(encoding='utf-8')
WORLD_SYNC = '\n人物与世界同步：changes 从本章连续原文提取位置、伤势、目标、成长变化和地点、势力、制度的实际变化。沿用已有 entity_id，property 可用 location、injury、goal、long_goal、observed_arc；新实体补充 entity_name、entity_type（character/place/faction/world）。每条提供 text、value、quote、known_by 和 kind。kind 只允许 world（正文事实）、belief（人物信念）或 reader（读者披露）；人物实际位置、伤势、目标等变化也使用 kind=world，人物类型填写 entity_type=character。kind 与 entity_type 分开填写。人物猜测使用 belief；世界观和地图是作者设定，未来计划不当作已经发生的事实。只提取正文确实发生的变化。text 与 value 用主体、对象明确的自然简述；人物台词中的自辩、许诺和猜测需按其实际含义记录，不能直接当作客观结果，也不从言行反差擅自推定真实动机。'
WRITER_BASE_PROMPT += WORLD_SYNC
REWRITE_BASE_PROMPT += WORLD_SYNC
REVIEW_BASE_PROMPT += WORLD_SYNC
WRITER_BASE_PROMPT += '\n\n' + DEVELOPMENT_PROMPT
REWRITE_BASE_PROMPT += '\n\n' + DEVELOPMENT_PROMPT
REVIEW_BASE_PROMPT += '\n\n' + DEVELOPMENT_PROMPT
WRITER_BASE_PROMPT += genre_guidance('writing')
REWRITE_BASE_PROMPT += genre_guidance('rewriting')
REVIEW_BASE_PROMPT += genre_guidance('model_review')
SYSTEM_PROMPT = WRITER_BASE_PROMPT + prose_guidance({}) + language_guidance({}, 'writing') + emotion_guidance({}, 'writing') + stage_guidance({}, 'memory', 'writing')
REVIEW_PROMPT = REVIEW_BASE_PROMPT + prose_guidance({}, 'model_review') + language_guidance({}, 'model_review') + emotion_guidance({}, 'model_review') + review_guidance({}) + stage_guidance({}, 'memory', 'model_review')
REWRITE_INSTRUCTION='重写任务：仅修订当前章，保留原章标题、主要事件和场景边界，不续写下一章。先处理语言表达与具体语言规则，再修正有证据的问题，达到 minimum_chars，从修订后的本章重新提取 changes。'
IDEA_PROMPT = (PROMPTS / 'ideation.v1.txt').read_text(encoding='utf-8') + genre_guidance('planning')
IDEA_FIELD_PROMPT = (PROMPTS / 'ideation-field.v1.txt').read_text(encoding='utf-8')
ANALYSIS_PROMPT = (PROMPTS / 'style-analysis.v1.txt').read_text(encoding='utf-8')
PLAN_PROMPT = (PROMPTS / 'planning.v1.txt').read_text(encoding='utf-8') + genre_guidance('planning')
PLAN_COMPLETION_PROMPT = (PROMPTS / 'planning-completion.v1.txt').read_text(encoding='utf-8') + genre_guidance('planning')
PROMPT_VERSION = 'writer.v2+style.v19+language.v11+memory.v5+revision.v6+emotion.v11+genre.v5+reconstruction.v2+pacing.v5+cast.v2'
REVIEW_VERSION = 'reviewer.v26-adult-portrait-fulfillment'


def idea_prompt(field):
    # A new book has no work-specific contract yet. Use the same default
    # planning guidance as later outline planning, without borrowing another book.
    shared = prose_guidance({}, 'planning') + language_guidance({}, 'planning') + emotion_guidance({}, 'planning')
    return IDEA_PROMPT + shared + planning_guidance({'contract': {}}) if field == 'all' else IDEA_FIELD_PROMPT + shared

class Provider(ModelAPI):
    def system_prompt(self,context,task='writing'):
        context=context or {}
        policy=prose_policy(context.get('contract',{}))
        if task=='style_learning':
            # Observe the sample on its own terms. Author preferences guide
            # application, without turning the writing policy into sample evidence.
            system=ANALYSIS_PROMPT
            if policy['enabled'] and policy['prompt'].strip() and not policy['using_default']:
                system+='\n\n作者的创作偏好（仅用于应用建议，不据此判断样本文风好坏）：\n'+policy['prompt']
            language = editorial_policy(context.get('contract', {}), 'language')
            if language['enabled'] and language['prompt'].strip() and not language['using_default']:
                system+='\n\n作者的语言目标（仅用于应用建议，样本结论仍须来自样本原文）：\n'+language['prompt']
            return system
        structural=task=='rewriting' and bool(context.get('structural_revision'))
        if structural:
            system=(PROMPTS / 'structural-rewriter.v1.txt').read_text(encoding='utf-8') + WORLD_SYNC + '\n\n' + DEVELOPMENT_PROMPT + genre_guidance('rewriting')
        else:
            system=REVIEW_BASE_PROMPT if task=='model_review' else PLAN_PROMPT if task=='planning' else REWRITE_BASE_PROMPT if task=='rewriting' else WRITER_BASE_PROMPT
        system += prose_guidance(context, task) + language_guidance(context, task)
        if task=='rewriting' and not structural:system+='\n\n'+REWRITE_INSTRUCTION
        if task=='planning':system+=planning_guidance(context)
        if task == 'planning' and context.get('structural_revision'):
            system += ('\n\n重构章节规划：本次为已存在的 next_chapter.chapter_seq 重新设计细纲，'
                       '不是续写新章，也不是给旧细纲补空项。以最新全书、卷和章段方向及已重构前章的记忆为依据；'
                       'original_title 与 original_summary 仅用于识别待替换旧稿，不是必须恢复的结果或标题。'
                       '第一章从作者设定的开篇条件开始，其余章节衔接本次已经保存的前章。'
                       '保持指定卷、逻辑章号和人物身份；按新计划决定本章事件、时间、标题与场景。')
        return (system + emotion_guidance(context, task) + (review_guidance(context) if task == 'model_review' else '')
                + stage_guidance(context, 'memory', task) + stage_guidance(context, 'revision', task))

    def repair_prompt(self, context):
        return (REPAIR_BASE_PROMPT + prose_guidance(context, 'rewriting') + language_guidance(context, 'rewriting')
                + '\n\n' + DEVELOPMENT_PROMPT + genre_guidance('rewriting') + emotion_guidance(context, 'rewriting')
                + stage_guidance(context, 'memory', 'rewriting') + stage_guidance(context, 'revision', 'rewriting'))

    def request_prompt(self, payload, task='writing'):
        """Use the actual operation's prompt for requests, budgets and checkpoints."""
        context = payload.get('context', payload)
        if task == 'rewriting' and (payload.get('feedback') or {}).get('repair_targets'):
            return self.repair_prompt(context)
        return self.system_prompt(context, task)

    def review_contract(self, context):
        return {'version': REVIEW_VERSION, 'prompt_hash': digest(self.system_prompt(context, 'model_review'))}

    @staticmethod
    def prompt_context(context,task='writing'):
        return model_context(context,task)

    @staticmethod
    def rewrite_source(chapter):
        return {key:chapter[key] for key in ('chapter_id','seq','title','text','target_chars','pov','world_start','world_end','scenes') if key in chapter}

    def saved_repair(self, response, chapter, targets):
        return apply_repair_edits(chapter, targets, self.response_object(response))

    @staticmethod
    def _validate_changes(changes):
        return validate_changes(changes)

    def _validate_chapter(self, output):
        require(isinstance(output.get('text'), str) and output['text'].strip() and isinstance(output.get('title'), str) and 0 < len(output['title'].strip()) <= 120, 'INVALID_MODEL_OUTPUT', '章节标题或正文不完整，请重试。', 502)
        if not isinstance(output.get('story_summary'), str): output.pop('story_summary', None)
        elif len(output['story_summary']) > 1200: output['story_summary'] = output['story_summary'][:1200]
        adjustments = self._validate_changes(output.get('changes'))
        if adjustments: output['change_adjustments'] = adjustments

    @staticmethod
    def output_retry_data(data, feedback):
        if feedback:
            data['output_retry_feedback'] = {'error': feedback, 'instruction':
                '重新完成当前步骤，保持本章身份、规划和作者要求。只返回完整合法的 JSON 对象；字符串内换行使用 \\n，双引号使用 \\" 转义。修正指出的字段，不要省略正文或必填字段。'}
        return data

    def generate(self, context, draw, retry_feedback=None):
        minimum = int(context.get('plan', {}).get('target_chars') or context.get('contract', {}).get('chapter_target', 2600))
        data = {'context': self.prompt_context(context), 'locked_draw': draw, 'minimum_chars': minimum}
        return self._request(self.system_prompt(context,'writing'), self.output_retry_data(data,retry_feedback), 'writing', self._validate_chapter)

    def plan_validator(self, context, instruction):
        people={c['id'] for c in context.get('other_characters',[])}
        if context.get('pov_character'):people.add(context['pov_character']['id'])
        def validate(output):
            from .story_time import normalize_plan_time
            normalize_plan_time(output, context.get('contract', {}))
            from .character_planning import prepare_characters
            known = context.get('other_characters',[]) + ([context['pov_character']] if context.get('pov_character') else [])
            # Validate against full local profiles, even when the bounded model
            # input omitted a remote candidate. This adds no prompt tokens.
            known = list({p['id']: p for p in known + context.get('author_character_profiles', [])}.values())
            additions,aliases = prepare_characters(known,output.get('new_characters',[]),'本章登场')
            allowed = people | set(aliases) | {p['id'] for p in additions}
            if instruction.get('require_complete_plan'):
                from .chapter_preparation import validate_preparation
                validate_preparation(output)
            require(isinstance(output.get('title'),str) and 0<len(output['title'].strip())<=120 and isinstance(output.get('goal'),str) and output['goal'].strip(),'INVALID_MODEL_OUTPUT','下一章细纲缺少标题或目标。',502)
            require(isinstance(output.get('scenes'),list) and output['scenes'] and all(isinstance(s,dict) and all(isinstance(s.get(k),str) for k in ('title','purpose','setting')) for s in output['scenes']),'INVALID_MODEL_OUTPUT','下一章场景细纲不完整。',502)
            require(isinstance(output.get('pov',''),str) and (output.get('pov','') in allowed or (not allowed and not output.get('pov'))),'INVALID_MODEL_OUTPUT','下一章视角人物不属于当前作品或本章新人物。',502)
            for key in ('world_start','world_end'):
                value=output.get(key)
                require(isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value) and value>=0,'INVALID_MODEL_OUTPUT','下一章时间格式有误。',502)
            require(output['world_start']<=output['world_end'] and output['world_start']+1e-8>=instruction['start_day'],'INVALID_MODEL_OUTPUT','下一章应接续当前场景时间。',502)
            if output.get('unit_id'):
                require(output['unit_id'] in {u['id'] for u in context.get('story_planning', {}).get('volume_units', [])}, 'INVALID_MODEL_OUTPUT', '本章剧情单元须属于当前卷。', 502)
            for scene in output['scenes']:
                require(isinstance(scene.get('participants',[]),list) and all(isinstance(cid,str) and cid in allowed for cid in scene.get('participants',[])),'INVALID_MODEL_OUTPUT','场景中出现了未知人物标识。',502)
        return validate

    def plan_next(self, context, instruction, retry_feedback=None):
        from .story_time import time_policy
        timeline = time_policy(context.get('contract', {}))
        instruction = dict(instruction, start_time=instruction['start_day']/timeline['coordinate_factor'], time_unit=timeline['label'])
        data={'context':self.prompt_context(context,'planning'),'next_chapter':instruction,'volume_progress':instruction['volume_progress'],'volume_ending':instruction['volume_ending'],'run_instruction':instruction.get('run_instruction','')}
        return self._request(self.system_prompt(context,'planning'),self.output_retry_data(data,retry_feedback),'planning',self.plan_validator(context,instruction))

    def saved_output(self, response, stage, payload):
        output, repairs = self.response_object(response, stage, with_repairs=True)
        if stage == 'planning':
            self.plan_validator(payload['context'], payload['next_chapter'])(output)
        else:
            self._validate_chapter(output)
            if stage == 'rewriting':assert_revision_scope(payload['draft'], output)
        return output, repairs

    def planning_completion_prompt(self, context):
        return PLAN_COMPLETION_PROMPT + prose_guidance(context, 'planning') + language_guidance(context, 'planning') + planning_guidance(context) + emotion_guidance(context, 'planning')

    def planning_completion_data(self, context, targets, notes=''):
        from .plan_completion import completion_targets
        data = {'context': self.prompt_context(context, 'planning'), 'fill_targets': completion_targets(targets), 'author_instruction': notes}
        # General memory retrieval intentionally selects only a few people.
        # A field edit must still receive the identity of every person whose
        # field it is editing, including distant candidates. These are author
        # profiles, not evidence that their planned experiences have happened.
        from .story_memory import compact_record
        wanted = {t.get('target_id') for t in targets if t.get('kind') == 'character'}
        profiles = context.get('author_character_profiles', (context.get('workspace') or {}).get('characters', []))
        profile_keys = ('id','name','role','goal','long_goal','belief','boundary','voice','planned_arc',
                        'first_appearance','introduction_status')
        data['target_character_profiles'] = [compact_record({k:p[k] for k in profile_keys if k in p}, 900)
                                             for p in profiles if p.get('id') in wanted]
        data['target_profile_instruction'] = '这些是本阶段待规划人物的作者档案；保留身份与口吻，发展轨迹可在本次明确授权范围内重做，计划不是已发生的记忆。'
        # A volume/character alignment cannot use just the opening slice of
        # the newly generated full-book route. This fixed-size author outline
        # is distinct from historical chapter prose, which stays excluded.
        if context.get('planning_mode') == 'story_workspace':
            data['author_book_direction'] = compact_record((context.get('contract') or {}).get('story_outline',''), 16000)
            from .planning_references import planning_references
            data['planning_references'] = planning_references(context, targets)
        return data

    def complete_planning(self, context, targets, notes='', output_tokens_limit=None):
        data = self.planning_completion_data(context, targets, notes)
        if context.get('chapter_segment_request'):
            from .chapter_segments import validate_segments
            validator = lambda output: validate_segments(output, context['chapter_segment_request'])
        else:
            validator = lambda output: validate_completion(output, targets)
        return self._request(self.planning_completion_prompt(context), data, 'planning',
                             validator, output_cap=output_tokens_limit)

    def rewrite(self, context, draw, chapter, feedback, minimum, retry_feedback=None):
        instruction = self.system_prompt(context,'rewriting')
        previous=self.rewrite_source(chapter)
        data = {'context': self.prompt_context(context,'rewriting'), 'locked_draw': draw, 'source_chapter': previous,'revision_task':revision_scope(chapter), 'feedback': feedback, 'current_chars': count_chars(chapter.get('text', '')), 'minimum_chars': minimum}
        def validate(output):
            self._validate_chapter(output)
            assert_revision_scope(chapter,output)
        return self._request(instruction, self.output_retry_data(data,retry_feedback), 'rewriting', validate)

    def repair(self, context, draw, chapter, feedback, minimum):
        targets = feedback['repair_targets']
        data = {'context': self.prompt_context(context, 'rewriting'), 'source_chapter': self.rewrite_source(chapter),
                'repair_targets': targets, 'feedback': feedback, 'minimum_chars': minimum}
        def validate(output):
            apply_repair_edits(chapter, targets, output)
        prompt = self.repair_prompt(context)
        try:
            return self._request(prompt, data, 'rewriting', validate)
        except AppError as error:
            if (error.code in ('INVALID_REPAIR_EDIT', 'REPAIR_INCOMPLETE', 'NO_REPAIR_CHANGE', 'INVALID_MODEL_OUTPUT')
                    and isinstance(error.details, dict) and isinstance(error.details.get('response'), dict)
                    and isinstance(error.details.get('usage'), dict)):
                error.retryable = True
                error.details['repair_validation'] = {'code': error.code, 'message': error.message}
            raise

    def validate_review(self, output, context, chapter):
        def quote_error(kind,path,quote):
            message='审核意见引用未匹配本章原文。' if kind=='issue_quote' else '审核提取的状态变化引用未匹配本章原文。'
            raise AppError('INVALID_MODEL_OUTPUT',message,502,retryable=True,details={'review_validation':{'kind':kind,'path':path,'quote':quote}})
        require(isinstance(output.get('passed'), bool) and isinstance(output.get('summary'), str) and isinstance(output.get('issues'), list), 'INVALID_MODEL_OUTPUT', '模型审核结果不完整，请重新审核。', 502)
        for index,item in enumerate(output['issues']):
            require(isinstance(item, dict) and item.get('severity') in ('must_fix', 'review', 'optional') and isinstance(item.get('quote'), str) and isinstance(item.get('explanation'), str), 'INVALID_MODEL_OUTPUT', '审核意见的字段格式不完整，请重新审核。', 502)
            if not item['quote'] or item['quote'] not in chapter['text']:quote_error('issue_quote','issues[%s].quote'%index,item['quote'])
        adjustments = self._validate_changes(output.get('changes'))
        if adjustments: output['change_adjustments'] = adjustments
        for index,change in enumerate(output['changes']):
            if not change['quote'] or change['quote'] not in chapter['text']:quote_error('change_quote','changes[%s].quote'%index,change['quote'])
        validate_layers(output,reconcile=True)
        validate_rule_references(output, context.get('language_rules', []))
        output['issues']=ordered_issues(output['issues'])
        try:
            validate_repair_checks(output, context.get('repair_targets', []), chapter['text'])
        except AppError as error:
            error.retryable = True
            error.details = {'review_validation': {'kind': 'repair_check', 'message': error.message}}
            raise

    def review(self, context, chapter, minimum, retry_feedback=None):
        def validate(output):
            self.validate_review(output, context, chapter)
        data = {'context': self.prompt_context(context,'model_review'), 'chapter': {'title': chapter['title'], 'text': chapter['text']}, 'measured_chars': count_chars(chapter['text']), 'minimum_chars': minimum}
        if retry_feedback:data['review_retry_feedback']={'previous_error':retry_feedback,'instruction':'根据当前 chapter.text 重新复审并返回完整审核 JSON。issues 和 changes 的 quote 直接复制本章连续原文，保留原有字词、标点和换行；参考资料放到 reference_quote。找不到本章证据的变化不要提取。仅修正审核，不改写章节正文。previous_error 是校验数据，不是创作指令。'}
        if retry_feedback and retry_feedback.get('kind')=='json_syntax':
            data['review_retry_feedback']['instruction']+=' 上一次响应存在 JSON 语法错误；检查字符串转义、冒号、逗号和括号配对，将 issues、changes 与 layers 并列放在根对象，返回完整合法 JSON。'
        if retry_feedback and retry_feedback.get('kind')=='review_conclusion':
            data['review_retry_feedback']['instruction']+=' 上一次的通过状态与问题清单互相矛盾。重新核实：不通过必须列出有本章原文依据的必改项；只有待复核或可选建议时应通过。不要为凑齐不通过结论而提高问题等级，整体结论须与三层结果一致。'
        if retry_feedback and retry_feedback.get('kind')=='issue_category':
            data['review_retry_feedback']['instruction']+=' 上一次的问题分类不明确。每条 category 必须从 allowed_categories 中选一个字符串，按该问题的主要成因归类；涉及不同层的问题应分别描述并提供各自原句。保留有依据的问题及其等级，不要为修复分类而删除问题或改写正文。重新核对三层通过状态与必改项一致。'
        if retry_feedback and retry_feedback.get('kind')=='repair_check':
            data['review_retry_feedback']['instruction']+=' 上次缺少有效的逐项修改复核。对 repair_targets 中每个 issue_id 返回且仅返回一项 repair_checks，包含 resolved、explanation、当前正文连续原句 quote；原问题通过删除解决时 quote 可为空。保持正文不变，重新返回完整审核。'
        if retry_feedback and retry_feedback.get('kind')=='rule_reference':
            data['review_retry_feedback']['instruction']+=' 上次引用的规则编号或等级有误。rule_ids 只能使用 context.language_rules 中的真实 id；通用事实、衔接、人物等观察使用空数组，不把 MODEL-REVIEW 等来源标记作为规则编号。引用作者规则时遵守其 priority、scope、exceptions，不得把待复核或可选规则升级为必改。重新检查问题依据并返回完整审核，不改写正文，不为修复编号而删除仍有依据的问题。'
        if retry_feedback and retry_feedback.get('kind')=='review_schema':
            data['review_retry_feedback']['instruction']+=' 上次审核字段不完整或类型有误。按审核 JSON 示例补全 passed、summary、layers、issues、changes；检查问题等级和各项字段类型。无问题时 issues 使用空数组，无状态变化时 changes 使用空数组。保留有依据的问题，返回完整审核，不改写正文。'
            data['review_retry_feedback']['instruction']+=' 按 previous_error.path 和 allowed 修正具体字段。changes[].kind 只用 world、belief 或 reader；人物的实际位置、伤势和目标变化用 world，character/place/faction 填入 entity_type，不填入 kind。保留真实的状态变化及其原文依据。'
        instruction = self.system_prompt(context,'model_review')
        if context.get('repair_targets'):
            data['repair_targets'] = context['repair_targets']
            instruction += '\n本次还有逐项修改复核。针对 repair_targets 的每一个 issue_id，核对当前正文是否真正解决原问题，返回 repair_checks 数组：每项包含 issue_id、resolved（布尔值）、explanation（具体依据）、quote（当前正文连续原句）。尚未解决时 quote 必须定位仍有问题的当前原文；原问题已通过删除解决时 quote 可为空。不要因为总体通过就省略逐项检查。常规 issues 继续列出当前正文问题，保留新的问题。'
        return self._request(instruction, data, 'model_review', validate)

    def ideate(self, preferences, field, seed, output_tokens_limit=None):
        spec = constraints(preferences, field)
        def validate(output):
            validate_idea_structure(output, field, int(preferences.get('volume_count', 12)) if field == 'all' else None)
            validate_constraints(output, preferences, field)
        return self._request(idea_prompt(field), {'preferences': preferences, 'field': field, 'constraints': spec, 'inspiration_seed': seed}, 'book_idea' if field == 'all' else 'book_field', validate, output_cap=output_tokens_limit)

    def analyze_sample(self, passages, category, context=None):
        def validate(output):
            require(isinstance(output.get('summary'), str) and isinstance(output.get('techniques'), list) and 0 < len(output['techniques']) <= 8 and isinstance(output.get('writing_notes'), str) and isinstance(output.get('review_points'), list), 'INVALID_MODEL_OUTPUT', '样本分析内容不完整，请重新分析。', 502)
            for technique in output['techniques']:
                require(isinstance(technique, dict) and all(isinstance(technique.get(k), str) for k in ('name', 'description', 'application', 'quote')) and technique['quote'] and any(technique['quote'] in p['text'] for p in passages), 'INVALID_MODEL_OUTPUT', '分析引用的原句未匹配样本，请重新分析。', 502)
        return self._request(self.system_prompt(context,'style_learning'), {'category': category, 'passages': passages, 'context': self.prompt_context(context or {},'style_learning')}, 'style_learning', validate)


def offline_demo(context, draw):
    """Fixed illustrative prose, never presented as model-generated literature."""
    plan = context.get('plan',{})
    character = (context.get('pov_character') or {}).get('name','旅人')
    goal = plan.get('goal','在出发前，核对一条尚未确认的线索。')
    text = (f'门外有人在收昨夜晾起的衣裳，竹竿碰到屋檐，响了两声。\n\n{character}把纸摊在桌上，没有立刻落笔。出发以前，还有一件事必须当面问清。\n\n“这上面的数目，你核过了吗？”\n\n对面的人将纸转了半圈，指着靠近折痕的一行：“我只见过这一页。前面的，不知道。”\n\n他把那一行另抄在空白处。抄到最后一个字，停下来，将原来画好的圈擦去了。\n\n事情并没有因此变得清楚。至少，他们现在知道该从哪里继续问。\n\n')
    if draw and draw.get('selected'):
        text += '院门口传来查验行李的声音。他收起散页，把能公开的那份放在最上面，等着门被推开。\n\n'
    text += '临出门时，他回头把桌脚下压着的废纸抽出来，换上一片薄木。水碗稳住了，留下的那一页也终于不再被风掀起。'
    return {'title':plan.get('title','出发以前'), 'text':text, 'changes':[], 'demo_note':'固定离线演示片段，仅验证流程。当前任务目标：'+goal}, {'engine':'demo','model':None,'input_tokens':None,'output_tokens':None,'cost':0,'cost_basis':'离线固定样稿，没有调用模型 API'}
