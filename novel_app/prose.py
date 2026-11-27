"""Per-work prose instructions with a backwards-compatible default."""
from pathlib import Path
import copy
from .logic import require,digest
from .planning_policy import PLANNING_KEYS
from .emotion_policy import EMOTION_KEYS
from .editorial_prompts import EDITORIAL_KEYS

DEFAULT_PROSE_PROMPT=(Path(__file__).resolve().parents[1]/'prompts/style.v1.txt').read_text(encoding='utf-8')
PROSE_KEYS=('anti_ai_prompt','anti_ai_enabled')


def validate_prose_fields(data):
    fields={k:data[k] for k in PROSE_KEYS if k in data}
    if 'anti_ai_prompt' in fields:require(isinstance(fields['anti_ai_prompt'],str),'INVALID_PROSE_PROMPT','去 AI 味提示词请填写文本。')
    if 'anti_ai_enabled' in fields:require(isinstance(fields['anti_ai_enabled'],bool),'INVALID_PROSE_ENABLED','请明确启用或关闭去 AI 味提示词。')
    return fields


def prose_policy(contract):
    fields=validate_prose_fields(contract)
    prompt=fields.get('anti_ai_prompt',DEFAULT_PROSE_PROMPT);enabled=fields.get('anti_ai_enabled',True)
    return {'prompt':prompt,'enabled':enabled,'using_default':prompt==DEFAULT_PROSE_PROMPT,'prompt_hash':digest({'prompt':prompt,'enabled':enabled})}


def public_prose_policy(contract):
    return {**prose_policy(contract),'default_prompt':DEFAULT_PROSE_PROMPT,'configured':all(key in contract for key in PROSE_KEYS)}


def prose_guidance(context, task='writing'):
    policy = prose_policy((context or {}).get('contract', {}))
    if not policy['enabled'] or not policy['prompt'].strip():
        return ''
    if task == 'model_review':
        lead = ('本作品去 AI 味要求（审核对照）：以下是构思、规划、写作与修改使用的同一套要求。'
                '结合当前正文检查实际表达，报告有原文依据的问题；按审核方法分级，不把全部创作建议机械判为必改。\n')
    elif not policy['using_default']:
        lead = ('作者设置的去 AI 味提示词：结合具体语言要求指导创作，优先尊重明确的作者偏好；'
                '既有事实、人物认知、时间、字数与输出范围继续有效。\n')
    else:
        lead = ''
    return '\n\n' + lead + policy['prompt']


def model_context(context,task='writing'):
    data=copy.deepcopy(context)
    data.pop('manifest', None)
    def strip_prompt_fields(value):
        if isinstance(value, dict):
            if isinstance(value.get('contract'), dict):
                for key in (*PROSE_KEYS, *PLANNING_KEYS, *EMOTION_KEYS, *EDITORIAL_KEYS): value['contract'].pop(key, None)
            for child in value.values(): strip_prompt_fields(child)
        elif isinstance(value, list):
            for child in value: strip_prompt_fields(child)
    # Whole-work planning also includes workspace.contract. Prompts belong in
    # the task's system message once, and disabled prompts must stay unsent.
    strip_prompt_fields(data)
    data['reference_instruction'] = '综合作者要求与本次选取的记忆。story_memory 来自当前分支已保存正文，历史正文不附带；人物状态按本章之前的记忆重建。known_by 限定人物认知。未来规划不是事实；后文摘要仅用于修订影响检查。未选入的记忆不代表从未发生，缺乏依据时标记待核实。规划与摘要用于理解事实和意图，不是正文句长、语气和对白的模板；人物说法、误信与客观事实需分别理解。'
    from .story_memory import bounded_context
    from .story_time import model_time
    data['timeline'] = model_time(data)
    return bounded_context(data, task)
