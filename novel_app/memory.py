"""Rebuildable, version-scoped story memory and local evidence retrieval."""
import copy
import json
import math
import re
from collections import Counter

from .logic import digest, dump, require
from .evidence import text_source

INDEX_VERSION = 4
DEFAULT_MEMORY_SETTINGS = {'recent_chapters': 3, 'passage_limit': 12, 'fact_limit': 60, 'context_chars': 18000}


def memory_settings(contract):
    return {**DEFAULT_MEMORY_SETTINGS, **contract.get('memory_settings', {})}


def validate_memory_settings(data):
    result = {}
    for key, default in DEFAULT_MEMORY_SETTINGS.items():
        value = data.get(key, default)
        try:
            parsed = int(value)
        except (ValueError, TypeError, OverflowError):
            parsed = -1
        require(not isinstance(value, bool) and parsed >= 0 and (not isinstance(value, float) or value == parsed),
                'INVALID_MEMORY_SETTINGS', '记忆读取数量和字符预算请填写非负整数。')
        result[key] = parsed
    return result


def terms(text):
    result = []
    for word in re.findall(r'[a-z0-9_]+|[\u3400-\u9fff]+', str(text).lower()):
        if re.fullmatch(r'[\u3400-\u9fff]+', word) and len(word) > 1:
            result.extend(word[i:i + 2] for i in range(len(word) - 1))
            if len(word) <= 8:
                result.append(word)
        else:
            result.append(word)
    return result


def rank_records(records, query):
    """BM25 over Chinese bigrams and words; return only actual lexical hits."""
    wanted = set(terms(query))
    if not wanted or not records:
        return []
    counts = [Counter(terms(r['text'])) for r in records]
    frequency = Counter(t for c in counts for t in c if t in wanted)
    average = sum(sum(c.values()) for c in counts) / len(counts) or 1
    ranked = []
    for record, count in zip(records, counts):
        length = sum(count.values())
        score = sum(math.log(1 + (len(records) - frequency[t] + .5) / (frequency[t] + .5))
                    * count[t] * 2.2 / (count[t] + 1.2 * (.25 + .75 * length / average))
                    for t in wanted if count[t])
        if query.strip() and query.strip() in record['text']:
            score += 5
        if score:
            ranked.append(dict(record, score=round(score, 5)))
    return sorted(ranked, key=lambda r: (r['score'], r.get('chapter_seq', 0)), reverse=True)


def document(revision):
    """Paragraphs are lossless memory; model facts supplement their exact evidence."""
    records = []
    common = {'automatic': True, 'chapter_title': revision['title'], 'chapter_seq': revision['seq'],
              'chapter_id': revision['chapter_id'], 'world_day': revision.get('world_end', 0)}
    for paragraph in revision['paragraphs']:
        source = {'type': 'text', 'revision_id': revision['revision_id'], 'paragraph_id': paragraph['id'],
                  'source_hash': paragraph['source_hash'], 'quote': paragraph['text']}
        records.append({**common, 'id': 'memory_' + digest([revision['revision_id'], paragraph['id']])[:24],
                        'kind': 'passage', 'text': paragraph['text'], 'known_by': [], 'source': source})
    seen = set()
    for change in revision.get('changes', []):
        if not isinstance(change, dict) or change.get('kind', 'world') not in ('world', 'belief', 'reader'):
            continue
        quote = change.get('quote')
        if not isinstance(quote, str) or not quote.strip() or not isinstance(change.get('text'), str) or not change['text'].strip():
            continue
        key = digest([change['text'], quote, change.get('kind', 'world'), change.get('entity_id'),
                      change.get('entity_name'), change.get('property'), change.get('value'), change.get('known_by')])
        if quote not in revision['text'] or key in seen:
            continue
        seen.add(key)
        record = {k: copy.deepcopy(change.get(k, '')) for k in ('text', 'entity_id', 'property', 'value', 'entity_name', 'entity_type')}
        # Old accepted responses may predate typed entity/property validation.
        # Keep their evidence as an event; do not invent a state key or edit the revision.
        if not all(isinstance(record[key], str) for key in ('entity_id', 'property')):
            record['untyped_state_fields'] = {key: record[key] for key in ('entity_id', 'property')}
            record.update(entity_id='', property='')
        for field_name in ('entity_name', 'entity_type'):
            if not isinstance(record[field_name], str): record[field_name] = ''
        record['entity_type'] = {'人物':'character', '角色':'character', '地点':'place', '势力':'faction', '世界':'world'}.get(record['entity_type'], record['entity_type'].lower().strip())
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,160}', record['entity_id']):
            record['entity_id'] = ''
        if not record['entity_id'] and record['entity_name']:
            record['entity_id'] = 'entity_' + digest([record['entity_type'], record['entity_name']])[:20]
        record.update(common, id='memory_' + digest([revision['revision_id'], key])[:24],
                      kind=change.get('kind', 'world'), acquired_day=common['world_day'],
                      known_by=[x for x in change.get('known_by', []) if isinstance(x, str)] if isinstance(change.get('known_by', []), list) else [],
                      source=text_source(revision, quote))
        records.append(record)
    return {'records': records, 'source_hash': revision['source_hash'], 'version': INDEX_VERSION}


class MemoryMixin:
    def index_memory_revision(self, db, project_id, revision):
        data = document(revision)
        db.execute('INSERT OR REPLACE INTO memory_documents VALUES(?,?,?,?,?)',
                   (revision['revision_id'], project_id, revision['source_hash'], INDEX_VERSION, dump(data)))
        return data

    def memory_documents(self, db, project_id, chapters):
        # A cache may contain other branches/old revisions. Only current chapter IDs are read.
        rows = {r['revision_id']: r for r in db.execute('SELECT * FROM memory_documents WHERE project_id=?', (project_id,))}
        documents = []
        for chapter in chapters:
            row = rows.get(chapter['revision_id'])
            if row and row['index_version'] == INDEX_VERSION and row['source_hash'] == chapter.get('source_hash'):
                data = json.loads(row['payload'])
            else:
                data = self.index_memory_revision(db, project_id, self.revision_from_db(db, project_id, chapter['revision_id']))
            # A chapter's narrative position can change without changing its text revision.
            documents.append({**data, 'records': [dict(r, chapter_seq=chapter['seq']) for r in data['records']]})
        return documents

    def automatic_memory(self, db, project_id, state, overview_key=None):
        key = (project_id, overview_key)
        cache = getattr(self, '_memory_overview_cache', {})
        if overview_key and key in cache:
            return copy.deepcopy(cache[key])
        documents = self.memory_documents(db, project_id, state['chapters'])
        records = [r for d in documents for r in d['records']]
        from .character_planning import align_memory_people
        records = align_memory_people(records, state)
        status = {'chapters': len(documents), 'passages': sum(r['kind'] == 'passage' for r in records),
                  'facts': sum(r['kind'] != 'passage' for r in records), 'automatic': True,
                  'settings': memory_settings(state['contract'])}
        if overview_key:
            # The screen only needs recent prose excerpts, but projections need every
            # state change. Do not cache full novel text for every historical head.
            recent_passages = sorted((r for r in records if r['kind'] == 'passage'), key=lambda r: r['chapter_seq'], reverse=True)[:40]
            records = [r for r in records if r['kind'] != 'passage'] + recent_passages
            cache[key] = copy.deepcopy((records, status))
            if len(cache) > 32:
                del cache[next(iter(cache))]
            self._memory_overview_cache = cache
        return records, status

    def retrieve_memory(self, db, project_id, state, plan, recent_ids):
        settings = memory_settings(state['contract'])
        day = float(plan.get('world_start', state['world_day']))
        seq = plan.get('seq')
        history = [c for c in state['chapters'] if (not seq or c['seq'] < seq) and float(c.get('world_end', 0)) <= day]
        records = [r for d in self.memory_documents(db, project_id, history) for r in d['records']]
        from .character_planning import align_memory_people
        records = align_memory_people(records, state)
        pov = plan.get('pov') or state['contract'].get('protagonist_id')
        query = ' '.join(str(plan.get(k, '')) for k in ('title', 'goal'))
        query += ' ' + ' '.join(str(s.get(k, '')) for s in plan.get('scenes', []) for k in ('title', 'purpose', 'setting'))
        involved = {pov} | {cid for s in plan.get('scenes', []) for cid in s.get('participants', [])}
        query += ' ' + ' '.join(c['name'] for c in state['characters'] if c['id'] in involved)
        facts = [r for r in records if r['kind'] != 'passage' and pov in r['known_by']]
        # Current confirmed states take precedence; older automatic state values remain in source passages.
        confirmed = {(f.get('kind'), f.get('entity_id'), f.get('property')) for f in state['facts']
                     if f.get('property') and pov in f.get('known_by', []) and f.get('acquired_day') is not None
                     and float(f['acquired_day']) <= day}
        current, events = {}, []
        for fact in sorted(facts, key=lambda r: (float(r.get('world_day') or 0), r['chapter_seq'])):
            key = (fact['kind'], fact.get('entity_id'), fact.get('property'))
            if fact.get('property') and fact.get('entity_id'):
                if key not in confirmed:
                    current[key] = fact
            else:
                events.append(fact)
        facts = list(current.values()) + events
        ranked_facts = rank_records(facts, query)
        found = {r['id'] for r in ranked_facts}
        ranked_facts += sorted((r for r in facts if r['id'] not in found), key=lambda r: r['chapter_seq'], reverse=True)
        passages = rank_records([r for r in records if r['kind'] == 'passage' and r['source']['revision_id'] not in recent_ids], query)
        selected_facts, selected_passages, used, seen = [], [], 0, set()
        for candidates, dest, limit in ((ranked_facts, selected_facts, settings['fact_limit']),
                                        (passages, selected_passages, settings['passage_limit'])):
            for record in candidates:
                if len(dest) >= limit or used >= settings['context_chars']:
                    break
                key = (record['kind'], record['text'])
                if key in seen:
                    continue
                # Keep the original quote; very long passages can be represented by an exact excerpt.
                record = copy.deepcopy(record)
                room = settings['context_chars'] - used
                if len(dump(record)) > room:
                    if record['kind'] != 'passage' or room < 600:
                        continue
                    budget = max(1, (room - (len(dump(record)) - 2 * len(record['text']))) // 2 - 20)
                    matches = [record['text'].lower().find(t) for t in terms(query) if t in record['text'].lower()]
                    start = max(0, (min(matches) if matches else 0) - budget // 3)
                    record['text'] = record['text'][start:start + budget]
                    record['source']['quote'] = record['text']
                    record['excerpt'] = True
                size = len(dump(record))
                if size <= room:
                    dest.append(record); used += size; seen.add(key)
        return {'facts': selected_facts, 'passages': selected_passages,
                'stats': {'query': query, 'available_facts': len(facts), 'matched_passages': len(passages),
                          'selected_facts': len(selected_facts), 'selected_passages': len(selected_passages),
                          'chars': used, 'settings': settings}}
