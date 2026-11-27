"""Explicit field targets and fixed author preferences for book ideation."""
import math
import re
from .logic import require
from .world import validate_world

FIELD_NAMES = {'title':'书名','genre':'题材','theme':'核心主题','conflict':'核心冲突'}
BOOK_FIELDS = ('title','genre','theme','conflict','audience','pov','style')
GENRE_ALIASES = {
    '修仙': ('修仙','修真','仙侠'), '科幻': ('科幻',), '玄幻': ('玄幻',),
    '武侠': ('武侠',), '悬疑': ('悬疑','推理'), '言情': ('言情',),
    '历史': ('历史',), '恐怖': ('恐怖','惊悚'), '现实': ('现实主义','现实题材'),
}


def validate_idea_structure(output, field, volume_count=None):
    """Validate every field consumed by book creation, including optional containers."""
    require(isinstance(output, dict), 'INVALID_MODEL_OUTPUT', '构思内容需要是完整的对象。', 502)
    keys = BOOK_FIELDS if field == 'all' else (field,)
    require(all(isinstance(output.get(k), str) and output[k].strip() for k in keys),
            'INVALID_MODEL_OUTPUT', '构思内容不完整，请换一次灵感。', 502)
    for key in ('title', 'genre'):
        if key in output:
            require(isinstance(output[key], str) and len(output[key]) <= 120,
                    'INVALID_MODEL_OUTPUT', '请让模型生成简洁的书名与题材。', 502)
    if field != 'all':
        return

    def text_fields(record, fields, required=()):
        require(isinstance(record, dict), 'INVALID_MODEL_OUTPUT', '人物、分卷和场景需要逐项填写。', 502)
        for key in fields:
            if key in record and record[key] is None and key not in required:
                record[key] = ''
            require(isinstance(record.get(key, ''), str) and (key not in required or record.get(key, '').strip()),
                    'INVALID_MODEL_OUTPUT', '构思中的 %s 需要填写文字。' % key, 502)

    characters, volumes = output.get('characters'), output.get('volumes')
    require(isinstance(characters, list) and len(characters) >= 1,
            'INVALID_MODEL_OUTPUT', '人物构思不完整，请重试。', 502)
    for character in characters:
        text_fields(character, ('name', 'role', 'goal', 'long_goal', 'belief', 'location', 'injury', 'boundary', 'voice', 'planned_arc'), ('name',))
    require(isinstance(volumes, list) and 1 <= len(volumes) <= 50 and (volume_count is None or len(volumes) == volume_count),
            'INVALID_MODEL_OUTPUT', '分卷事件数量不匹配，请重新构思。', 502)
    for volume in volumes:
        from .chapter_segments import positive, validate_segments
        if 'chapter_count_estimate' in volume:
            require(positive(volume['chapter_count_estimate']), 'INVALID_MODEL_OUTPUT', '本卷预计章数请填写正整数。', 502)
        text_fields(volume, ('title', 'event_title', 'core_event', 'cause', 'participation', 'outcome', 'aftermath'), ('title', 'event_title', 'cause'))
        text_fields(volume, ('summary', 'opening', 'turning_point', 'character_arc', 'ending', 'handoff'))
        text_fields(volume, ('growth_plan', 'time_span', 'completion_criteria'))
        if 'units' in volume:
            require(isinstance(volume['units'],list),'INVALID_MODEL_OUTPUT','剧情单元需逐项填写。',502)
            for unit in volume['units']:
                text_fields(unit, ('title','goal','causal_reason','start_state','end_state','handoff','chapter_range','growth_plan','time_span','completion_criteria'), ('title','goal'))
            if any('chapter_start' in u or 'chapter_end' in u for u in volume['units']):
                total = volume.get('chapter_count_estimate')
                require(positive(total), 'INVALID_MODEL_OUTPUT', '有章段范围时请填写本卷预计章数。', 502)
                validate_segments({'summary':'新书章段', 'chapter_segments':volume['units']}, {'chapter_count':total,'existing_units':[]})
        if volume.get('unit') is not None:
            text_fields(volume['unit'], ('title', 'goal', 'causal_reason', 'start_state', 'end_state', 'handoff', 'chapter_range'), ('title',))
        day = volume.get('day')
        require(day is None or isinstance(day, (int, float)) and not isinstance(day, bool) and math.isfinite(day) and day >= 0,
                'INVALID_MODEL_OUTPUT', '分卷时间需要填写非负数字或留空。', 502)
    if output.get('world_rules') is None:
        output['world_rules'] = []
    if 'world_bible' in output or 'world_map' in output:
        validate_world(output.get('world_bible', {}), output.get('world_map', {'locations': [], 'routes': []}))
    text_fields(output, ('story_outline', 'ending'))
    require(isinstance(output['world_rules'], list) and all(isinstance(rule, str) for rule in output['world_rules']),
            'INVALID_MODEL_OUTPUT', '世界规则需要逐条填写文字。', 502)
    if output.get('opening') is None:
        output['opening'] = {}
    opening = output['opening']
    require(isinstance(opening, dict), 'INVALID_MODEL_OUTPUT', '开篇构思需要包含标题、目标和场景。', 502)
    if opening:
        text_fields(opening, ('title', 'goal'), ('title',))
        text_fields(opening, ('bridge_from', 'turning_point', 'result', 'next_hook', 'pacing', 'tension_curve', 'release', 'payoff', 'next_rhythm'))
        if opening.get('scenes') is None:
            opening['scenes'] = []
        require(isinstance(opening['scenes'], list), 'INVALID_MODEL_OUTPUT', '开篇场景需要逐项列出。', 502)
        for scene in opening['scenes']:
            text_fields(scene, ('title', 'purpose', 'setting'), ('title',))


def genre_tags(text):
    tags=[]
    for label,aliases in GENRE_ALIASES.items():
        for term in aliases:
            found=False
            for match in re.finditer(re.escape(term), text):
                before=text[max(0,match.start()-12):match.start()]
                if not re.search(r'(?:不喜欢|不看|不要|排除|避开|不写|非)[^，,。；;\n]{0,8}$',before):
                    found=True
                    break
            if found:
                tags.append(label)
                break
    return tags


def constraints(preferences, field):
    require(field in ('all',*FIELD_NAMES), 'INVALID_FIELD', '请选择书名、题材、核心主题、核心冲突或整套构思。')
    for key in BOOK_FIELDS:
        require(preferences.get(key) is None or isinstance(preferences[key],str), 'INVALID_IDEA_INPUT', '已填创作资料应为文本。')
    values={key:str(preferences.get(key) or '').strip() for key in BOOK_FIELDS}
    audience_tags=genre_tags(values['audience'])
    required=audience_tags or (genre_tags(values['genre']) if field!='genre' else [])
    adapt_genre=bool(audience_tags and values['genre'] and any(not any(a in values['genre'] for a in GENRE_ALIASES[tag]) for tag in audience_tags))
    fixed={key:value for key,value in values.items() if value and (field=='all' or key!=field)}
    if adapt_genre:
        fixed.pop('genre',None)
    generated=[key for key in BOOK_FIELDS if key not in fixed] if field=='all' else [field]
    return {'target_field':field,'fixed_fields':fixed,'generation_fields':generated,
            'required_genres':required,'genre_aliases':{tag:list(GENRE_ALIASES[tag]) for tag in required},
            'adapt_genre_to_audience':adapt_genre}


def validate_constraints(output, preferences, field):
    spec=constraints(preferences,field)
    if field!='all':
        require(set(output)=={field}, 'INVALID_MODEL_OUTPUT', '本次只生成%s，请让模型只返回这一项。' % FIELD_NAMES[field],502)
    else:
        for key,value in spec['fixed_fields'].items():
            require(output.get(key,'').strip()==value, 'IDEA_PREFERENCE_CHANGED', '模型改动了已填写的%s，本次结果未应用。请保留原设定重新构思。' % {'audience':'目标读者','pov':'叙述视角','style':'语言要求',**FIELD_NAMES}[key],502)
    if field in ('all','genre'):
        genre=output.get('genre','')
        for tag in spec['required_genres']:
            require(any(alias in genre for alias in GENRE_ALIASES[tag]), 'IDEA_GENRE_MISMATCH', '本次题材偏离了已填写的%s方向，结果未应用。请按现有读者与题材重新生成。' % tag,502)
        if field=='all' and '修仙' in spec['required_genres']:
            story=' '.join(str(output.get(k,'')) for k in ('conflict','characters','volumes','world_rules','opening'))
            require(any(word in story for word in ('修仙','修真','仙侠','修炼','境界','宗门','灵力','灵气','修士','功法','飞升','筑基','金丹')),
                    'IDEA_GENRE_MISMATCH','本次剧情缺少修仙设定与行动主线，结果未应用。请按现有修仙读者方向重新构思。',502)
    return spec
