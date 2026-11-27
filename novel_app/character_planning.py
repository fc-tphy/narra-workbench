"""Add people for a concrete story need; proposed biographies are not current facts."""
import copy
import re
from .logic import require, digest
from .world import CHARACTER_FIELDS


def prepare_characters(people, proposed, scope):
    require(isinstance(proposed, list), 'INVALID_PLANNING_OUTPUT', '新增人物需要按列表返回。', 502)
    names = {p['name']: p for p in people}
    ids = {p['id'] for p in people}
    additions, mapping, seen_ids, seen_names = [], {}, set(), set()
    for person in proposed:
        require(isinstance(person, dict) and all(isinstance(person.get(k), str) and person[k].strip()
                for k in ('name','role','entrance_reason')), 'INVALID_PLANNING_OUTPUT', '新人物需要姓名、剧情职责和此时登场的具体原因。', 502)
        require(all(isinstance(person.get(k,''), str) for k in CHARACTER_FIELDS)
                and isinstance(person.get('first_appearance',''), str), 'INVALID_PLANNING_OUTPUT', '新人物档案请使用文字描述。', 502)
        name = person['name'].strip()
        key = person.get('id') or 'new_' + digest(name)[:20]
        require(isinstance(key,str) and re.fullmatch(r'[A-Za-z0-9_-]{1,160}',key) and key not in seen_ids and name not in seen_names,
                'INVALID_PLANNING_OUTPUT', '同一批新增人物需要唯一的姓名和临时标识。', 502)
        seen_ids.add(key);seen_names.add(name)
        if name in names:
            existing = names[name]
            # A name match is only a reusable identity, never permission to
            # silently replace a biography or merge two different people.
            profile = {**existing.get('planned_profile', {}), **existing}
            fields = {**CHARACTER_FIELDS, 'first_appearance': '首次登场', 'entrance_reason': '登场原因'}
            conflicts = [label for field, label in fields.items()
                         if isinstance(profile.get(field), str) and profile[field].strip()
                         and person.get(field, '').strip()
                         and profile[field].strip() != person[field].strip()]
            require(not conflicts, 'INVALID_MODEL_OUTPUT',
                    '新增人物“%s”与已有同名人物 %s 的%s不一致。请为不同人物另取姓名；'
                    '若沿用原人物，请直接引用已有标识并保留档案，不通过 new_characters 改写人物。'
                    % (name, existing['id'], '、'.join(conflicts)), 502)
            mapping[key] = existing['id']
            continue
        require(key not in ids, 'INVALID_PLANNING_OUTPUT', '新人物不能占用已有角色的标识。', 502)
        stable = 'char_' + digest(['story-person', name])[:20]
        require(stable not in ids, 'INVALID_PLANNING_OUTPUT', '人物标识发生冲突，请沿用已有角色。', 502)
        record = {k:person.get(k,'') for k in CHARACTER_FIELDS}
        record.update(id=stable, name=name, introduction_status='planned', entrance_reason=person['entrance_reason'],
                      first_appearance=person.get('first_appearance') or scope, relations=[], observed_arc='', state_at_day=0)
        additions.append(record);names[name]=record;ids.add(stable);mapping[key]=stable
    return additions,mapping


def add_characters(state, proposed, scope, *, update_plan_pov=True):
    people = state['characters'] + state.get('_observed_characters', [])
    additions,mapping = prepare_characters(people, proposed, scope)
    state['characters'].extend(additions)
    if not state['contract'].get('protagonist_id') and state['characters']:
        state['contract']['protagonist_id'] = state['characters'][0]['id']
        for plan in state['plans'] if update_plan_pov else ():
            if not plan.get('pov'):
                plan['pov'] = state['contract']['protagonist_id']
    return mapping


def link_text_characters(state, context, requested=()):
    """Link explicitly referenced names to saved prose, without inventing biographies.

    Imported/edited chapters can have no character entity IDs in their memory.
    A prose mention establishes an identity reference, not a current state or an
    on-stage appearance. Future, unsupported names still need new_characters.
    """
    known = {p['name'] for p in state['characters'] + state.get('_observed_characters', [])}
    used_ids = {p['id'] for p in state['characters'] + state.get('_observed_characters', [])}
    revisions = {c['revision_id'] for c in state.get('chapters', [])}
    chapters = [c for c in context.get('all_saved_chapters', []) if c.get('revision_id') in revisions]
    names = list(requested)
    for fact in context.get('all_automatic_facts', []):
        names.extend(fact.get('known_by') or [])
        if fact.get('entity_type') == 'character': names.append(fact.get('entity_name'))
    added = []
    for name in dict.fromkeys(n.strip() for n in names if isinstance(n, str) and n.strip()):
        if name in known or name in used_ids or len(name) < 2: continue
        source = next(((c, part.strip()) for c in chapters for part in c.get('text', '').splitlines() if name in part), None)
        if not source: continue
        chapter, quote = source
        identity = 'entity_' + digest(['character', name])[:20]
        require(identity not in used_ids, 'INVALID_PLANNING_OUTPUT', '正文人物标识有冲突，请核对对应姓名。', 502)
        record = {k: '' for k in CHARACTER_FIELDS}
        record.update(id=identity, name=name, role='正文提及的人物', introduction_status='referenced',
                      relations=[], observed_arc='', state_at_day=chapter.get('world_start') or 0,
                      reference_source={'type':'text', 'revision_id':chapter['revision_id'], 'quote':quote, 'source_hash':digest(quote)},
                      reference_chapter_seq=chapter.get('seq'))
        state['characters'].append(record);known.add(name);used_ids.add(identity);added.append(record)
    return added


def remap_plan(plan, mapping):
    plan['pov'] = mapping.get(plan.get('pov'), plan.get('pov',''))
    for scene in plan.get('scenes',[]):
        scene['participants'] = list(dict.fromkeys(mapping.get(cid,cid) for cid in scene.get('participants',[])))


def align_memory_people(records, state):
    """Resolve automatically named people to a unique existing author profile."""
    names = {}
    for person in state['characters']:
        names.setdefault(person['name'],[]).append(person['id'])
    result = []
    for record in records:
        name = record.get('entity_name',''); ids = names.get(name,[])
        generated = 'entity_' + digest(['character',name])[:20]
        if record.get('entity_type') == 'character' and record.get('entity_id') == generated and len(ids) == 1:
            record = dict(record, entity_id=ids[0])
        result.append(record)
    return result
