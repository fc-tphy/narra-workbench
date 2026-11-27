"""Author-editable emotional causality guidance, applied by task role."""
from pathlib import Path
from .logic import require, digest

DEFAULT_EMOTION_PROMPT = (Path(__file__).resolve().parents[1] / 'prompts/emotion.v1.txt').read_text(encoding='utf-8')
EMOTION_KEYS = ('emotion_prompt', 'emotion_prompt_enabled')
TASK_GUIDANCE = {
    'planning': '本次用于规划：在现有目标、场景、关系与后果字段中简要明确重要情感因果及交流目的，沿用已确认的人物经历，给理解与感受留出篇幅；不预制台词，不新增输出字段或机械安排每场情绪转折。',
    'writing': '本次用于写作：将人物的期待、判断、选择与后果自然融入本章事件、心理和对白，使清楚完整的语言、适合人物的语气与阅读停留承载这些感受；回应实际发生的交流，遵循当前视角认知、人物状态和已确认事实，不在正文罗列规范标签。',
    'rewriting': '本次用于修改：仅处理作者选定的问题和授权范围。结合原文补足必要的情感因果，不以增加情绪词或动作代替修正。仅允许语言修改时保留剧情、关系、经历和人物情绪；无法局部解决的结构问题留给作者决定，不据此扩大修改范围。',
    'model_review': '本次仅审核成稿：以下规范是人物情感专项检查依据，不是改写指令。保持语言、人物与场景、事实与衔接三层顺序，语言仍第一优先。'
        '分别检查情感因果是否建立、语言是否让感受可读，保留有作用的心理和阅读缓冲。说明问题属于正文表达不足，还是动机、关系、场景尚未建立。表达问题使用现有 language/style 分类；人物情感因果使用 character/narrative，无法局部解决的结构问题使用 structure；情感因果和结构问题均归入人物与场景层。'
        '每条问题引用当前 chapter.text 的实际原句，解释缺失环节与对理解或行动的影响，已有铺垫可引用 reference_quote。不要发明 emotion 分类或规则编号；rule_ids 仅使用 language_rules 中真实存在的 id，否则用空数组。'
        '遵循原有 must_fix/review/optional 分级，须由作者决定的结构取舍和证据不足的问题列为 review，可选改进列为 optional；不能仅因没有悲伤、反省、心理段落或情绪转折判为必改。'
        '不新增情感评分或额外输出格式，不改写正文，不捏造原文没有的人物经历；对有内容的直接心理叙述、果断或冷漠的选择按具体人物和语境判断。',
}


def validate_emotion_fields(data):
    fields = {key: data[key] for key in EMOTION_KEYS if key in data}
    if 'emotion_prompt' in fields:
        require(isinstance(fields['emotion_prompt'], str), 'INVALID_EMOTION_PROMPT', '人物情感描写提示词请填写文本。')
    if 'emotion_prompt_enabled' in fields:
        require(isinstance(fields['emotion_prompt_enabled'], bool), 'INVALID_EMOTION_PROMPT_ENABLED', '请明确启用或关闭人物情感描写提示词。')
    return fields


def emotion_policy(contract):
    fields = validate_emotion_fields(contract)
    prompt = fields.get('emotion_prompt', DEFAULT_EMOTION_PROMPT)
    enabled = fields.get('emotion_prompt_enabled', True)
    return {'prompt': prompt, 'enabled': enabled, 'using_default': prompt == DEFAULT_EMOTION_PROMPT,
            'prompt_hash': digest({'prompt': prompt, 'enabled': enabled})}


def public_emotion_policy(contract):
    return {**emotion_policy(contract), 'default_prompt': DEFAULT_EMOTION_PROMPT,
            'configured': all(key in contract for key in EMOTION_KEYS)}


def emotion_guidance(context, task):
    if task not in TASK_GUIDANCE:
        return ''
    policy = emotion_policy((context or {}).get('contract', {}))
    if not policy['enabled'] or not policy['prompt'].strip():
        return ''
    return '\n\n人物情感描写要求：\n' + TASK_GUIDANCE[task] + '\n\n' + policy['prompt']
