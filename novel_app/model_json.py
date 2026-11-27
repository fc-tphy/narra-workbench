"""Decode model JSON with narrowly scoped, content-preserving punctuation fixes."""
import json
import re
from .logic import AppError, require

LAYER_BOUNDARY = re.compile(r',\s*"\s*}\s*,(?=\s*"(?:issues|changes)"\s*:)')
TRAILING_COMMA = re.compile(r',\s*[}\]]')


def _pairs(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError('duplicate key')
        value[key] = item
    return value


def _loads(text):
    def invalid_constant(value):
        raise ValueError('non-finite constant')
    return json.loads(text, object_pairs_hook=_pairs, parse_constant=invalid_constant)


def decode_object(content, task=None):
    cleaned = content.strip().lstrip('\ufeff').strip()
    fence = re.fullmatch(r'```(?:json)?\s*\n([\s\S]*?)\n?```', cleaned, re.IGNORECASE)
    if fence:
        cleaned = fence.group(1).strip()
    try:
        value = _loads(cleaned)
        repairs = []
    except ValueError as original:
        # Preserve decoded string characters, including raw line breaks/tabs.
        # Only completed responses reach this decoder; never guess missing values.
        out, repairs, depth, quoted, escaped, i = [], [], 0, False, False, 0
        while i < len(cleaned):
            char = cleaned[i]
            if quoted:
                if not escaped and char in '\n\r\t':
                    out.append({'\n': '\\n', '\r': '\\r', '\t': '\\t'}[char])
                    repairs.append({'kind':'string_whitespace_escape','position':i})
                    i += 1; continue
                out.append(char)
                if escaped: escaped = False
                elif char == '\\': escaped = True
                elif char == '"': quoted = False
            else:
                boundary = (LAYER_BOUNDARY.match(cleaned,i)
                            if task == 'model_review' and depth == 3 and char == ',' else None)
                if boundary:
                    # A malformed closing layer is followed by an explicit root
                    # report field. All layer keys and values are validated below.
                    out.append('}},'); depth -= 2
                    repairs.append({'kind':'review_layer_boundary','position':i})
                    i = boundary.end(); continue
                if char == ',' and TRAILING_COMMA.match(cleaned,i):
                    repairs.append({'kind':'trailing_comma','position':i}); i += 1; continue
                if char == '"': quoted = True
                elif char in '[{': depth += 1
                elif char in ']}': depth -= 1
                out.append(char)
            i += 1
        try:
            if not repairs: raise ValueError('no unambiguous repair')
            value = _loads(''.join(out))
            if any(r['kind']=='review_layer_boundary' for r in repairs):
                if (not isinstance(value,dict) or set(value.get('layers',{})) != {'language','narrative','continuity'}
                    or not isinstance(value.get('issues'),list) or not isinstance(value.get('changes'),list)
                    or any(not isinstance(layer,dict) or set(layer) != {'passed','summary'} for layer in value['layers'].values())):
                    raise ValueError('ambiguous review structure')
        except (ValueError, TypeError):
            location = {k:getattr(original,k,None) for k in ('lineno','colno','pos')}
            raise AppError('INVALID_MODEL_OUTPUT','模型返回的 JSON 格式有误，原始响应和正文已保留。',502,retryable=True,
                           details={'output_validation':{'kind':'json_syntax',**location}})
    require(isinstance(value,dict),'INVALID_MODEL_OUTPUT','模型输出应为 JSON 对象。',502)
    return value, repairs
