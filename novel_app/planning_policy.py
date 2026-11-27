"""Versioned per-work guidance for planning, separate from prose and review."""
from pathlib import Path
from .logic import require, digest

DEVELOPMENT_PROMPT = (Path(__file__).resolve().parents[1] / 'prompts/development.v1.txt').read_text(encoding='utf-8')
# Phase-specific prose/review/memory/revision execution lives in its own module.
DEFAULT_PLANNING_PROMPT = (Path(__file__).resolve().parents[1] / 'prompts/planning-policy.v1.txt').read_text(encoding='utf-8') + '\n\n' + DEVELOPMENT_PROMPT
PLANNING_KEYS = ('planning_prompt', 'planning_prompt_enabled')


def validate_planning_fields(data):
    fields = {key: data[key] for key in PLANNING_KEYS if key in data}
    if 'planning_prompt' in fields:
        require(isinstance(fields['planning_prompt'], str), 'INVALID_PLANNING_PROMPT', '规划提示词请填写文本。')
    if 'planning_prompt_enabled' in fields:
        require(isinstance(fields['planning_prompt_enabled'], bool), 'INVALID_PLANNING_PROMPT_ENABLED', '请明确启用或关闭规划提示词。')
    return fields


def planning_policy(contract):
    fields = validate_planning_fields(contract)
    prompt = fields.get('planning_prompt', DEFAULT_PLANNING_PROMPT)
    enabled = fields.get('planning_prompt_enabled', True)
    return {'prompt': prompt, 'enabled': enabled, 'using_default': prompt == DEFAULT_PLANNING_PROMPT,
            'prompt_hash': digest({'prompt': prompt, 'enabled': enabled})}


def public_planning_policy(contract):
    return {**planning_policy(contract), 'default_prompt': DEFAULT_PLANNING_PROMPT,
            'configured': all(key in contract for key in PLANNING_KEYS)}


def planning_guidance(context):
    policy = planning_policy((context or {}).get('contract', {}))
    if not policy['enabled'] or not policy['prompt'].strip():
        return ''
    return ('\n\n作者设置的规划提示词：以下内容指导整体结构、人物登场、剧情推进、伏笔与节奏；'
            '与通用规划建议不同之处，以本节具体要求为准。结合本次规划指令，遵循已确认的正文事实、'
            '明确的作者安排、当前生成范围和输出结构。\n' + policy['prompt'])
