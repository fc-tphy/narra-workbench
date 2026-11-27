"""One branch-scoped reference package for all work on an existing book."""
import copy
from .logic import digest
from .world import world_reference
from .story_memory import chapter_memory


class GenerationContextMixin:
    def write_story_memory(self, project_id, branch_id, state, chapters, facts):
        directory = self.root / '.data' / 'story-memory'
        directory.mkdir(parents=True, exist_ok=True)
        from .logic import dump, uid
        document = {'project_id': project_id, 'branch_id': branch_id,
            'chapter_versions': [r['revision_id'] for r in chapters],
            'chapters': [chapter_memory(r, facts) for r in chapters],
            'facts': facts, 'promises': state['promises'],
            'characters': self.project_characters(dict(state, facts=facts + state['facts'])),
            'author_facts': state['facts'], 'world_bible': state.get('world_bible', {}),
            'world_map': state.get('world_map', {}), 'book': state['contract'].get('story_outline', '')}
        temporary = directory / (uid('memory') + '.tmp')
        try:
            temporary.write_text(dump(document), encoding='utf-8')
            temporary.replace(directory / (branch_id + '.json'))
        finally:
            if temporary.exists(): temporary.unlink()

    def complete_reference(self, db, project_id, state, branch_id=None):
        memories, status = self.automatic_memory(db, project_id, state)
        chapters = [self.chapter_revision(db, project_id, c)
                    for c in sorted(state['chapters'], key=lambda c: c['seq'])]
        facts = [m for m in memories if m['kind'] != 'passage']
        latest = chapters[-1] if chapters else None
        chapter_planning = self.chapter_planning_entries(db,project_id,branch_id,state,[])
        chapter_memories = [chapter_memory(r, facts) for r in chapters]
        # An inspectable, rebuildable memory file. It contains no manuscript text
        # or credentials and identifies the exact versions it represents.
        if branch_id:
            self.write_story_memory(project_id, branch_id, state, chapters, facts)
        return {'chapter_memories':chapter_memories,
                'all_saved_chapters': [{k: r.get(k) for k in ('chapter_id','revision_id','seq','title','volume_id','plan_id','world_start','world_end','text','story_update')} for r in chapters],
                'continuation_state': {'world_day':state['world_day'],
                    'latest_chapter':{k:latest.get(k) for k in ('chapter_id','revision_id','seq','title','world_end')} if latest else None,
                    'latest_ending': '\n\n'.join(latest['text'].split('\n\n')[-3:]) if latest else '',
                    'saved_chapter_count':len(chapters)},
                **world_reference(state, facts + state['facts']),
                'all_automatic_facts': facts, 'author_confirmed_facts': copy.deepcopy(state['facts']),
                'author_character_profiles': copy.deepcopy(state['characters']),
                'author_characters': self.project_characters(dict(state, facts=facts + state['facts'])),
                'character_development_instruction': '人物按当前剧情需求逐步增加，没有人数指标。introduction_status=planned 表示未来拟登场，planned_profile 与 first_appearance 是计划；只有有原文依据的 appearance_source 和 effective_state_sources 才是已发生状态。优先沿用已有角色，不预设主角认识尚未相遇的人物。',
                'story_promises': copy.deepcopy(state['promises']),
                'planning_catalog': {k: copy.deepcopy(state[k]) for k in ('volumes','units','plans','milestones')},
                'recorded_chapter_plans': [{'chapter_id':e['chapter_id'],'seq':e['seq'],'source':e['source'],'plan':e['plan']} for e in chapter_planning if e['chapter_id']],
                'reference_status': {**status, 'text_chars': sum(len(r['text']) for r in chapters),
                                     'chapter_versions': [r['revision_id'] for r in chapters],
                                     'requirements_hash': digest(state['contract']), 'world_hash': digest([state.get('world_bible', {}), state.get('world_map', {})]), 'mode': 'complete_branch'}}
