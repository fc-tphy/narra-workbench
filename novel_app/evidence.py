"""Exact manuscript evidence, including continuous quotes across paragraphs."""
from .logic import require


def text_source(revision, quote, start=None):
    text = revision['text']
    require(isinstance(quote, str) and quote and quote in text,
            'INVALID_EVIDENCE', '引用无法定位当前正文。')
    start = text.find(quote) if start is None else start
    end = start + len(quote)
    require(start >= 0 and text[start:end] == quote, 'INVALID_EVIDENCE', '引用位置与原文不一致。')
    spans = []
    for paragraph in revision['paragraphs']:
        a, b = max(start, paragraph['start_codepoint']), min(end, paragraph['end_codepoint'])
        if a < b:
            spans.append({'paragraph_id': paragraph['id'], 'source_hash': paragraph['source_hash'],
                          'start_codepoint': a - paragraph['start_codepoint'],
                          'end_codepoint': b - paragraph['start_codepoint'], 'quote': text[a:b]})
    require(spans, 'INVALID_EVIDENCE', '引用缺少可定位的正文段落。')
    source = {'type': 'text', 'revision_id': revision['revision_id'],
              'paragraph_id': spans[0]['paragraph_id'], 'source_hash': spans[0]['source_hash'], 'quote': quote}
    if len(spans) != 1 or spans[0]['quote'] != quote:
        source.update(spans=spans, start_codepoint=start, end_codepoint=end)
    return source


def valid_text_source(revision, source):
    if not isinstance(source, dict) or source.get('revision_id') != revision['revision_id']:
        return False
    quote = source.get('quote')
    if not isinstance(quote, str) or not quote:
        return False
    if 'spans' not in source:
        paragraph = next((p for p in revision['paragraphs'] if p['id'] == source.get('paragraph_id')), None)
        return bool(paragraph and quote in paragraph['text'] and source.get('source_hash') == paragraph['source_hash'])
    start, end = source.get('start_codepoint'), source.get('end_codepoint')
    if not all(isinstance(n, int) and not isinstance(n, bool) for n in (start, end)):
        return False
    if not (0 <= start < end <= len(revision['text'])) or revision['text'][start:end] != quote:
        return False
    expected = text_source(revision, quote, start)
    return 'spans' in expected and all(source.get(k) == v for k, v in expected.items())


def rebind_text_source(revision, source):
    """Retain a fact only if all its supporting paragraphs and continuous quote survive."""
    quote = source.get('quote')
    if not isinstance(quote, str) or not quote or quote not in revision['text']:
        return None
    if 'spans' in source:
        spans = source['spans']
        if not isinstance(spans, list) or not spans or not all(isinstance(s, dict) for s in spans):
            return None
        if not all(any(p['source_hash'] == s.get('source_hash') and s.get('quote')
                       and s['quote'] in p['text'] for p in revision['paragraphs']) for s in spans):
            return None
        return text_source(revision, quote)
    paragraph = next((p for p in revision['paragraphs'] if p['source_hash'] == source.get('source_hash')
                      and quote in p['text']), None)
    if paragraph:
        return dict(source, revision_id=revision['revision_id'], paragraph_id=paragraph['id'])
    return None
