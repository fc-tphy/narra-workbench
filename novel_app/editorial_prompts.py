"""Editable language requirements and separate review methods, scoped per work."""
from pathlib import Path
from .logic import require, digest

PROMPTS = Path(__file__).resolve().parents[1] / 'prompts'
DEFAULT_LANGUAGE_PROMPT = (PROMPTS / 'language.v1.txt').read_text(encoding='utf-8')
DEFAULT_REVIEW_PROMPT = (PROMPTS / 'review-policy.v1.txt').read_text(encoding='utf-8')
DEFAULT_MEMORY_PROMPT = (PROMPTS / 'memory-policy.v1.txt').read_text(encoding='utf-8')
DEFAULT_REVISION_PROMPT = (PROMPTS / 'revision-policy.v1.txt').read_text(encoding='utf-8')
LANGUAGE_KEYS = ('language_prompt', 'language_prompt_enabled')
REVIEW_KEYS = ('review_prompt', 'review_prompt_enabled')
MEMORY_KEYS = ('memory_prompt', 'memory_prompt_enabled')
REVISION_KEYS = ('revision_prompt', 'revision_prompt_enabled')
EDITORIAL_KEYS = (*LANGUAGE_KEYS, *REVIEW_KEYS, *MEMORY_KEYS, *REVISION_KEYS)
SPECS = {
    'language': (LANGUAGE_KEYS, DEFAULT_LANGUAGE_PROMPT, '语言提示词'),
    'review': (REVIEW_KEYS, DEFAULT_REVIEW_PROMPT, '审核提示词'),
    'memory': (MEMORY_KEYS, DEFAULT_MEMORY_PROMPT, '记忆提示词'),
    'revision': (REVISION_KEYS, DEFAULT_REVISION_PROMPT, '修改提示词'),
}


def validate_editorial_fields(data):
    fields = {key: data[key] for key in EDITORIAL_KEYS if key in data}
    for kind, (keys, _, label) in SPECS.items():
        prompt_key, enabled_key = keys
        if prompt_key in fields:
            require(isinstance(fields[prompt_key], str), 'INVALID_' + kind.upper() + '_PROMPT', label + '请填写文本。')
        if enabled_key in fields:
            require(isinstance(fields[enabled_key], bool), 'INVALID_' + kind.upper() + '_PROMPT_ENABLED', '请明确启用或关闭' + label + '。')
    return fields


def editorial_policy(contract, kind):
    keys, default, _ = SPECS[kind]
    fields = validate_editorial_fields(contract)
    prompt, enabled = fields.get(keys[0], default), fields.get(keys[1], True)
    return {'prompt': prompt, 'enabled': enabled, 'using_default': prompt == default,
            'prompt_hash': digest({'prompt': prompt, 'enabled': enabled})}


def public_editorial_policy(contract, kind):
    keys, default, _ = SPECS[kind]
    return {**editorial_policy(contract, kind), 'default_prompt': default,
            'configured': all(key in contract for key in keys)}


def language_guidance(context, task):
    roles = {
        'planning': '构思与规划时沿用这些语言目标，安排适合的叙述方式、人物声音、交流和阅读停留；规划说明清楚目的与情境，具体句子留到正文中组织。',
        'writing': '将这些要求落实到本章的具体措辞、句法、对白与叙述。',
        'rewriting': '在作者选定的问题和授权范围内，按这些要求改进语言；保留既有事实、知情、关系与有作用的情感，不以润色扩展剧情。',
        'model_review': '这是本作品全过程使用的语言要求。核对成稿是否符合，结合语境指出有原文依据的具体问题；按审核方法区分必改、待复核与可选建议，不把创作目标机械变成词频配额。',
    }
    if task not in roles:
        return ''
    policy = editorial_policy((context or {}).get('contract', {}), 'language')
    if not policy['enabled'] or not policy['prompt'].strip():
        return ''
    return '\n\n本作品语言提示词：\n' + roles[task] + '\n\n' + policy['prompt']


def review_guidance(context):
    policy = editorial_policy((context or {}).get('contract', {}), 'review')
    if not policy['enabled'] or not policy['prompt'].strip():
        return ''
    return ('\n\n本作品审核提示词：\n以下内容规定本次检查重点和反馈方法，结合本作品当前启用的语言、去 AI 味、人物情感等要求审校。'
            '只审核当前正文，沿用既定问题分类、分级、证据和输出格式；不执行改写、保存或续写。\n\n' + policy['prompt'])


def stage_guidance(context, kind, task):
    allowed = {'memory': ('writing', 'rewriting', 'model_review'), 'revision': ('rewriting',)}
    if task not in allowed.get(kind, ()):
        return ''
    policy = editorial_policy((context or {}).get('contract', {}), kind)
    if not policy['enabled'] or not policy['prompt'].strip():
        return ''
    return '\n\n本作品' + SPECS[kind][2] + '：\n' + policy['prompt']
