"""Bounded model references derived from versioned manuscript memories.

The local archive may grow; the per-request selection does not. Manuscripts and
evidence remain in SQLite and are never replaced by this rebuildable projection.
"""
import copy
from .logic import dump, digest
from .memory import memory_settings, rank_records


def compact_record(value, text_limit=700):
    if isinstance(value, dict):
        return {k: compact_record(v, text_limit) for k, v in value.items()
                if k not in ('quote', 'paragraphs', 'text_source', 'preparation_history', 'author_scenes',
                             'manifest', 'reference_status', 'effective_state_sources', 'planned_profile', 'appearance_source')}
    if isinstance(value, list):
        return [compact_record(v, text_limit) for v in value[:16]]
    if isinstance(value, str):
        return value if len(value) <= text_limit else value[:text_limit] + '…'
    return value


def compact_character(person, allowance):
    """Fit a profile without dropping its identity behind a long future arc."""
    identity = {k: person[k] for k in ('id', 'name') if k in person}
    if len(dump(identity)) > allowance:
        return None
    fields = ('role', 'goal', 'location', 'injury', 'realm', 'cultivation',
              'belief', 'boundary', 'voice', 'long_goal', 'state_at_day',
              'relations', 'observed_arc', 'planned_arc')
    clean = compact_record(person)
    ordered = [k for k in fields if k in clean and clean[k] not in ('', None, [], {})]
    ordered += [k for k in clean if k not in fields and k not in identity]
    for limit in (350, 180, 100, 60, 32):
        candidate = dict(identity)
        for key in ordered:
            candidate[key] = compact_record(clean[key], min(limit, 100) if key == 'planned_arc' else limit)
        if len(dump(candidate)) <= allowance:
            return candidate
    # Tiny user budgets still retain stable IDs. Current state and motivation
    # take precedence over optional arc material; the full POV is sent separately.
    for key in reversed(ordered):
        candidate.pop(key, None)
        if len(dump(candidate)) <= allowance:
            return candidate
    return identity


def compact_fact(fact):
    """Keep retrieval identity and meaning, not repeated paragraph/hash bookkeeping."""
    result={k:copy.deepcopy(fact[k]) for k in ('id','kind','text','entity_id','entity_name','entity_type',
        'property','value','known_by','world_day','chapter_seq') if k in fact and fact[k] not in ('',None)}
    source=fact.get('source') or {}
    if source:
        result['source']={k:source[k] for k in ('type','revision_id','note') if k in source}
    return result


def chapter_memory(revision, facts):
    supported = [f['text'] for f in facts if f.get('chapter_id') == revision['chapter_id']]
    # The planner's intended result is not proof that an event actually happened.
    summary = revision.get('story_summary') or '；'.join(supported[:8])
    return {k: revision.get(k) for k in ('chapter_id', 'revision_id', 'seq', 'title', 'volume_id', 'world_start', 'world_end')} | {
        'summary': summary[:1000], 'summary_available': bool(summary), 'kind': 'chapter_memory'}


def past_facts(context, seq=None, current_id=None):
    """Resolve author evidence IDs too: they often have no chapter_seq field."""
    positions = {m.get('revision_id'): m for m in context.get('chapter_memories', [])}
    at = (context.get('plan') or {}).get('world_start')
    facts = context.get('all_automatic_facts', []) + context.get('author_confirmed_facts', [])
    result = []
    for original in facts:
        fact = copy.deepcopy(original)
        source = positions.get(fact.get('source', {}).get('revision_id'), {})
        chapter_seq = fact.get('chapter_seq') or source.get('seq')
        chapter_id = fact.get('chapter_id') or source.get('chapter_id')
        if (current_id and chapter_id == current_id) or (seq and chapter_seq and chapter_seq >= seq):
            continue
        if at is not None and fact.get('world_day') is not None and float(fact['world_day']) > float(at):
            continue
        if chapter_seq: fact['chapter_seq'] = chapter_seq
        if chapter_id: fact['chapter_id'] = chapter_id
        result.append(fact)
    return result


def bounded_context(context, task='writing'):
    """Select summaries and state, excluding all historical manuscript copies."""
    data = copy.deepcopy(context)
    # The full current plan is authoritative; archived plans and preparation
    # receipts are local provenance, not additional instructions for the model.
    # Also sanitize already-bounded checkpoints made by older App versions.
    def execution_plan(plan):
        if not isinstance(plan, dict): return plan
        return {k: v for k, v in plan.items() if k not in (
            'preparation_history', 'preparation', 'author_scenes', 'manifest', 'reference_status')}
    if 'plan' in data: data['plan'] = execution_plan(data['plan'])
    story = data.get('story_planning') or {}
    if 'current_chapter_plan' in story:
        story['current_chapter_plan'] = execution_plan(story['current_chapter_plan'])
    if data.get('memory_selection', {}).get('mode') == 'bounded_memory': return data
    contract = data.get('contract', {})
    settings = memory_settings(contract)
    plan = data.get('plan') or {}
    revision = data.get('revision_task') or {}
    seq = revision.get('chapter_seq') or plan.get('seq') or data.get('next_chapter_seq')
    current_id = revision.get('chapter_id') or plan.get('chapter_id')
    structural = data.get('structural_revision')
    memories = data.get('chapter_memories')
    if memories is None:
        # Legacy paused tasks may hold the former reference package. Migrate its
        # metadata/verified facts at the request boundary without sending prose.
        memories = [chapter_memory(r, data.get('all_automatic_facts', [])) for r in data.get('all_saved_chapters', [])]
        data['chapter_memories'] = memories
    if current_id and not seq:
        seq = next((m.get('seq') for m in memories if m.get('chapter_id') == current_id), None)
    past = [m for m in memories if m.get('chapter_id') != current_id and (not seq or m.get('seq', 0) < seq)]
    query = ' '.join(str(plan.get(k, '')) for k in ('title', 'goal', 'bridge_from', 'result'))
    query += ' ' + str(data.get('batch_instruction', ''))
    current_unit = story.get('current_unit') or {}
    # Before chapter scenes exist, the current segment is the source of cast
    # relevance. Its planned events remain plans, never past facts or knowledge.
    query += ' ' + ' '.join(str(current_unit.get(k, '')) for k in
                           ('title', 'goal', 'start_state', 'turning_point', 'end_state'))
    facts = past_facts(data, seq, current_id)
    # Rebuild from initial author profiles, not the current end-of-book view.
    if 'author_character_profiles' in data:
        from .store import Store
        people = Store.project_characters({'characters': data['author_character_profiles'], 'facts': facts,
            'world_day': plan.get('world_start', data.get('world_day', 0))})
    else:
        people = data.get('author_characters') or []
    wanted = {plan.get('pov'), (data.get('pov_character') or {}).get('id')}
    wanted.update(cid for scene in plan.get('scenes', []) for cid in scene.get('participants', []))
    recent = sorted(past, key=lambda m:m.get('seq',0), reverse=True)[:settings['recent_chapters']]
    recent_text=' '.join(m.get('summary','') for m in recent)
    active={p['id'] for p in people if p.get('name') and p['name'] in recent_text}
    mentioned={p['id'] for p in people if p.get('name') and p['name'] in query}
    # The people responsible for the POV's current home or affiliation remain
    # relevant even after several chapters without an on-page appearance.
    standing = {}
    for fact in sorted(facts, key=lambda f: (f.get('world_day') or 0, f.get('chapter_seq', 0))):
        if fact.get('entity_id') in wanted and fact.get('property') in ('location', 'affiliation'):
            standing[(fact.get('entity_id'),fact['property'])] = fact
    for fact in standing.values(): active.update(fact.get('known_by') or [])
    # Next-chapter planning has no scene cast yet. Recent participants must come
    # before the initial cast and distant, not-yet-appeared characters.
    people = sorted(people, key=lambda c: (c.get('id') not in wanted, c.get('id') not in mentioned,
                                          c.get('id') not in active))
    active.update(wanted)
    active.update(mentioned)
    query += ' ' + recent_text + ' ' + ' '.join(p['name'] for p in people if p['id'] in active)
    story = data.get('story_planning') or {}
    current_volume = story.get('current_volume') or {}
    units = story.get('volume_units', [])
    current_unit = story.get('current_unit') or {}
    units = sorted(units, key=lambda u: (u.get('seq', 0) < current_unit.get('seq', 0), u.get('seq', 0)))
    # Keep only this operation's structural data. In particular, a whole-work
    # workspace and recorded plan catalogs must not smuggle old prose back in.
    keep = ('base_commit', 'plan_version', 'style_version', 'world_day', 'plan', 'contract',
            'revision_task', 'structural_revision', 'batch_instruction', 'author_revision_instruction',
            'author_review_instruction', 'volume_progress', 'next_chapter_seq', 'repair_targets',
            'language_rules', 'reference_instruction', 'timeline', 'planning_edit', 'planning_mode',
            'workspace_instruction', 'format_retry', 'chapter_segment_request', 'replace_planning')
    result = {k: data[k] for k in keep if k in data}
    result['protected_spans'] = [p for p in data.get('protected_spans', [])
                                 if not p.get('chapter_id') or p['chapter_id'] == current_id]
    result['story_planning'] = {
        'book': compact_record(story.get('book', {}), 1600),
        'volume_sequence': [],
        'current_volume': compact_record(current_volume, 1200),
        'previous_volume': compact_record(story.get('previous_volume'), 400),
        'next_volume': compact_record(story.get('next_volume'), 400),
        'current_unit': compact_record(current_unit, 800),
        'chapter_position': story.get('chapter_position'),
        'previous_unit': compact_record(story.get('previous_unit'), 400),
        'next_unit': compact_record(story.get('next_unit'), 400),
        'volume_units': [], 'volume_events': [],
        'current_chapter_plan': data.get('plan', {}),
        'previous_chapter_plan': compact_record(story.get('previous_chapter_plan'), 400),
        # A structural reconstruction invalidates the old later chapter plans.
        # Keep the new volume/segment direction, not a stale fine outline.
        'next_chapter_plan': None if structural else compact_record(story.get('next_chapter_plan'), 400),
    }
    result['world_bible'] = compact_record(data.get('world_bible', {}), 900)
    result['pov_character'] = compact_record(next((p for p in people if p['id'] == plan.get('pov')), None), 700)
    result['style_references'] = []
    atlas = data.get('world_map') or {}
    result['world_map'] = {'summary': compact_record(atlas.get('summary', ''), 700), 'locations': [], 'routes': []}
    target = data.get('planning_target_chapter') or {}
    if target:
        memory = next((m for m in memories if m.get('chapter_id') == target.get('chapter_id')), {})
        result['planning_target_chapter'] = {**compact_record(memory),
            **{k:target[k] for k in ('chapter_id','seq','title','world_start','world_end','scenes') if k in target}}
    bundle = {'recent_chapters': [], 'relevant_history': [], 'characters': [], 'facts': [], 'promises': []}
    total_budget = max(0, settings['context_chars'])
    budget = int(total_budget * .65)
    def add(kind, record):
        candidate = compact_record(record)
        bundle[kind].append(candidate)
        if len(dump(bundle)) > budget:
            bundle[kind].pop()
            return False
        return True
    # Share the budget between kinds; a large cast or promise list must not
    # consume it before current state and recent chapter summaries are selected.
    quotas = {'recent_chapters': .18, 'characters': .18, 'facts': .49,
              'promises': .03, 'relevant_history': .12}
    add_raw = add
    def add(kind, record):
        if len(dump(bundle[kind])) + len(dump(compact_record(record))) > budget * quotas[kind]:
            return False
        return add_raw(kind, record)
    for memory in recent:
        add('recent_chapters', memory)
    cast = people[:10]
    primary = [p for p in cast if p.get('id') in active]
    secondary = [p for p in cast if p.get('id') not in active]
    # Divide the fixed character allowance fairly among the relevant cast;
    # one large profile must not evict all its scene partners.
    for group in (primary, secondary):
        for index, person in enumerate(group):
            remaining = int(budget * quotas['characters']) - len(dump(bundle['characters']))
            count = len(group) - index
            candidate = compact_character(person, max(0, remaining // count - 1))
            if candidate:
                add('characters', candidate)
    positions = {m.get('revision_id'): m for m in memories}
    promises = [p for p in data.get('unresolved_promises', data.get('story_promises', []))
        if p.get('status') not in ('兑现', '明确放弃') and not p.get('stale_source')
        and (not seq or not positions.get(p.get('source', {}).get('revision_id'))
             or positions[p['source']['revision_id']].get('seq', 0) < seq)]
    promises.sort(key=lambda p: (not any(t in str(p) for t in query.split() if t), p.get('id', '')))
    for promise in promises: add('promises', promise)
    # Current physical state supersedes earlier values even when witnesses
    # differ. Disclosures, knowledge and commitments accumulate across events.
    latest, events = {}, []
    for fact in sorted(facts, key=lambda f: (f.get('world_day') or 0, f.get('chapter_seq', 0))):
        prop=fact.get('property') or ''
        cumulative=any(part in prop.lower() for part in ('knowledge','disclosure','commitment','promise','relationship','transaction'))
        key = (fact.get('entity_id'), prop, fact.get('kind'))
        if key[0] and key[1] and not cumulative: latest[key] = fact
        else: events.append(fact)
    candidates = list(latest.values()) + events
    ranked = rank_records(candidates, query) if query.strip() else []
    durable=[f for f in candidates if any(part in (f.get('property') or '').lower()
             for part in ('knowledge','disclosure','commitment','promise','relationship','lodging_decision'))
             and (f.get('entity_id') in active or active.intersection(f.get('known_by') or []))]
    # A general word such as "lodging" must not make an old hotel payment
    # outrank an established disclosure or the present landlord's conditions.
    # Balance these independent kinds rather than filling the allowance with
    # one lexically similar set of events.
    groups = [[], [], []]
    for fact in sorted(durable,key=lambda f:(f.get('world_day') or 0,f.get('chapter_seq',0)),reverse=True):
        prop=(fact.get('property') or '').lower()
        group=0 if any(p in prop for p in ('knowledge','disclosure')) else 1 if any(p in prop for p in ('relationship','lodging_decision')) else 2
        groups[group].append(fact)
    durable=[g[i] for i in range(max(map(len,groups),default=0)) for g in groups if i<len(g)]
    current=sorted((f for f in latest.values() if f.get('entity_id') in active),
                   key=lambda f:(f.get('world_day') or 0,f.get('chapter_seq',0)),reverse=True)
    core=[f for f in current if f.get('entity_id')==plan.get('pov') and f.get('property') in ('location','injury','realm','cultivation')]
    ordered = [f for f in candidates if f.get('kind') == 'author'] + core + durable + current + ranked + list(reversed(candidates))
    seen = set()
    for fact in ordered:
        key = fact.get('id') or digest(fact)
        if key in seen: continue
        seen.add(key)
        if len(bundle['facts']) >= settings['fact_limit']: break
        add('facts', compact_fact(fact))
    recent_ids = {m['revision_id'] for m in bundle['recent_chapters']}
    ranked_history = rank_records([dict(m, text=m.get('summary', '')) for m in past if m.get('revision_id') not in recent_ids], query)
    for memory in ranked_history[:8]:
        memory.pop('text', None)
        add('relevant_history', memory)
    # Growing catalogs have their own share of the same configured allowance.
    # Fixed author requirements/current plan are separate, never silently removed.
    catalogs = {'volumes': [], 'units': [], 'events': [], 'locations': [], 'routes': [], 'styles': []}
    catalog_budget = total_budget - budget
    def catalog_add(kind, value):
        catalogs[kind].append(compact_record(value, 350))
        if len(dump(catalogs)) > catalog_budget:
            catalogs[kind].pop()
            return False
        return True
    for unit in units[:8]: catalog_add('units', unit)
    for event in story.get('volume_events', [])[:12]: catalog_add('events', event)
    for style in data.get('style_references', [])[:4]: catalog_add('styles', style)
    locations = sorted(atlas.get('locations', []), key=lambda l: l.get('name', '') not in query)
    for location in locations[:8]: catalog_add('locations', location)
    location_ids = {p['id'] for p in catalogs['locations']}
    for route in atlas.get('routes', []):
        if route.get('from_id') in location_ids and route.get('to_id') in location_ids:
            catalog_add('routes', route)
    for volume in story.get('volume_sequence', []):
        catalog_add('volumes', {k:compact_record(volume.get(k),160) for k in ('id','seq','title','summary','growth_plan','time_span')})
    result['story_planning'].update(volume_sequence=catalogs['volumes'], volume_units=catalogs['units'], volume_events=catalogs['events'])
    result['world_map'].update(locations=catalogs['locations'], routes=catalogs['routes'])
    result['style_references'] = catalogs['styles']
    result['story_memory'] = bundle
    result['memory_selection'] = {'mode': 'bounded_memory', 'historical_manuscripts_sent': 0,
        'budget_chars': total_budget, 'selected_chars': (len(dump(bundle)) if any(bundle.values()) else 0) + (len(dump(catalogs)) if any(catalogs.values()) else 0),
        'available_chapters': len(memories), 'selected_chapters': len(bundle['recent_chapters']) + len(bundle['relevant_history']),
        'instruction': '仅使用已发生的摘要与记忆。known_by 限定人物认知；没有记忆依据的往事不补造。未来规划不是事实。'}
    if task in ('model_review', 'rewriting'):
        result['current_chapter_reference'] = {'chapter_id': current_id,
            'text_source': 'chapter.text' if task == 'model_review' else 'source_chapter.text',
            'superseded_formal_revisions': [{k:m.get(k) for k in ('revision_id','seq','title')} for m in memories if current_id and m.get('chapter_id')==current_id]}
        if not structural:
            result['later_chapter_memories'] = [compact_record(m, 350) for m in memories if seq and m.get('seq', 0) > seq][:3]
    return result
