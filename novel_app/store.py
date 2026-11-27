import copy
import base64
import hashlib
import zlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import threading
from contextlib import closing, contextmanager
from pathlib import Path
from urllib.parse import quote

from .logic import AppError, require, uid, now, dump, digest, count_chars, paragraphs, timeline_validate, review_text, meaning_risks
from .seed import blank_state, demo_state, DEMO_CHAPTERS
from .quality import chapter_quality, draft_signature
from .volume_goals import volume_progress
from .book_goals import book_progress
from .ideation import validate_idea_structure
from .chapters import draft_layout, next_draft_seq,assert_revision_scope
from .prose import validate_prose_fields,prose_policy,public_prose_policy,PROSE_KEYS,model_context
from .planning_policy import validate_planning_fields, planning_policy, public_planning_policy, PLANNING_KEYS
from .emotion_policy import validate_emotion_fields, emotion_policy, public_emotion_policy, EMOTION_KEYS
from .editorial_prompts import validate_editorial_fields, editorial_policy, public_editorial_policy, EDITORIAL_KEYS, SPECS as EDITORIAL_PROMPTS
from .editorial import review_layers,ordered_issues,issue_layer
from .rewrite_proposals import RewriteProposalMixin
from .memory import MemoryMixin, memory_settings, validate_memory_settings, rank_records
from .repairs import validate_repair_checks
from .planning import planning_context, ordered_plans
from .generation_context import GenerationContextMixin
from .planning_catalog import PlanningCatalogMixin, linked_plan
from .world import world_defaults, validate_world, world_reference
from .project_lifecycle import ProjectLifecycleMixin


class Store(ProjectLifecycleMixin, RewriteProposalMixin, MemoryMixin, GenerationContextMixin, PlanningCatalogMixin):
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.data_dir = self.root / '.data'
        self.data_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.data_dir, 0o700)
        self.path = self.data_dir / 'novel.sqlite3'
        self.lock = threading.RLock()
        with self.connect() as db:
            db.executescript((Path(__file__).parent / 'schema.sql').read_text(encoding='utf-8'))
        os.chmod(self.path, 0o600)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(str(self.path), timeout=20)
        try:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA foreign_keys=ON')
            with db:
                yield db
        finally:
            # SQLite's own context manager commits/rolls back but does not close.
            # Explicit close also releases Windows file handles before backup/restore.
            db.close()

    @contextmanager
    def transaction(self):
        with self.lock, self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            yield db

    def one(self, db, sql, params=()):
        row = db.execute(sql, params).fetchone()
        require(row is not None, 'NOT_FOUND', '记录不存在，或不属于当前工程。', 404)
        return dict(row)

    def branch(self, db, project_id, branch_id):
        require(not db.execute('SELECT 1 FROM project_trash WHERE project_id=?', (project_id,)).fetchone(), 'PROJECT_DELETED', '作品已删除，可从作品回收站恢复。', 410)
        return self.one(db, 'SELECT * FROM branches WHERE id=? AND project_id=?', (branch_id, project_id))

    def read_state(self, db, project_id, branch_id, head=None):
        branch = self.branch(db, project_id, branch_id)
        current = head or branch['head']
        row = self.one(db, 'SELECT * FROM commits WHERE id=? AND project_id=?', (current, project_id))
        # A requested historical view must be an ancestor of this branch head.
        if head:
            require(head in self.ancestors(db, project_id, branch['head']), 'WRONG_BRANCH', '指定版本不在当前分支的历史中。', 409)
        return branch, world_defaults(json.loads(row['state']))

    def ancestors(self, db, project_id, head):
        ids, current = [], head
        while current:
            require(current not in ids, 'CORRUPT_HISTORY', '版本链存在循环。', 500)
            row = self.one(db, 'SELECT id,parent_id FROM commits WHERE id=? AND project_id=?', (current, project_id))
            ids.append(row['id'])
            current = row['parent_id']
        return ids

    def assert_head(self, branch, expected):
        require(expected and branch['head'] == expected, 'STALE_HEAD', '正式版本已更新。请刷新后重新检查；草稿和旧版本均已保留。', 409, details={'current_head': branch['head']})

    def _commit(self, db, project_id, branch_id, state, message, expected=None, job_id=None):
        branch = self.branch(db, project_id, branch_id)
        if branch['head']:
            self.assert_head(branch, expected)
        commit_id = uid('commit')
        db.execute('INSERT INTO commits VALUES(?,?,?,?,?,?,?,?)', (commit_id, project_id, branch_id, branch['head'], dump(state), message, job_id, now()))
        changed = db.execute('UPDATE branches SET head=? WHERE id=? AND head IS ?', (commit_id, branch_id, branch['head'])).rowcount
        require(changed == 1, 'STALE_HEAD', '分支提交发生竞争，请重新检查。', 409)
        db.execute('INSERT INTO outbox VALUES(?,?,?,?,?)', (uid('outbox'), commit_id, 'rebuild_derived', 'pending', dump({'project_id': project_id, 'branch_id': branch_id})))
        return commit_id

    def _revision(self, db, project_id, chapter):
        revision_id = uid('rev')
        payload = copy.deepcopy(chapter)
        payload.update({'revision_id': revision_id, 'source_hash': digest(chapter['text']), 'paragraphs': paragraphs(chapter['text'], chapter.get('paragraphs')), 'chars': count_chars(chapter['text'])})
        payload.pop('review', None)
        payload.pop('rewrite_history', None)
        db.execute('INSERT INTO revisions VALUES(?,?,?,?,?,?)', (revision_id, project_id, chapter['chapter_id'], dump(payload), payload['source_hash'], now()))
        self.index_memory_revision(db, project_id, payload)
        return payload

    def seed_if_empty(self):
        with self.connect() as db:
            empty = not db.execute('SELECT 1 FROM projects LIMIT 1').fetchone()
        if empty:
            self.create_project({}, demo=True)

    def create_project(self, config, demo=False):
        config = copy.deepcopy(config)
        idea_output = None
        if config.get('idea_id') and not demo:
            with self.connect() as db:
                idea = self.one(db, "SELECT * FROM idea_jobs WHERE id=? AND status='completed'", (config['idea_id'],))
                data = json.loads(idea['payload'])
            require(data.get('field') == 'all', 'INVALID_IDEA', '请选择整套作品构思。')
            idea_output = data['output']
            validate_idea_structure(idea_output, 'all')
            require(int(config.get('volume_count', len(idea_output['volumes']))) == len(idea_output['volumes']), 'STALE_IDEA', '卷数已更改，请更新整套构思后再沿用人物和剧情。', 409)
            config.setdefault('volume_count', len(idea_output['volumes']))
            for key in ('title','genre','theme','conflict','audience','pov','style'):
                if key != 'title' and config.get(key):
                    require(str(config[key]).strip() == str(idea_output.get(key, '')).strip(), 'STALE_IDEA', '创作设定已更改，请更新整套构思后再沿用人物和剧情。', 409)
                if not config.get(key):
                    config[key] = idea_output.get(key, '')
        title = str(config.get('title', '')).strip()
        if not demo:
            require(0 < len(title) <= 120, 'INVALID_TITLE', '作品名称须为 1 至 120 个字符。')
        state = demo_state() if demo else blank_state(config)
        state['contract'].update(validate_prose_fields(config))
        state['contract'].update(validate_planning_fields(config))
        state['contract'].update(validate_emotion_fields(config))
        state['contract'].update(validate_editorial_fields(config))
        if idea_output:
            self._apply_idea(state, idea_output)
            state['contract']['idea_id'] = config['idea_id']
        project_id, branch_id = uid('project'), uid('branch')
        with self.transaction() as db:
            db.execute('INSERT INTO projects VALUES(?,?,?,?)', (project_id, state['contract']['title'], branch_id, now()))
            db.execute('INSERT INTO branches VALUES(?,?,?,?,?,?)', (branch_id, project_id, '主线', None, None, now()))
            if demo:
                for title, seq, day, text in DEMO_CHAPTERS:
                    chapter_id = uid('chapter')
                    revision = self._revision(db, project_id, {'id': chapter_id, 'chapter_id': chapter_id, 'title': title, 'seq': seq, 'text': text, 'volume_id': state['volumes'][2]['id'], 'unit_id': 'unit_north', 'world_start': day, 'world_end': day, 'pov': 'char_linzhou', 'scenes': []})
                    state['chapters'].append(self.chapter_meta(revision))
                last = self.revision_from_db(db, project_id, state['chapters'][-1]['revision_id'])
                p = next(p for p in last['paragraphs'] if '不知道' in p['text'])
                state['facts'].append({'id': 'fact_cargo', 'kind': 'world', 'text': '四十七石的货物是什么，林舟和沈棠尚不知道。', 'entity_id': 'char_linzhou', 'property': 'cargo_identity', 'value': '未知', 'known_by': ['char_linzhou', 'char_shentang'], 'acquired_day': 164, 'world_day': 164, 'source': {'type': 'text', 'revision_id': last['revision_id'], 'paragraph_id': p['id'], 'quote': p['text'], 'source_hash': p['source_hash']}})
                state['protected_spans'] = [{'id': 'protected_cargo', 'chapter_id': last['chapter_id'], 'text': '四十七石的货物是什么，我们还不知道。', 'reason': '保留人物认知边界与伏笔措辞'}]
            head = self._commit(db, project_id, branch_id, state, '建立演示作品（3章样稿，非完整历史）' if demo else '建立作品与创作契约')
        return {'project_id': project_id, 'branch_id': branch_id, 'head': head}

    @staticmethod
    def chapter_meta(revision):
        return {k: revision.get(k) for k in ['id', 'chapter_id', 'revision_id', 'title', 'seq', 'volume_id', 'unit_id', 'plan_id', 'world_start', 'world_end', 'pov', 'chars', 'target_chars', 'source_hash', 'scenes', 'save_info']}

    def projects(self):
        with self.connect() as db:
            out = []
            for row in db.execute('SELECT * FROM projects WHERE id NOT IN (SELECT project_id FROM project_trash) ORDER BY created_at'):
                p = dict(row)
                branch, state = self.read_state(db, p['id'], p['default_branch'])
                p.update({'title': state['contract']['title'], 'genre': state['contract'].get('genre', ''), 'chars': sum(c['chars'] for c in state['chapters']), 'chapters': len(state['chapters']), 'head': branch['head'], 'demo': state['contract'].get('demo', False), 'imported': (self.data_dir / ('import_' + p['id'] + '.json')).is_file()})
                out.append(p)
            return out

    def snapshot(self, project_id, branch_id=None):
        with self.connect() as db:
            project = self.one(db, 'SELECT * FROM projects WHERE id=?', (project_id,))
            branch, state = self.read_state(db, project_id, branch_id or project['default_branch'])
            branches = [dict(x) for x in db.execute('SELECT * FROM branches WHERE project_id=? ORDER BY created_at', (project_id,))]
            drafts = self.active_drafts(db,project_id,branch['id'])
            layout=draft_layout(state,drafts)
            for draft in drafts:
                draft.update(layout[draft['id']])
                draft.update(self.publication_metadata(db,state,project_id,draft))
                draft['text_preview'] = draft.get('text', '')[:100]
                draft.update(chapter_quality(state, draft))
                draft.pop('text', None)
            counts = {'chars': sum(c['chars'] for c in state['chapters']), 'chapters': len(state['chapters']), 'drafts': len(drafts), 'commits': len(self.ancestors(db, project_id, branch['head'])), 'confirmed_facts': len(state['facts']), 'open_promises': sum(p.get('status') not in ('兑现', '明确放弃') for p in state['promises'])}
            memories, memory_status = self.automatic_memory(db, project_id, state, branch['head'])
            memories.sort(key=lambda r: (r['chapter_seq'], r['kind'] != 'passage'), reverse=True)
            projected_state=dict(state, facts=[m for m in memories if m['kind']!='passage']+state['facts'])
            world = world_reference(state, projected_state['facts'])
            state['world_status'] = world['current_world']
            return {'project': project, 'branch': branch, 'branches': branches, 'state': state, 'chapter_planning':self.chapter_planning_entries(db,project_id,branch['id'],state,drafts), 'prose_policy':public_prose_policy(state['contract']), 'planning_policy':public_planning_policy(state['contract']), 'emotion_policy':public_emotion_policy(state['contract']), **{kind + '_policy': public_editorial_policy(state['contract'], kind) for kind in EDITORIAL_PROMPTS}, 'current_characters': self.project_characters(projected_state), 'drafts': drafts, 'counts': counts, 'timeline': timeline_validate(state), 'memory_status': memory_status, 'automatic_memories': memories[:40]}

    def active_drafts(self,db,project_id,branch_id):
        rows=db.execute("SELECT * FROM drafts WHERE project_id=? AND branch_id=? AND status='draft' ORDER BY updated_at DESC",(project_id,branch_id)).fetchall()
        proposals=self.proposal_metadata(db,project_id,branch_id)
        tasks={}
        for task in db.execute("SELECT jobs.payload,jobs.phase,jobs.run_id FROM jobs JOIN runs ON runs.id=jobs.run_id WHERE runs.project_id=? AND runs.branch_id=? AND runs.status IN ('running','paused') AND jobs.status IN ('queued','preparing','planning','writing','rewriting','reviewing','committing')",(project_id,branch_id)):
            did=json.loads(task['payload']).get('draft_id')
            if did:tasks[did]={'is_processing':True,'processing_phase':task['phase'],'processing_run_id':task['run_id']}
        paused = {}
        for task in db.execute("SELECT jobs.payload,jobs.error,jobs.run_id FROM jobs JOIN runs ON runs.id=jobs.run_id WHERE runs.project_id=? AND runs.branch_id=? AND runs.status='paused' AND jobs.status IN ('blocked','failed','paused','result_unknown') ORDER BY jobs.updated_at", (project_id, branch_id)):
            did = json.loads(task['payload']).get('draft_id')
            if did and did not in tasks and task['error']:
                paused[did] = {'run_id': task['run_id'], 'error': json.loads(task['error'])}
        return [dict(json.loads(r['payload']),id=r['id'],version=r['version'],base_commit=r['base_commit'],created_at=r['created_at'],updated_at=r['updated_at'],paused_task=paused.get(r['id']),rewrite_proposals=proposals.get(r['id'],[]),**tasks.get(r['id'],{'is_processing':False,'processing_phase':None,'processing_run_id':None})) for r in rows]

    def project_draft(self,db,state,project_id,branch_id,draft):
        data=dict(draft)
        drafts=self.active_drafts(db,project_id,branch_id)
        active=next((d for d in drafts if d['id']==data['id']),{})
        data.update({k:active.get(k,False if k=='is_processing' else None) for k in ('is_processing','processing_phase','processing_run_id','paused_task')})
        data['rewrite_proposals']=active.get('rewrite_proposals',[])
        layout=draft_layout(state,drafts)
        if data['id'] in layout:data.update(layout[data['id']])
        else:
            current=next((c for c in state['chapters'] if c['id']==data.get('chapter_id')),None)
            if current:data['seq']=current['seq']
        data.update(self.publication_metadata(db,state,project_id,data))
        return data

    def publication_metadata(self,db,state,project_id,draft):
        formal=next((c for c in state['chapters'] if c['id']==draft.get('chapter_id')),None)
        unchanged=False
        if formal:
            revision=self.revision_from_db(db,project_id,formal['revision_id'])
            unchanged=draft_signature(draft)==draft_signature(revision)
        review_session = bool(formal and (draft.get('review_session') or (
            draft.get('origin_revision_id') == formal['revision_id'] and
            (draft.get('review') or draft.get('model_review') or draft.get('is_processing') or draft.get('paused_task')))))
        return {'has_unpublished_changes':not unchanged,'saved_revision_id':formal['revision_id'] if formal else None,
                'has_review_session':review_session}

    def reserved_slots(self,db,project_id,branch_id,job_id=None):
        slots=set()
        for row in db.execute("SELECT jobs.id,jobs.payload FROM jobs JOIN runs ON runs.id=jobs.run_id WHERE runs.project_id=? AND runs.branch_id=? AND runs.status IN ('running','paused') AND jobs.status NOT IN ('completed','cancelled')",(project_id,branch_id)):
            data=json.loads(row['payload']);seq=(data.get('chapter') or {}).get('seq')
            if row['id']!=job_id and not data.get('draft_id') and isinstance(seq,int):slots.add(seq)
        return slots

    def generation_seq(self,db,state,project_id,branch_id,plan_id=None,volume_id=None,job_id=None):
        drafts=self.active_drafts(db,project_id,branch_id);layout=draft_layout(state,drafts);reserved=self.reserved_slots(db,project_id,branch_id,job_id)
        for draft in reversed(drafts):
            if draft.get('text','').strip() or draft.get('is_processing') or layout[draft['id']]['formal_chapter_id'] or layout[draft['id']]['seq'] in reserved:continue
            if (plan_id and draft.get('plan_id')==plan_id) or (not draft.get('plan_id') and draft.get('volume_id')==volume_id):return layout[draft['id']]['seq']
        return max([next_draft_seq(state,drafts)-1,*reserved])+1

    @staticmethod
    def project_characters(state, world_day=None):
        day = state['world_day'] if world_day is None else float(world_day)
        characters = copy.deepcopy(state['characters'])
        known_ids = {c['id'] for c in characters}
        for fact in state['facts']:
            if fact.get('kind') == 'world' and fact.get('entity_type') == 'character' and isinstance(fact.get('entity_id'), str) and re.fullmatch(r'[A-Za-z0-9_-]{1,160}', fact['entity_id']) and fact.get('entity_name') and fact['entity_id'] not in known_ids and float(fact.get('world_day') or 0) <= day:
                characters.append({'id': fact['entity_id'], 'name': fact['entity_name'], 'role': '正文中登场', 'goal': '', 'location': '',
                                   'injury': '', 'voice': '', 'relations': [], 'observed_arc': '', 'state_at_day': fact.get('world_day') or 0, 'derived_from_text': True})
                known_ids.add(fact['entity_id'])
        fields = {'location': 'location', '位置': 'location', '所在地': 'location', 'injury': 'injury', '伤势': 'injury', 'goal': 'goal', '当前目标': 'goal', 'observed_arc': 'observed_arc', '成长变化': 'observed_arc', 'long_goal': 'long_goal', '长期目标': 'long_goal', 'realm': 'realm', '境界': 'realm', '修为境界': 'realm', 'cultivation': 'cultivation', '修炼进展': 'cultivation'}
        for character in characters:
            character['effective_state_sources'] = {}
            if character.get('introduction_status') in ('planned', 'referenced'):
                appearances = [f for f in state['facts'] if f.get('kind') == 'world' and f.get('entity_id') == character['id']
                               and f.get('source') and float(f.get('world_day') or 0) <= day]
                character['introduction_status'] = 'appeared' if appearances else character['introduction_status']
                character['planned_profile'] = {k: character.get(k,'') for k in ('location','injury','goal','long_goal','realm','cultivation')}
                for field in ('location','injury','goal','long_goal','observed_arc','realm','cultivation'):
                    character[field] = ''
                character['relations'] = []
                if appearances:
                    character['appearance_source'] = appearances[0]['source']
            dates = {field: float(character.get('state_at_day', 0)) for field in set(fields.values())}
            if day < float(character.get('state_at_day', 0)):
                for field in dates:
                    character[field] = '该历史时点尚未确认'
                    dates[field] = float('-inf')
                character['observed_arc'] = '该历史阶段尚未确认，请依据当时已发生的正文。'
            for fact in sorted(state['facts'], key=lambda f: (float(f.get('world_day') or 0), f.get('chapter_seq', 0))):
                field = fields.get(fact.get('property'))
                at = fact.get('world_day')
                if field and fact.get('kind') in ('world', 'author') and fact.get('entity_id') == character['id'] and at is not None and dates[field] <= float(at) <= day:
                    character[field] = fact.get('value', '')
                    character['effective_state_sources'][field] = fact['source']
                    dates[field] = float(at)
                relation = str(fact.get('property', '')).removeprefix('relation:') if str(fact.get('property', '')).startswith('relation:') else None
                if relation in known_ids and fact.get('entity_id') == character['id'] and fact.get('kind') in ('world', 'author') and at is not None and float(character.get('state_at_day', 0)) <= float(at) <= day:
                    character['relations'] = [r for r in character.get('relations', []) if r['target'] != relation] + [{'target': relation, 'text': str(fact.get('value', '')), 'source': fact['source']}]
        return characters

    def canon(self, project_id, branch_id, world_day=None, pov=None):
        with self.connect() as db:
            branch, state = self.read_state(db, project_id, branch_id)
            day = state['world_day'] if world_day is None else float(world_day)
            memories, _ = self.automatic_memory(db, project_id, state)
            state = dict(state, facts=[m for m in memories if m['kind'] != 'passage'] + state['facts'])
            facts = [f for f in state['facts'] if f.get('world_day') is not None and float(f['world_day']) <= day]
            if pov:
                facts = [f for f in facts if pov in (f.get('known_by') or []) and f.get('acquired_day') is not None and float(f['acquired_day']) <= day]
            current = {}
            for fact in sorted(facts, key=lambda f: float(f.get('world_day') or 0)):
                if fact.get('entity_id') and fact.get('property') and fact['kind'] in ('world', 'author'):
                    current[(fact['entity_id'], fact['property'])] = fact
            return {'head': branch['head'], 'world_day': day, 'facts': facts, 'current_assertions': list(current.values()), 'characters': self.project_characters(state, day) if not pov else [], 'pov': pov}

    def revision_from_db(self, db, project_id, revision_id):
        row = self.one(db, 'SELECT payload FROM revisions WHERE id=? AND project_id=?', (revision_id, project_id))
        return json.loads(row['payload'])

    def chapter_revision(self, db, project_id, chapter):
        """Project immutable prose into the chapter's position in the selected snapshot."""
        revision = self.revision_from_db(db, project_id, chapter['revision_id'])
        revision.update({key: chapter[key] for key in ('seq', 'volume_id', 'unit_id') if key in chapter})
        return revision

    def revision(self, project_id, branch_id, revision_id):
        with self.connect() as db:
            branch = self.branch(db, project_id, branch_id)
            allowed = set()
            for commit_id in self.ancestors(db, project_id, branch['head']):
                row = self.one(db, 'SELECT state FROM commits WHERE id=?', (commit_id,))
                allowed.update(c['revision_id'] for c in json.loads(row['state'])['chapters'])
            require(revision_id in allowed, 'WRONG_BRANCH', '该正文版本不属于当前分支。', 404)
            return self.revision_from_db(db, project_id, revision_id)

    def _validate_source(self, db, project_id, state, source):
        if source.get('type') == 'author':
            require(bool(source.get('note', '').strip()), 'MISSING_REQUIRED_EVIDENCE', '作者确认设定需要填写确认说明。')
            return
        require(source.get('revision_id') in {c['revision_id'] for c in state['chapters']}, 'STALE_EVIDENCE', '来源正文不在当前正式版本中。', 409)
        revision = self.revision_from_db(db, project_id, source['revision_id'])
        from .evidence import valid_text_source
        require(valid_text_source(revision, source), 'INVALID_EVIDENCE', '原句、段落或来源哈希不匹配。')

    def mutate(self, project_id, branch_id, expected, op, data):
        collections = {'character': 'characters', 'milestone': 'milestones', 'fact': 'facts', 'promise': 'promises', 'plan': 'plans', 'unit': 'units', 'style': 'style_rules', 'protected': 'protected_spans', 'volume': 'volumes'}
        with self.transaction() as db:
            branch, state = self.read_state(db, project_id, branch_id)
            self.assert_head(branch, expected)
            if op == 'contract':
                allowed = {'title', 'genre', 'theme', 'conflict', 'audience', 'pov', 'style', 'target_chars', 'chapter_target', 'protagonist_id', 'mode', 'timeline_unit',*PROSE_KEYS,*PLANNING_KEYS,*EMOTION_KEYS,*EDITORIAL_KEYS}
                changes = {k: v for k, v in data.items() if k in allowed}
                from .story_time import time_policy
                time_policy(changes)
                validate_prose_fields(changes)
                validate_planning_fields(changes)
                validate_emotion_fields(changes)
                validate_editorial_fields(changes)
                if any(key in changes and changes[key] != state['contract'].get(key) for key in (*PLANNING_KEYS, *EMOTION_KEYS, 'language_prompt', 'language_prompt_enabled')):
                    state['plan_version'] += 1
                if 'chapter_target' in changes:
                    changes['chapter_target'] = int(changes['chapter_target'])
                    require(1 <= changes['chapter_target'] <= 100000, 'INVALID_TARGET', '章节目标字数需在 1 至 100000 之间。')
                if changes.get('protagonist_id'):
                    require(changes['protagonist_id'] in {c['id'] for c in state['characters']}, 'INVALID_CHARACTER', '请选择本作品中的主角。')
                if 'target_chars' in changes:
                    changes['target_chars'] = int(changes['target_chars'])
                    require(1000 <= changes['target_chars'] <= 100000000, 'INVALID_BUDGET', '目标字数须在一千至一亿之间。')
                    allocated = sum(v['target_chars'] for v in state['volumes'])
                    assigned = 0
                    remainder = changes['target_chars'] - len(state['volumes'])
                    for i, volume in enumerate(state['volumes']):
                        volume['target_chars'] = changes['target_chars'] - assigned if i == len(state['volumes']) - 1 else 1 + int(remainder * volume['target_chars'] / allocated)
                        assigned += volume['target_chars']
                    state['plan_version'] += 1
                require(bool(str(changes.get('title', state['contract']['title'])).strip()), 'INVALID_TITLE', '作品名称不能为空。')
                state['contract'].update(changes)
                state['style_version'] += 1
            elif op=='prose_policy':
                current=prose_policy(state['contract'])
                fields=validate_prose_fields({'anti_ai_prompt':data.get('prompt',current['prompt']),'anti_ai_enabled':data.get('enabled',current['enabled'])})
                if all(key in state['contract'] for key in PROSE_KEYS) and all(state['contract'][key]==value for key,value in fields.items()):return {'head':branch['head'],'unchanged':True}
                state['contract'].update(fields)
                state['style_version']+=1
            elif op == 'planning_policy':
                current = planning_policy(state['contract'])
                fields = validate_planning_fields({'planning_prompt': data.get('prompt', current['prompt']),
                                                  'planning_prompt_enabled': data.get('enabled', current['enabled'])})
                if all(key in state['contract'] and state['contract'][key] == value for key, value in fields.items()):
                    return {'head': branch['head'], 'unchanged': True}
                state['contract'].update(fields)
                state['plan_version'] += 1
            elif op == 'emotion_policy':
                current = emotion_policy(state['contract'])
                fields = validate_emotion_fields({'emotion_prompt': data.get('prompt', current['prompt']),
                                                 'emotion_prompt_enabled': data.get('enabled', current['enabled'])})
                if all(key in state['contract'] and state['contract'][key] == value for key, value in fields.items()):
                    return {'head': branch['head'], 'unchanged': True}
                state['contract'].update(fields)
                state['style_version'] += 1
                state['plan_version'] += 1
            elif op == 'memory_settings':
                state['contract']['memory_settings'] = validate_memory_settings(data)
            elif op in {kind + '_policy' for kind in EDITORIAL_PROMPTS}:
                kind = op.removesuffix('_policy')
                current = editorial_policy(state['contract'], kind)
                keys = EDITORIAL_PROMPTS[kind][0]
                fields = validate_editorial_fields({keys[0]: data.get('prompt', current['prompt']),
                                                   keys[1]: data.get('enabled', current['enabled'])})
                if all(key in state['contract'] and state['contract'][key] == value for key, value in fields.items()):
                    return {'head': branch['head'], 'unchanged': True}
                state['contract'].update(fields)
                state['style_version'] += 1
                if kind == 'language':
                    state['plan_version'] += 1
            elif op == 'world':
                bible = copy.deepcopy(data.get('world_bible', state['world_bible']))
                atlas = copy.deepcopy(data.get('world_map', state['world_map']))
                validate_world(bible, atlas)
                state.update(world_bible=bible, world_map=atlas)
                state['plan_version'] += 1
            elif op == 'book_plan':
                for key in ('story_outline', 'ending'):
                    require(isinstance(data.get(key, ''), str), 'INVALID_PLAN', '全书规划请填写文字。')
                    state['contract'][key] = data.get(key, '')
                state['plan_version'] += 1
            elif op == 'plan_batch':
                volume_id = data.get('volume_id')
                require(any(v['id'] == volume_id for v in state['volumes']), 'INVALID_VOLUME', '请选择要规划的卷。')
                count = data.get('count')
                require(isinstance(count, int) and not isinstance(count, bool) and count > 0, 'INVALID_PLAN', '章节计划数量请填写正整数。')
                plans = ordered_plans(state, volume_id)
                start = len(plans) + 1
                for i in range(count):
                    state['plans'].append({'id':uid('plan'), 'volume_id':volume_id, 'unit_id':'', 'title':'未命名章节',
                        'order':start+i, 'goal':'', 'pov':state['contract']['protagonist_id'], 'world_start':state['world_day'], 'world_end':state['world_day'], 'scenes':[]})
                state['plan_version'] += 1
            elif op == 'reorder_plan':
                plan = next((p for p in state['plans'] if p['id'] == data.get('id')), None)
                require(plan and data.get('direction') in ('up', 'down'), 'INVALID_PLAN', '请选择章节计划和移动方向。')
                plans = ordered_plans(state, plan['volume_id'])
                index = plans.index(plan); target = index + (-1 if data['direction'] == 'up' else 1)
                require(0 <= target < len(plans), 'INVALID_PLAN_ORDER', '这项计划已在边界位置。')
                plans[index], plans[target] = plans[target], plans[index]
                for order, item in enumerate(plans, 1):
                    item['order'] = order
                state['plan_version'] += 1
            elif op == 'world_day':
                day = float(data.get('day', 0))
                require(day >= state['world_day'], 'TIME_REWIND', '当前世界时间不能倒退；历史场景请在章节中单独设置。')
                require(bool(data.get('reason', '').strip()), 'MISSING_REASON', '作者时间跳跃需要说明。')
                state['world_day'] = day
                state['clock_floor'] = day
            elif op in collections:
                key = collections[op]
                record = copy.deepcopy(data)
                record.setdefault('id', uid(op))
                require(isinstance(record['id'], str) and re.fullmatch(r'[A-Za-z0-9_-]{1,160}', record['id']), 'INVALID_ID', '稳定标识只能包含英文字母、数字、下划线和连字符。')
                existing = next((x for x in state[key] if x['id'] == record['id']), None)
                if op == 'fact':
                    require(record.get('kind') in ('author', 'world', 'belief', 'reader'), 'INVALID_FACT_KIND', '请选择设定、世界事实、人物信念或读者披露。')
                    self._validate_source(db, project_id, state, record.get('source', {}))
                    require(bool(record.get('text', '').strip()), 'INVALID_FACT', '记忆内容不能为空。')
                    for cid in record.get('known_by', []):
                        require(cid in {c['id'] for c in state['characters']}, 'INVALID_CHARACTER', '获知人物不属于本作品。')
                    if record.get('acquired_day') is not None and record.get('world_day') is not None:
                        require(float(record['acquired_day']) >= float(record['world_day']) or record['kind'] == 'belief', 'KNOWLEDGE_BEFORE_EVENT', '获知已发生事实的时间不能早于事实发生；提前猜测请保存为人物信念。')
                if op == 'character':
                    require(bool(record.get('name', '').strip()), 'INVALID_CHARACTER', '人物姓名不能为空。')
                    if not existing or any(record.get(k, existing.get(k)) != existing.get(k) for k in ('location', 'injury', 'goal')):
                        record['state_at_day'] = state['world_day']
                if op == 'promise':
                    require(record.get('status') in ('提出', '推进', '部分兑现', '兑现', '明确放弃', '待重规划'), 'INVALID_PROMISE_STATUS', '未知的承诺状态。')
                    if record.get('status') in ('部分兑现', '兑现'):
                        require(record.get('source', {}).get('type') == 'text', 'MISSING_REQUIRED_EVIDENCE', '兑现必须有正式正文的实际回应，不能仅依据计划。')
                        self._validate_source(db, project_id, state, record['source'])
                if op == 'milestone':
                    if existing:
                        for lock, field in [('time', 'day'), ('core_event', 'core_event'), ('participation', 'participation'), ('outcome', 'outcome')]:
                            if existing.get('locks', {}).get(lock) and record.get(field, existing.get(field)) != existing.get(field):
                                require(record.get('unlock_reason', '').strip(), 'LOCKED_FIELD', '修改锁定项需要明确填写变更理由；其他锁定项继续保留。', 409)
                    if record.get('day') is not None:
                        record['day'] = float(record['day'])
                        require(record['day'] >= 0, 'INVALID_DAY', '事件日期不能为负数。')
                    if record.get('occurred_chapter_id'):
                        require(record['occurred_chapter_id'] in {c['id'] for c in state['chapters']}, 'MISSING_REQUIRED_EVIDENCE', '事件发生需要关联当前正式章节。')
                    # Validate the graph before committing.
                    check = dict(state, milestones=[record])
                    graph = timeline_validate(check)
                    require(not any('循环' in r['message'] or '不存在' in r['message'] for r in graph['results']), 'INVALID_DEPENDENCY', '前置条件有循环或引用缺失。')
                if op in ('milestone', 'plan', 'unit', 'volume'):
                    require(op == 'volume' or record.get('volume_id', record['id']) in {v['id'] for v in state['volumes']}, 'INVALID_VOLUME', '关联卷不属于当前作品。')
                    state['plan_version'] += 1
                if op == 'style':
                    require(record.get('priority') in ('must_fix', 'review', 'optional'), 'INVALID_RULE', '请选择规则等级。')
                    state['style_version'] += 1
                if op == 'plan':
                    if record.get('chapter_id'):
                        linked = next((c for c in state['chapters'] if c['id']==record['chapter_id']),None) or next((d for d in self.active_drafts(db,project_id,branch_id) if d['chapter_id']==record['chapter_id']),None)
                        require(linked and linked['volume_id']==record['volume_id'],'INVALID_CHAPTER_PLAN','请选择当前分支中属于本卷的章节。',409)
                        previous = linked_plan(state,linked)
                        require(not previous or previous['id']==record['id'],'CHAPTER_PLAN_EXISTS','本章已有规划，请编辑已有规划。',409)
                    if 'order' in record:
                        require(isinstance(record['order'], int) and record['order'] > 0, 'INVALID_PLAN_ORDER', '章节计划顺序请填写正整数。')
                    require(float(record.get('world_start', 0)) <= float(record.get('world_end', record.get('world_start', 0))), 'INVALID_TIME_RANGE', '场景开始时间不能晚于结束时间。')
                    for scene in record.get('scenes', []):
                        scene.setdefault('id', uid('scene'))
                    if record.get('unit_id'):
                        unit = next((u for u in state['units'] if u['id'] == record['unit_id']), None)
                        require(unit and unit['volume_id'] == record['volume_id'], 'INVALID_UNIT', '剧情单元与章节必须属于同一卷。')
                if op == 'volume':
                    record.setdefault('seq', existing['seq'] if existing else max(v['seq'] for v in state['volumes']) + 1)
                    require(isinstance(record['seq'], int) and record['seq'] > 0 and not any(v['id'] != record['id'] and v['seq'] == record['seq'] for v in state['volumes']), 'INVALID_VOLUME_ORDER', '卷序号需要为未重复的正整数。')
                    record['target_chars'] = int(record.get('target_chars', 0))
                    require(record['target_chars'] >= 1, 'INVALID_BUDGET', '卷目标字数必须大于零。')
                    if 'chapter_count_estimate' in record:
                        from .chapter_segments import estimate_chapters
                        estimate_chapters(state, record, record['chapter_count_estimate'])
                if op == 'protected':
                    require(bool(record.get('text', '').strip()), 'INVALID_PROTECTION', '保护原句不能为空。')
                if op == 'unit' and existing and record.get('volume_id') != existing.get('volume_id'):
                    require(not any(p.get('unit_id') == record['id'] for p in state['plans']), 'UNIT_HAS_PLANS', '请先调整单元内章节的归属，再移动剧情单元。', 409)
                if op == 'unit' and 'seq' in record:
                    require(isinstance(record['seq'], int) and record['seq'] > 0, 'INVALID_PLAN_ORDER', '剧情单元顺序请填写正整数。')
                if op == 'unit' and ('chapter_start' in record or 'chapter_end' in record):
                    from .chapter_segments import normalize_range, range_of
                    normalize_range(record)
                    bounds = range_of(record)
                    if bounds:
                        for other in state['units']:
                            theirs = range_of(other)
                            require(other['id'] == record['id'] or other['volume_id'] != record['volume_id'] or not theirs
                                    or bounds[1] < theirs[0] or bounds[0] > theirs[1],
                                    'CHAPTER_RANGE_OVERLAP', '章节范围与同卷其他章段重叠，请调整起止章号。')
                    elif existing:
                        for field in ('chapter_start', 'chapter_end', 'range_scope'):
                            existing.pop(field, None)
                    for field in ('turning_point', 'pacing'):
                        require(isinstance(record.get(field, ''), str), 'INVALID_PLAN', '章段转折与张弛请填写文字。')
                if existing:
                    existing.update(record)
                else:
                    state[key].append(record)
                if op == 'plan' and 'order' in record:
                    active = next(p for p in state['plans'] if p['id'] == record['id'])
                    rest = [p for p in ordered_plans(state, record['volume_id']) if p['id'] != record['id']]
                    rest.insert(min(record['order'] - 1, len(rest)), active)
                    for order, item in enumerate(rest, 1):
                        item['order'] = order
                if op == 'volume':
                    state['contract']['target_chars'] = sum(v['target_chars'] for v in state['volumes'])
            else:
                raise AppError('INVALID_OPERATION', '未知的修改类型。')
            head = self._commit(db, project_id, branch_id, state, '更新' + {'contract': '创作契约','prose_policy':'去 AI 味提示词','planning_policy':'规划提示词','emotion_policy':'人物情感描写提示词', **{kind + '_policy': spec[2] for kind, spec in EDITORIAL_PROMPTS.items()}, 'world_day': '世界时间', 'character': '人物档案', 'milestone': '时间线节点', 'fact': '确认记忆', 'promise': '叙事承诺', 'plan': '章节计划', 'unit': '剧情单元', 'style': '语言规范', 'protected': '原句保护', 'volume': '卷预算'}.get(op, op), expected)
            return {'head': head}

    def create_draft(self, project_id, branch_id, data):
        with self.transaction() as db:
            branch, state = self.read_state(db, project_id, branch_id)
            if data.get('expected_head'):
                self.assert_head(branch, data['expected_head'])
            chapter_id = data.get('chapter_id')
            review_session = data.get('review_session', False)
            require(isinstance(review_session, bool), 'INVALID_INPUT', '审校状态需要使用布尔值。')
            review_source = None
            if review_session:
                current = next((c for c in state['chapters'] if c['id'] == chapter_id), None)
                require(current, 'NOT_FOUND', '请选择当前分支中已保存的章节。', 404)
                require(data.get('expected_revision_id') == current['revision_id'], 'STALE_MANUSCRIPT', '已保存正文已有更新，请选择最新版本后重新审核。', 409)
                review_source = self.revision_from_db(db, project_id, current['revision_id'])
            drafts=self.active_drafts(db,project_id,branch_id)
            plan_id=data.get('plan_id')
            if not chapter_id and plan_id:
                bound_plan=next((p for p in state['plans'] if p['id']==plan_id),{})
                formal=next((c for c in state['chapters'] if c.get('plan_id')==plan_id or c['id']==bound_plan.get('chapter_id')),None)
                if formal:
                    require(not data.get('generation'),'CHAPTER_ALREADY_SAVED','该章节已有正式正文，请继续下一章，或打开正文修订。',409)
                    chapter_id=formal['id']
                else:
                    candidates=[d for d in drafts if d.get('plan_id')==plan_id]
                    if candidates:
                        layout=draft_layout(state,drafts);preferred=layout[candidates[0]['id']]['preferred_draft_id']
                        candidate=next(d for d in candidates if d['id']==preferred)
                        require(not data.get('generation') or not candidate.get('text','').strip(),'DRAFT_ALREADY_EXISTS','本章已有草稿，请先审核保存，或打开原稿重写。',409,details={'draft_id':preferred})
                        require(not data.get('generation') or not data.get('reserved_seq') or layout[preferred]['seq']==data['reserved_seq'],'CHAPTER_SLOT_CHANGED','本章草稿位置已更新，模型响应已保留，请刷新后处理。',409)
                        return dict(self.project_draft(db,state,project_id,branch_id,candidate),reused=True,status='draft')
            if not chapter_id and data.get('generation'):
                volume_id=data.get('volume_id') or state['volumes'][0]['id']
                layout=draft_layout(state,drafts)
                empty=next((d for d in reversed(drafts) if not d.get('plan_id') and d.get('volume_id')==volume_id and not d.get('text','').strip() and not d.get('is_processing') and not any(c['id']==d['chapter_id'] for c in state['chapters']) and (not data.get('reserved_seq') or layout[d['id']]['seq']==data['reserved_seq'])),None)
                if empty:return dict(self.project_draft(db,state,project_id,branch_id,empty),reused=True,status='draft')
            if chapter_id:
                if data.get('reuse', False) or plan_id:
                    rows = db.execute("SELECT * FROM drafts WHERE project_id=? AND branch_id=? AND status='draft' ORDER BY updated_at DESC", (project_id, branch_id)).fetchall()
                    for row in rows:
                        saved = json.loads(row['payload'])
                        if saved.get('chapter_id') == chapter_id:
                            current = next((c for c in state['chapters'] if c['id'] == chapter_id), None)
                            if review_session and (saved.get('origin_revision_id') != current['revision_id'] or draft_signature(saved) != draft_signature(review_source)):
                                continue
                            if current:
                                saved['seq'] = current['seq']
                            version = row['version']
                            if review_session and not saved.get('review_session') and not next((d.get('is_processing') for d in drafts if d['id']==row['id']), False):
                                saved['review_session'] = True
                                version += 1
                                db.execute('UPDATE drafts SET payload=?,version=?,updated_at=? WHERE id=?', (dump(saved),version,now(),row['id']))
                            return dict(self.project_draft(db,state,project_id,branch_id,saved), version=version, base_commit=row['base_commit'], reused=True)
                chapter = next((c for c in state['chapters'] if c['id'] == chapter_id), None)
                require(chapter, 'NOT_FOUND', '章节不在当前分支中。', 404)
                draft = self.revision_from_db(db, project_id, chapter['revision_id'])
                # A human revision is a new edit, not a second commit for the original job.
                for key in ('job_id', 'accepted_commit', 'accepted_revision'):
                    draft.pop(key, None)
                draft['origin_revision_id'] = chapter['revision_id']
                draft.update({k: chapter[k] for k in ('seq', 'volume_id', 'unit_id') if k in chapter})
            else:
                plan = next((p for p in state['plans'] if p['id'] == data.get('plan_id')), {})
                chapter_id = uid('chapter')
                reserved=self.reserved_slots(db,project_id,branch_id,data.get('job_id'))
                seq=max([next_draft_seq(state,drafts)-1,*reserved])+1
                if data.get('generation') and data.get('reserved_seq'):
                    seq=data['reserved_seq'];used={c['seq'] for c in state['chapters']}|{v['seq'] for v in draft_layout(state,drafts).values()}|reserved
                    require(isinstance(seq,int) and seq>0 and seq not in used,'CHAPTER_SLOT_CHANGED','本章位置已更新，模型响应已保留，请刷新后处理。',409)
                draft = {'chapter_id': chapter_id, 'title': plan.get('title', '未命名章节'), 'seq': seq, 'text': '', 'volume_id': plan.get('volume_id', state['volumes'][0]['id']), 'unit_id': plan.get('unit_id', ''), 'pov': plan.get('pov', state['contract'].get('protagonist_id', '')), 'world_start': plan.get('world_start', state['world_day']), 'world_end': plan.get('world_end', state['world_day']), 'scenes': copy.deepcopy(plan.get('scenes', [])), 'goal': plan.get('goal', '')}
                draft['plan_id'] = plan.get('id')
            draft.update({k: v for k, v in data.items() if k in ('title', 'text', 'volume_id', 'unit_id', 'pov', 'world_start', 'world_end', 'goal', 'scenes', 'target_chars')})
            draft.update({'id': uid('draft'), 'chapter_id': chapter_id, 'changes': [], 'review': None, 'plan_version': state['plan_version'], 'style_version': state['style_version'], 'context_manifest': [], 'model_review': None})
            if review_session: draft['review_session'] = True
            else: draft.pop('review_session', None)
            draft['target_chars'] = chapter_quality(state, draft)['target_chars']
            draft.pop('revision_id', None)
            timestamp = now()
            db.execute('INSERT INTO drafts VALUES(?,?,?,?,?,?,?,?,?)', (draft['id'], project_id, branch_id, branch['head'], dump(draft), 1, 'draft', timestamp, timestamp))
            return dict(self.project_draft(db,state,project_id,branch_id,draft), version=1, base_commit=branch['head'])

    def draft(self, project_id, branch_id, draft_id):
        with self.connect() as db:
            row = self.one(db, 'SELECT * FROM drafts WHERE id=? AND project_id=? AND branch_id=?', (draft_id, project_id, branch_id))
            payload = json.loads(row['payload'])
            _, state = self.read_state(db, project_id, branch_id)
            return dict(self.project_draft(db,state,project_id,branch_id,payload), version=row['version'], base_commit=row['base_commit'], status=row['status'])

    def update_draft(self, project_id, branch_id, draft_id, data):
        with self.transaction() as db:
            row = self.one(db, 'SELECT * FROM drafts WHERE id=? AND project_id=? AND branch_id=?', (draft_id, project_id, branch_id))
            require(row['status'] == 'draft', 'DRAFT_ACCEPTED', '草稿已采纳；如需继续修改，请创建新修订。', 409)
            require(data.get('version') == row['version'], 'STALE_DRAFT', '草稿被其他页面更新，请重新载入。', 409)
            payload = json.loads(row['payload'])
            old_text = payload.get('text', '')
            old_signature = draft_signature(payload)
            payload.update({k: v for k, v in data.items() if k in ('text', 'title', 'volume_id', 'unit_id', 'pov', 'world_start', 'world_end', 'scenes', 'goal', 'target_chars')})
            if data.get('target_chars') is not None:
                payload['target_chars'] = int(data['target_chars'])
                require(1 <= payload['target_chars'] <= 100000, 'INVALID_TARGET', '章节目标字数需在 1 至 100000 之间。')
            require(isinstance(payload.get('title'), str) and 0 < len(payload['title'].strip()) <= 120, 'INVALID_TITLE', '章节标题须为 1 至 120 个字符。')
            require(len(payload.get('text', '')) <= 1000000, 'TEXT_TOO_LARGE', '单章正文超过本地版一百万字符上限。', 413)
            if old_text != payload.get('text', ''):
                payload['review'] = None
                payload['model_review'] = None
                # A manual edit invalidates model inferences; all new prose is still indexed at save.
                payload['changes'] = []
                payload.pop('story_summary', None)
            if old_signature != draft_signature(payload):
                payload['review'] = None
                payload['model_review'] = None
            require(float(payload.get('world_start', 0)) <= float(payload.get('world_end', 0)), 'INVALID_TIME_RANGE', '开始时间不能晚于结束时间。')
            db.execute('UPDATE drafts SET payload=?,version=version+1,updated_at=? WHERE id=?', (dump(payload), now(), draft_id))
            _,state=self.read_state(db,project_id,branch_id)
            return dict(self.project_draft(db,state,project_id,branch_id,payload), version=row['version']+1, base_commit=row['base_commit'])

    def undo_ai_edit(self, project_id, branch_id, draft_id, data):
        with self.transaction() as db:
            self.assert_head(self.branch(db, project_id, branch_id), data.get('expected_head'))
            row = self.one(db, "SELECT * FROM drafts WHERE id=? AND project_id=? AND branch_id=? AND status='draft'", (draft_id, project_id, branch_id))
            require(row['version'] == data.get('version'), 'STALE_DRAFT', '编辑稿已更新，请重新打开修改记录。', 409)
            active = next((d for d in self.active_drafts(db, project_id, branch_id) if d['id'] == draft_id and d.get('is_processing')), None)
            require(not active, 'DRAFT_BUSY', '请等当前任务结束后撤回修改。', 409)
            draft = json.loads(row['payload'])
            require(draft.get('rewrite_history'), 'NO_EDIT_HISTORY', '本稿没有可撤回的 AI 修改。', 409)
            previous = draft['rewrite_history'].pop()
            draft.setdefault('undone_edits', []).append({'title': draft['title'], 'text': draft['text'], 'created_at': now()})
            for key in ('title', 'text', 'target_chars', 'context_manifest', 'planning_context', 'memory_retrieval'):
                if key in previous:
                    draft[key] = copy.deepcopy(previous[key])
            draft.update(review=None, model_review=None, changes=[], last_ai_edit=None)
            draft.pop('story_summary', None)
            draft.pop('repair_targets', None)
            db.execute('UPDATE drafts SET payload=?,version=version+1,updated_at=? WHERE id=?', (dump(draft), now(), draft_id))
        return self.draft(project_id, branch_id, draft_id)

    def rebase_draft(self, project_id, branch_id, draft_id, expected):
        with self.transaction() as db:
            branch, state = self.read_state(db, project_id, branch_id)
            self.assert_head(branch, expected)
            row = self.one(db, 'SELECT * FROM drafts WHERE id=? AND project_id=? AND branch_id=? AND status=?', (draft_id, project_id, branch_id, 'draft'))
            draft = json.loads(row['payload'])
            draft.update({'review': None, 'plan_version': state['plan_version'], 'style_version': state['style_version']})
            db.execute('UPDATE drafts SET base_commit=?,payload=?,version=version+1,updated_at=? WHERE id=?', (expected, dump(draft), now(), draft_id))
        return self.draft(project_id, branch_id, draft_id)

    def revise_candidate(self,project_id,branch_id,draft_id,data):
        with self.transaction() as db:
            branch,state=self.read_state(db,project_id,branch_id);self.assert_head(branch,data.get('expected_head'))
            row=self.one(db,"SELECT * FROM drafts WHERE id=? AND project_id=? AND branch_id=? AND status='draft'",(draft_id,project_id,branch_id))
            require(row['version']==data.get('version'),'STALE_DRAFT','候选稿已更新，请重新打开。',409)
            draft=json.loads(row['payload']);projected=self.project_draft(db,state,project_id,branch_id,draft)
            target=next((c for c in state['chapters'] if c['id']==projected.get('formal_chapter_id')),None)
            require(target,'CHAPTER_NOT_SAVED','本章尚无正式正文，可以直接审核并保存这份草稿。',409)
            active=next((d for d in self.active_drafts(db,project_id,branch_id) if d['id']==draft_id and d.get('is_processing')),None)
            require(not active,'DRAFT_BUSY','本稿正在处理，请等当前步骤结束后再作为修订。',409)
            draft.setdefault('candidate_original_chapter_id',draft['chapter_id'])
            draft.update({'chapter_id':target['id'],'seq':target['seq'],'origin_revision_id':target['revision_id'],'review':None,'model_review':None,'plan_version':state['plan_version'],'style_version':state['style_version']})
            db.execute('UPDATE drafts SET payload=?,base_commit=?,version=version+1,updated_at=? WHERE id=?',(dump(draft),branch['head'],now(),draft_id))
        return self.draft(project_id,branch_id,draft_id)

    def review_draft(self, project_id, branch_id, draft_id):
        with self.transaction() as db:
            branch, state = self.read_state(db, project_id, branch_id)
            row = self.one(db, 'SELECT * FROM drafts WHERE id=? AND project_id=? AND branch_id=?', (draft_id, project_id, branch_id))
            draft = json.loads(row['payload'])
            self.check_proposal_source(db,project_id,branch_id,draft)
            report = review_text(state, draft)
            report['base_commit'] = branch['head']
            model = draft.get('model_review')
            if model and model.get('signature') == draft_signature(draft) and model.get('base_commit') == branch['head'] and model.get('style_version') == state['style_version'] and model.get('plan_version') == state['plan_version']:
                report['issues'].extend(model.get('issues', []))
                report['model_checked'] = True
                report['model_passed'] = model['passed']
                report['model_requirements_current'] = model.get('requirements_current', True)
                report['model_summary'] = model['summary']
                report['model_layers'] = copy.deepcopy(model.get('layers',{}))
                report['review_format'] = 'layered' if model.get('layers') else 'legacy'
                report['checks'].append('模型分层审校 · 语言优先' if model.get('layers') else '旧版模型综合审核')
            report['issues']=ordered_issues(report['issues'])
            report['layers']=review_layers(report['issues'],model if report.get('model_checked') else None)
            draft['review'] = report
            db.execute('UPDATE drafts SET payload=?,version=version+1,updated_at=? WHERE id=?', (dump(draft), now(), draft_id))
        return self.draft(project_id, branch_id, draft_id)

    def resolve_issue(self, project_id, branch_id, draft_id, data):
        with self.transaction() as db:
            row = self.one(db, 'SELECT * FROM drafts WHERE id=? AND project_id=? AND branch_id=? AND status=?', (draft_id, project_id, branch_id, 'draft'))
            require(row['version'] == data.get('version'), 'STALE_DRAFT', '正文或审校版本已变化。', 409)
            draft = json.loads(row['payload'])
            report = draft.get('review')
            require(report and report['draft_hash'] == digest(draft['text']), 'STALE_REVIEW', '审校已过期，请重新检查。', 409)
            item = next((i for i in report['issues'] if i['issue_id'] == data.get('issue_id')), None)
            require(item, 'NOT_FOUND', '审校问题不存在。', 404)
            require(item['severity'] != 'must_fix', 'HARD_ISSUES', '明确硬约束不能通过忽略绕过。', 409)
            reason = str(data.get('reason', '')).strip()
            require(bool(reason), 'MISSING_REASON', '保留本次表达需要说明理由。')
            item.update({'resolution': 'kept', 'resolution_reason': reason})
            report['layers']=review_layers(report['issues'],{'layers':report.get('model_layers',{})})
            db.execute('UPDATE drafts SET payload=?,version=version+1,updated_at=? WHERE id=?', (dump(draft), now(), draft_id))
        return self.draft(project_id, branch_id, draft_id)

    def patch_preview(self, project_id, branch_id, draft_id, data):
        draft = self.draft(project_id, branch_id, draft_id)
        require(draft['version'] == data.get('version'), 'STALE_DRAFT', '草稿已更新，请重新生成局部建议。', 409)
        before, after = data.get('before', ''), data.get('after', '')
        require(before and before in draft['text'], 'STALE_PATCH', '原句已经变化，不能应用旧修改。', 409)
        with self.connect() as db:
            _, state = self.read_state(db, project_id, branch_id)
        protected = [p for p in state.get('protected_spans', []) if p.get('chapter_id') == draft['chapter_id'] and p.get('text', '') in before and p.get('text', '') not in after]
        return {'before': before, 'after': after, 'risks': meaning_risks(before, after), 'protected': protected, 'draft_version': draft['version'], 'source_hash': digest(draft['text'])}

    def apply_patch(self, project_id, branch_id, draft_id, data):
        preview = self.patch_preview(project_id, branch_id, draft_id, data)
        require(not preview['protected'], 'PROTECTED_MEANING', '受保护原句不能通过普通语言修改删除；请先显式变更保护规则。', 409)
        require(not preview['risks'] or data.get('confirm_meaning'), 'MEANING_REVIEW_REQUIRED', '检测到承诺、否定或时间变化，需要在对照窗口明确确认。', 409, details=preview)
        draft = self.draft(project_id, branch_id, draft_id)
        return self.update_draft(project_id, branch_id, draft_id, {'version': draft['version'], 'text': draft['text'].replace(data['before'], data['after'], 1)})

    def impact(self, project_id, branch_id, chapter_id):
        with self.connect() as db:
            _, state = self.read_state(db, project_id, branch_id)
            chapter = next((c for c in state['chapters'] if c['id'] == chapter_id), None)
            if not chapter:
                return {'explicit': [], 'possible': [], 'facts': []}
            rid = chapter['revision_id']
            facts = [f for f in state['facts'] if f.get('source', {}).get('revision_id') == rid]
            explicit = []
            for c in state['chapters']:
                rev = self.revision_from_db(db, project_id, c['revision_id'])
                if rid in {s.get('revision_id') for s in rev.get('context_manifest', [])}:
                    explicit.append({'id': c['id'], 'title': c['title'], 'seq': c['seq']})
            explicit_ids = {c['id'] for c in explicit}
            possible = [c for c in state['chapters'] if c['seq'] > chapter['seq'] and c['id'] not in explicit_ids]
            return {'explicit': explicit, 'possible': possible, 'facts': facts, 'note': '明确依赖来自生成时的资料清单；潜在影响按后文范围提示，不能穷尽文学上的连锁变化。'}

    def save_manuscript(self, project_id, branch_id, draft_id, data):
        """An author's explicit save is independent of the editorial workflow."""
        require(not data.get('automatic'), 'INVALID_OPERATION', '手动保存和自动写作使用不同入口。')
        return self.accept_draft(project_id, branch_id, draft_id, data, author_save=True)

    def _check_author_save(self, db, project_id, branch_id, draft):
        for row in db.execute("SELECT jobs.status,jobs.payload FROM jobs JOIN runs ON runs.id=jobs.run_id WHERE runs.project_id=? AND runs.branch_id=? AND runs.status IN ('running','paused')", (project_id, branch_id)):
            if json.loads(row['payload']).get('draft_id') == draft['id']:
                require(row['status'] not in ('queued','preparing','planning','writing','rewriting','reviewing','committing'),
                        'DRAFT_BUSY', '本章任务还在处理，请完成或暂停后再保存正文。', 409)

    @staticmethod
    def _review_status_at_save(draft, state, head):
        report = draft.get('review')
        if not report:
            return 'stale' if draft.get('model_review') else 'not_reviewed'
        if report.get('model_requirements_current') is False:
            return 'stale'
        if (report.get('draft_hash') != digest(draft['text']) or report.get('base_commit') != head
                or report.get('plan_version') != state['plan_version'] or report.get('style_version') != state['style_version']):
            return 'stale'
        if not report.get('model_checked'):
            return 'not_reviewed'
        return 'passed' if report.get('model_passed') and not any(i['severity']=='must_fix' for i in report.get('issues',[])) else 'issues'

    def _finish_author_save_task(self, db, draft, state):
        if not draft.get('job_id'):
            return False
        task = db.execute('SELECT jobs.id,jobs.run_id,runs.payload,runs.status FROM jobs JOIN runs ON runs.id=jobs.run_id WHERE jobs.id=?', (draft['job_id'],)).fetchone()
        if not task or task['status'] in ('cancelled','deleted'):
            return False
        config = json.loads(task['payload'])
        db.execute("UPDATE jobs SET status='completed',phase='completed',error=NULL,updated_at=? WHERE id=?", (now(), task['id']))
        remaining = False
        if config.get('operation','generate') == 'generate':
            jobs = db.execute('SELECT seq,status FROM jobs WHERE run_id=?', (task['run_id'],)).fetchall()
            remaining = any(j['status'] not in ('completed','cancelled') for j in jobs)
            if config.get('writing_scope') == 'book':
                remaining = remaining or not book_progress(state, config)['complete']
            elif config.get('writing_scope') == 'volume':
                remaining = remaining or not volume_progress(state, config)['complete']
            else:
                remaining = remaining or sum(j['seq'] > 0 and j['status']=='completed' for j in jobs) < int(config.get('max_chapters') or 1)
        db.execute('UPDATE runs SET status=? WHERE id=?', ('paused' if remaining else 'completed', task['run_id']))
        message = '作者已手动保存当前正文。' + ('剩余写作任务已暂停，可在任务中恢复。' if remaining else '')
        db.execute('INSERT INTO job_events(job_id,phase,message,created_at) VALUES(?,?,?,?)', (task['id'],'completed',message,now()))
        return remaining

    def _refresh_story_clock(self, db, project_id, head, state):
        # Author-set clock floors survive edits; replaced chapter endpoints do not.
        if 'clock_floor' not in state:
            history = self.ancestors(db, project_id, head)
            floor = 0
            for commit_id in reversed(history):
                row = self.one(db, 'SELECT message,state FROM commits WHERE id=?', (commit_id,))
                old_state = json.loads(row['state'])
                if commit_id == history[-1] or row['message'] == '更新世界时间':
                    floor = max(floor, float(old_state.get('world_day', 0)))
            state['clock_floor'] = floor
        state['world_day'] = max([float(state.get('clock_floor', 0))]
                                 + [float(c.get('world_end') or 0) for c in state['chapters']])

    def accept_draft(self, project_id, branch_id, draft_id, data, *, author_save=False):
        with self.transaction() as db:
            row = self.one(db, 'SELECT * FROM drafts WHERE id=? AND project_id=? AND branch_id=?', (draft_id, project_id, branch_id))
            draft = json.loads(row['payload'])
            if row['status'] == 'accepted':
                return {'head': draft['accepted_commit'], 'revision_id': draft.get('accepted_revision'), 'chars': count_chars(draft['text']), 'already_accepted': True}
            require(row['status'] == 'draft', 'DRAFT_CLOSED', '请先从回收站恢复这一章。', 409)
            branch, state = self.read_state(db, project_id, branch_id)
            self.assert_head(branch, data.get('expected_head'))
            if data.get('automatic') and draft.get('job_id'):
                task = self.one(db, 'SELECT runs.status AS run_status, jobs.status AS job_status FROM jobs JOIN runs ON runs.id=jobs.run_id WHERE jobs.id=?', (draft['job_id'],))
                require(task['run_status'] == 'running' and task['job_status'] == 'committing', 'RUN_NOT_ACTIVE', '任务已暂停或取消，晚到结果只保留为草稿。', 409)
            require(data.get('version') == row['version'], 'STALE_DRAFT', '草稿已更新，请刷新后保存。', 409)
            old = next((c for c in state['chapters'] if c['id'] == draft['chapter_id']), None)
            if author_save:
                self._check_author_save(db,project_id,branch_id,draft)
                require(bool(draft.get('text','').strip()), 'EMPTY_MANUSCRIPT', '请先写入正文。', 409)
                require(not old or draft.get('origin_revision_id') == old['revision_id'], 'STALE_MANUSCRIPT', '本章正式正文已有更新，请先查看最新版本。', 409)
                require(not draft.get('origin_revision_id') or old, 'STALE_MANUSCRIPT', '本章已移出正式目录，请先恢复章节。', 409)
            else:
                require(row['base_commit'] == branch['head'], 'STALE_HEAD', '草稿基准过期，请先在当前版本重新检查。', 409)
            policy = chapter_quality(state, draft)
            if not author_save and policy['enforce_length']:
                require(policy['remaining_chars'] == 0, 'CHAPTER_TOO_SHORT', '本章还差 %s 字，请先补足或重写。' % policy['remaining_chars'], 409, details=policy)
            report = draft.get('review')
            if not author_save and policy['require_model_review']:
                require(report and report.get('model_checked') and report.get('model_passed') and report.get('model_requirements_current') is not False, 'MODEL_REVIEW_REQUIRED', '请先完成本章模型审核。', 409)
            if not author_save:
                require(report and report['draft_hash'] == digest(draft['text']) and report.get('base_commit') == branch['head'] and report['plan_version'] == state['plan_version'] and report['style_version'] == state['style_version'], 'REVIEW_REQUIRED', '请先对当前正文和正式版本运行审校。', 409)
                hard = [i for i in report['issues'] if i['severity'] == 'must_fix']
                require(not hard, 'HARD_ISSUES', '仍有明确硬约束问题，不能正式采纳。', 409, details=hard)
            require(draft.get('volume_id') in {v['id'] for v in state['volumes']}, 'INVALID_VOLUME', '草稿关联卷不存在。')
            duplicate=next((c for c in state['chapters'] if draft.get('plan_id') and c.get('plan_id')==draft['plan_id'] and c['id']!=draft['chapter_id']),None)
            require(not duplicate,'CHAPTER_ALREADY_SAVED','同一章节已有正式正文，请先将候选稿作为本章修订，再审核保存。',409)
            projected_seq=self.project_draft(db,state,project_id,branch_id,draft)['seq']
            draft['seq'] = old['seq'] if old else (projected_seq if projected_seq not in {c['seq'] for c in state['chapters']} else max([c['seq'] for c in state['chapters']], default=0) + 1)
            require(author_save or not old or data.get('confirm_impact'), 'IMPACT_REVIEW_REQUIRED', '这是历史正文修订，请在影响预览后明确采纳。', 409)
            draft.pop('review_session', None)
            draft['save_info']={'method':'author' if author_save else 'reviewed_workflow','review_status':self._review_status_at_save(draft,state,branch['head']),'saved_at':now()}
            retained_facts, retained_promises = [], []
            if old:
                old_rid = old['revision_id']
                retained_facts = [copy.deepcopy(f) for f in state['facts'] if f.get('source', {}).get('revision_id') == old_rid]
                retained_promises = [copy.deepcopy(p) for p in state['promises'] if p.get('source', {}).get('revision_id') == old_rid]
                state['chapters'] = [c for c in state['chapters'] if c['id'] != draft['chapter_id']]
                # Never keep a fact whose supporting source has been replaced.
                state['facts'] = [f for f in state['facts'] if f.get('source', {}).get('revision_id') != old_rid]
                for p in state['promises']:
                    if p.get('source', {}).get('revision_id') == old_rid:
                        p['status'] = '待重规划'
                        p['stale_source'] = True
                for milestone in state['milestones']:
                    if milestone.get('occurred_chapter_id') == draft['chapter_id']:
                        milestone['occurred_chapter_id'] = None
                        milestone['revalidation_required'] = True
            revision = self._revision(db, project_id, draft)
            from .evidence import rebind_text_source, text_source
            for item in retained_facts + retained_promises:
                source = item.get('source', {})
                rebound = rebind_text_source(revision, source)
                if rebound:
                    item['source'] = rebound
                    if item in retained_facts:
                        state['facts'].append(item)
                    else:
                        current_promise = next((p for p in state['promises'] if p['id'] == item['id']), None)
                        if current_promise:
                            current_promise.update(item)
                            current_promise.pop('stale_source', None)
            meta = self.chapter_meta(revision)
            meta['id'] = draft['chapter_id']
            state['chapters'].append(meta)
            state['chapters'].sort(key=lambda x: x['seq'])
            # Only author-selected candidates with exact evidence enter formal memory.
            selected = set(data.get('confirm_changes', []))
            for change in draft.get('changes', []):
                if change.get('id') not in selected:
                    continue
                require(change.get('quote') and change['quote'] in draft['text'], 'INVALID_EVIDENCE', '候选变化无法定位最终原句。')
                fact = {k: change.get(k) for k in ('text', 'entity_id', 'property', 'value', 'known_by')}
                fact.update({'id': uid('fact'), 'kind': change.get('kind', 'world'), 'world_day': draft['world_end'], 'acquired_day': draft['world_end'], 'source': text_source(revision, change['quote'])})
                require(fact['kind'] in ('world', 'belief', 'reader'), 'INVALID_FACT_KIND', '模型变化只能作为正文事实、人物信念或读者披露采纳。')
                require(all(cid in {c['id'] for c in state['characters']} for cid in (fact.get('known_by') or [])), 'INVALID_CHARACTER', '候选变化中的获知人物不存在。')
                state['facts'].append(fact)
            if old:
                self._refresh_story_clock(db, project_id, branch['head'], state)
            else:
                state['world_day'] = max(state['world_day'], float(draft.get('world_end', state['world_day'])))
            head = self._commit(db, project_id, branch_id, state, ('修订' if old else '采纳') + '第%s章《%s》' % (draft['seq'], draft['title']), branch['head'], draft.get('job_id'))
            draft['accepted_commit'] = head
            draft['accepted_revision'] = revision['revision_id']
            db.execute("UPDATE drafts SET status='accepted',base_commit=?,payload=?,updated_at=? WHERE id=?", (branch['head'],dump(draft), now(), draft_id))
            remaining_paused = self._finish_author_save_task(db,draft,state) if author_save else False
            if not author_save and draft.get('job_id'):
                db.execute("UPDATE jobs SET status='completed',phase='completed',updated_at=? WHERE id=?", (now(), draft['job_id']))
            return {'head': head, 'revision_id': revision['revision_id'], 'chars': revision['chars'], 'confirmed_changes': len(selected), 'save_info':draft['save_info'],'remaining_tasks_paused':remaining_paused}

    def fork(self, project_id, branch_id, expected, name):
        require(0 < len(name.strip()) <= 80, 'INVALID_BRANCH_NAME', '分支名称须为 1 至 80 个字符。')
        with self.transaction() as db:
            branch = self.branch(db, project_id, branch_id)
            self.assert_head(branch, expected)
            new_id = uid('branch')
            db.execute('INSERT INTO branches VALUES(?,?,?,?,?,?)', (new_id, project_id, name.strip(), branch['head'], branch['head'], now()))
        return {'branch_id': new_id, 'head': expected}

    def history(self, project_id, branch_id):
        with self.connect() as db:
            branch = self.branch(db, project_id, branch_id)
            result = []
            for cid in self.ancestors(db, project_id, branch['head']):
                row = self.one(db, 'SELECT * FROM commits WHERE id=?', (cid,))
                state = json.loads(row.pop('state'))
                row['chars'] = sum(c['chars'] for c in state['chapters'])
                row['chapters'] = len(state['chapters'])
                row['facts'] = len(state['facts'])
                result.append(row)
            return result

    def commit_view(self, project_id, branch_id, commit_id):
        with self.connect() as db:
            _, state = self.read_state(db, project_id, branch_id, commit_id)
            return {'commit_id': commit_id, 'state': state, 'chapters': [self.chapter_revision(db, project_id, c) for c in sorted(state['chapters'], key=lambda c: c['seq'])]}

    def restore(self, project_id, branch_id, expected, commit_id):
        with self.transaction() as db:
            branch, old = self.read_state(db, project_id, branch_id)
            self.assert_head(branch, expected)
            _, state = self.read_state(db, project_id, branch_id, commit_id)
            head = self._commit(db, project_id, branch_id, state, '恢复到 ' + commit_id[-8:] + '（保留全部历史）', expected)
        return {'head': head}

    def search(self, project_id, branch_id, query, pov=None, world_day=None):
        query = str(query).strip()[:200]
        with self.connect() as db:
            branch, state = self.read_state(db, project_id, branch_id)
            records, status = self.automatic_memory(db, project_id, state)
            matches = []
            for fact in state['facts']:
                if pov and (pov not in (fact.get('known_by') or []) or fact.get('acquired_day') is None or float(fact['acquired_day']) > float(world_day if world_day is not None else state['world_day'])):
                    continue
                if world_day is not None and fact.get('world_day') is not None and float(fact['world_day']) > float(world_day):
                    continue
                matches.append(dict(fact, fact_id=fact['id']))
            day = float(world_day if world_day is not None else state['world_day'])
            for record in records:
                if pov and (record['kind'] == 'passage' or pov not in record['known_by'] or float(record.get('acquired_day') or 0) > day):
                    continue
                if world_day is not None and float(record.get('world_day') or 0) > day:
                    continue
                matches.append(record)
            matches = rank_records(matches, query) if query else sorted(matches, key=lambda r: (r.get('chapter_seq', 0), r['kind'] != 'passage'), reverse=True)
            return {'head': branch['head'], 'results': matches[:40], 'total': len(matches), 'memory_status': status, 'method': '自动记忆与原文检索 · 关键词相关度排序'}

    def context(self, project_id, branch_id, plan_id=None, overrides=None):
        with self.connect() as db:
            branch, state = self.read_state(db, project_id, branch_id)
            plan = copy.deepcopy(next((p for p in state['plans'] if p['id'] == plan_id), None)
                                 or (linked_plan(state,overrides) if (overrides or {}).get('chapter_id') else None) or {})
            require(not plan_id or plan or overrides, 'INVALID_PLAN', '章节计划不存在或已移出当前分支。', 404)
            if not plan:
                plan = {'title': '未命名章节', 'volume_id': state['volumes'][0]['id'], 'unit_id': '', 'goal': '', 'pov': state['contract'].get('protagonist_id', ''), 'world_start': state['world_day'], 'world_end': state['world_day'], 'target_chars': state['contract'].get('chapter_target', 2600), 'scenes': []}
            plan.update(overrides or {})
            require(plan.get('volume_id') in {v['id'] for v in state['volumes']}, 'INVALID_VOLUME', '关联卷不属于当前作品。')
            pov = plan.get('pov') or state['contract'].get('protagonist_id')
            day = plan.get('world_start', state['world_day'])
            facts = [f for f in state['facts'] if pov in (f.get('known_by') or []) and f.get('acquired_day') is not None and float(f['acquired_day']) <= float(day) and (f.get('world_day') is None or float(f['world_day']) <= float(day))]
            projected = self.project_characters(state, day)
            settings = memory_settings(state['contract'])
            target = next((c for c in state['chapters'] if c['id'] == plan.get('chapter_id') or (plan_id and c.get('plan_id') == plan_id)), None)
            if target:
                plan['seq'] = target['seq']
            history = [c for c in state['chapters'] if (not plan.get('seq') or c['seq'] < plan['seq']) and float(c.get('world_end', 0)) <= float(day)]
            volume_chapters=[c for c in history if c.get('volume_id')==plan.get('volume_id')]
            history=volume_chapters or history
            recent = [self.chapter_revision(db, project_id, c) for c in sorted(history, key=lambda x:x['seq'])[-settings['recent_chapters']:]] if settings['recent_chapters'] else []
            recalled = self.retrieve_memory(db, project_id, state, plan, {r['revision_id'] for r in recent})
            projected = self.project_characters(dict(state, facts=recalled['facts'] + state['facts']), day)
            story_plan = planning_context(state, plan)
            manifest = [{'revision_id': r['revision_id'], 'source_hash': r['source_hash'], 'type': 'reader_history'} for r in recent]
            manifest += [{'fact_id': f['id'], 'type': 'character_knowledge', 'source': f['source']} for f in facts]
            manifest += [dict(r['source'], type='automatic_fact' if r['kind'] != 'passage' else 'retrieved_passage', memory_id=r['id'], chapter_title=r['chapter_title'], chapter_seq=r['chapter_seq'], text=r['text'], score=r.get('score')) for r in recalled['facts'] + recalled['passages']]
            manifest.append({'type': 'story_planning', 'plan_version': state['plan_version'], 'volume_id': plan.get('volume_id'), 'plan_id': plan.get('id'), 'content_hash': digest(story_plan)})
            manifest += [{'sample_id': e['sample_id'], 'example_id': e['id'], 'file_hash': e['file_hash'], 'type': 'style_reference', 'category': e['category']} for e in state.get('style_examples', []) if e.get('enabled', True)]
            if any(key in state['contract'] for key in PROSE_KEYS):
                policy=prose_policy(state['contract'])
                manifest.append({'type':'prose_policy','prompt_hash':policy['prompt_hash'],'enabled':policy['enabled']})
            if any(key in state['contract'] for key in PLANNING_KEYS):
                policy=planning_policy(state['contract'])
                manifest.append({'type':'planning_policy','prompt_hash':policy['prompt_hash'],'enabled':policy['enabled']})
            policy = emotion_policy(state['contract'])
            manifest.append({'type':'emotion_policy','prompt_hash':policy['prompt_hash'],'enabled':policy['enabled']})
            for kind in EDITORIAL_PROMPTS:
                policy = editorial_policy(state['contract'], kind)
                manifest.append({'type':kind + '_policy','prompt_hash':policy['prompt_hash'],'enabled':policy['enabled']})
            payload = {'base_commit': branch['head'], 'plan_version': state['plan_version'], 'style_version': state['style_version'], 'contract': state['contract'], 'world_day': state['world_day'], 'plan': plan, 'pov_character': next((c for c in projected if c['id'] == pov), None), 'other_characters': [{k:c.get(k) for k in ('id','name','role','voice')} for c in projected if c['id'] != pov], 'character_knowledge': facts, 'author_future_plans_not_facts': state['milestones'], 'unresolved_promises': [p for p in state['promises'] if p.get('status') not in ('兑现','明确放弃')], 'language_rules': state['style_rules'], 'style_references': [e for e in state.get('style_examples', []) if e.get('enabled', True)], 'protected_spans': state['protected_spans'], 'reader_history_not_character_knowledge': [{'title': r['title'], 'text': r['text']} for r in recent], 'manifest': manifest}
            payload['automatic_character_memory'] = recalled['facts']
            payload['retrieved_history_not_character_knowledge'] = recalled['passages']
            payload['memory_retrieval'] = recalled['stats']
            payload['story_planning'] = story_plan
            payload.update(self.complete_reference(db, project_id, state,branch['id']))
            all_facts = payload['all_automatic_facts'] + state['facts']
            current_people = self.project_characters(dict(state,facts=all_facts),day)
            payload['pov_character'] = next((c for c in current_people if c['id']==pov),None)
            payload['other_characters'] = [{k:c.get(k) for k in ('id','name','role','voice')} for c in current_people if c['id'] != pov]
            payload['automatic_character_memory'] = [f for f in payload['all_automatic_facts'] if pov in (f.get('known_by') or []) and f.get('acquired_day') is not None and float(f['acquired_day'])<=float(day) and (f.get('world_day') is None or float(f['world_day'])<=float(day))]
            payload['manifest'].append({'type':'complete_reference', **payload['reference_status']})
            from .prose import model_context
            selection = model_context(payload)['memory_selection']
            payload['memory_retrieval'] = selection
            payload['manifest'].append({'type':'bounded_memory', **selection})
            return payload

    def export(self, project_id, branch_id, format_name='project'):
        export_dir = self.root / 'exports'
        export_dir.mkdir(exist_ok=True)
        with self.transaction() as db:
            branch, state = self.read_state(db, project_id, branch_id)
            name = re.sub(r'[^\w\-\u3400-\u9fff]', '_', state['contract']['title'])[:60]
            stamp = now().replace(':', '').replace('-', '').split('.')[0].replace('+', '') + '_' + uid('export')[-6:]
            if format_name in ('txt', 'md'):
                texts = [self.chapter_revision(db, project_id, c) for c in sorted(state['chapters'], key=lambda x:x['seq'])]
                heading = '# ' if format_name == 'md' else ''
                content = heading + state['contract']['title'] + '\n\n' + '\n\n'.join(('## ' if format_name == 'md' else '') + '第%s章 %s\n\n%s' % (r['seq'], r['title'], r['text']) for r in texts)
                path = export_dir / (name + '_' + stamp + '.' + format_name)
                path.write_text(content, encoding='utf-8')
            else:
                branches = [dict(b) for b in db.execute('SELECT * FROM branches WHERE project_id=?', (project_id,))]
                commit_ids = set()
                for b in branches:
                    commit_ids.update(self.ancestors(db, project_id, b['head']))
                commits = [self.one(db, 'SELECT * FROM commits WHERE id=?', (cid,)) for cid in commit_ids]
                revisions = set()
                for c in commits:
                    c['state'] = json.loads(c['state'])
                    revisions.update(x['revision_id'] for x in c['state']['chapters'])
                revision_rows = []
                for rid in revisions:
                    row = self.one(db, 'SELECT * FROM revisions WHERE id=? AND project_id=?', (rid, project_id))
                    row['payload'] = json.loads(row['payload'])
                    revision_rows.append(row)
                dice = [dict(d) for d in db.execute('SELECT dice.* FROM dice JOIN jobs ON dice.job_id=jobs.id JOIN runs ON jobs.run_id=runs.id WHERE runs.project_id=?', (project_id,))]
                dice += [json.loads(d['payload']) for d in db.execute('SELECT payload FROM archived_dice WHERE project_id=?', (project_id,))]
                project = self.one(db, 'SELECT * FROM projects WHERE id=?', (project_id,))
                package = {'manifest': {'format': 'narra-project', 'schema_version': 1, 'created_at': now(), 'selected_branch': branch_id, 'selected_head': branch['head'], 'count_policy': 'non_whitespace_unicode', 'credentials_included': False, 'tasks_resumable': False}, 'project': project, 'branches': branches, 'commits': commits, 'revisions': revision_rows, 'dice_results': dice}
                samples = []
                files = {}
                for row in db.execute('SELECT * FROM style_samples WHERE project_id=?', (project_id,)):
                    sample = dict(row)
                    sample['payload'] = json.loads(sample['payload'])
                    sample['payload'].pop('text', None)
                    samples.append(sample)
                    if sample['file_hash'] not in files:
                        binary = self.one(db, 'SELECT data FROM sample_files WHERE hash=?', (sample['file_hash'],))['data']
                        files[sample['file_hash']] = {'hash': sample['file_hash'], 'compression': 'zlib', 'data': base64.b64encode(zlib.compress(binary)).decode('ascii')}
                package['style_samples'] = samples
                package['sample_files'] = list(files.values())
                package['manifest']['content_hash'] = digest({k:v for k,v in package.items() if k != 'manifest'})
                path = export_dir / (name + '_' + stamp + '.narra.json')
                path.write_text(json.dumps(package, ensure_ascii=False, indent=2), encoding='utf-8')
        return {'path': str(path), 'filename': path.name, 'url': '/exports/' + quote(path.name), 'format': format_name}

    def import_package(self, package):
        manifest = package.get('manifest', {})
        require(manifest.get('format') == 'narra-project' and manifest.get('schema_version') == 1, 'INVALID_PACKAGE', '不是受支持的叙事工程包。')
        require(manifest.get('content_hash') == digest({k:v for k,v in package.items() if k != 'manifest'}), 'HASH_MISMATCH', '工程包内容校验失败。')
        revisions = package.get('revisions', [])
        commits = package.get('commits', [])
        branches = package.get('branches', [])
        require(commits and branches, 'INVALID_PACKAGE', '工程包缺少版本或分支。')
        rid_map = {r['id']:uid('rev') for r in revisions}
        cid_map = {c['id']:uid('commit') for c in commits}
        bid_map = {b['id']:uid('branch') for b in branches}
        samples = package.get('style_samples', [])
        sid_map = {sample['id']: uid('sample') for sample in samples}
        file_data = {}
        for file in package.get('sample_files', []):
            try:
                compressed = base64.b64decode(file['data'], validate=True)
                decoder = zlib.decompressobj()
                binary = decoder.decompress(compressed, 12 * 1024 * 1024 + 1) if file.get('compression') == 'zlib' else compressed
            except Exception:
                raise AppError('INVALID_SAMPLE', '样本文件解码失败。')
            require(len(binary) <= 12 * 1024 * 1024 and (file.get('compression') != 'zlib' or decoder.eof), 'INVALID_SAMPLE', '样本文件超过大小限制。')
            require(hashlib.sha256(binary).hexdigest() == file['hash'], 'HASH_MISMATCH', '样本文件校验失败。')
            file_data[file['hash']] = binary
        require(len(sid_map) == len(samples) and all(re.fullmatch(r'[A-Za-z0-9_-]{1,160}', sample['id']) and sample['file_hash'] in file_data and sample['category'] in ('language','narrative','character') for sample in samples), 'INVALID_SAMPLE', '样本引用不完整。')
        require(len(rid_map)==len(revisions) and len(cid_map)==len(commits) and len(bid_map)==len(branches), 'INVALID_PACKAGE', '工程包包含重复标识。')
        for r in revisions:
            require(digest(r['payload']['text']) == r['source_hash'] == r['payload']['source_hash'], 'HASH_MISMATCH', '正文哈希不一致。')
            for p in r['payload'].get('paragraphs', []):
                require(digest(p['text']) == p['source_hash'] and p['text'] in r['payload']['text'], 'INVALID_EVIDENCE', '段落证据校验失败。')
        old_commits = {c['id']:c for c in commits}
        def validate_ids(value):
            if isinstance(value, dict):
                if 'id' in value:
                    require(isinstance(value['id'], str) and re.fullmatch(r'[A-Za-z0-9_-]{1,160}', value['id']), 'INVALID_ID', '工程包包含无效的稳定标识。')
                for item in value.values():
                    validate_ids(item)
            elif isinstance(value, list):
                for item in value:
                    validate_ids(item)
        validate_ids({'commits': commits, 'revisions': revisions, 'branches': branches})
        for c in commits:
            validate_prose_fields(c['state']['contract'])
            validate_planning_fields(c['state']['contract'])
            validate_emotion_fields(c['state']['contract'])
            validate_editorial_fields(c['state']['contract'])
            from .story_time import time_policy
            time_policy(c['state']['contract'])
            validate_memory_settings(c['state']['contract'].get('memory_settings', {}))
            validate_world(c['state'].get('world_bible', {}), c['state'].get('world_map', {'locations': [], 'routes': []}))
            require(c.get('parent_id') is None or c['parent_id'] in cid_map, 'BROKEN_REFERENCE', '提交祖先缺失。')
            require(c['branch_id'] in bid_map, 'BROKEN_REFERENCE', '提交分支缺失。')
            walked = set()
            node = c['id']
            while node:
                require(node not in walked, 'CORRUPT_HISTORY', '工程包版本链存在循环。')
                walked.add(node)
                node = old_commits[node].get('parent_id')
            for ch in c['state']['chapters']:
                require(ch['revision_id'] in rid_map, 'BROKEN_REFERENCE', '正文版本缺失。')
        for b in branches:
            require(b['head'] in cid_map and (b.get('fork_commit') is None or b['fork_commit'] in cid_map), 'BROKEN_REFERENCE', '分支提交引用不完整。')
        project_id = uid('project')
        # Map infrastructure IDs on clone import; logical chapter/entity/paragraph IDs stay stable.
        def remap(value):
            if isinstance(value, dict):
                return {k:remap(v) for k,v in value.items()}
            if isinstance(value, list):
                return [remap(v) for v in value]
            if isinstance(value, str):
                return sid_map.get(value, rid_map.get(value, cid_map.get(value, bid_map.get(value, value))))
            return value
        with self.transaction() as db:
            source_project = package['project']
            default_branch = bid_map[source_project['default_branch']]
            db.execute('INSERT INTO projects VALUES(?,?,?,?)', (project_id, source_project['title'] + ' · 导入', default_branch, now()))
            for b in branches:
                db.execute('INSERT INTO branches VALUES(?,?,?,?,?,?)', (bid_map[b['id']], project_id, b['name'], None, None, now()))
            for r in revisions:
                payload = remap(r['payload'])
                db.execute('INSERT INTO revisions VALUES(?,?,?,?,?,?)', (rid_map[r['id']], project_id, r['chapter_id'], dump(payload), r['source_hash'], r['created_at']))
            pending = {c['id']:c for c in commits}
            inserted = set()
            while pending:
                ready = [c for c in pending.values() if not c.get('parent_id') or c['parent_id'] in inserted]
                require(ready, 'CORRUPT_HISTORY', '无法按依赖恢复版本。')
                for c in ready:
                    state = remap(c['state'])
                    # Validate all current evidence before accepting this snapshot.
                    for fact in state['facts']:
                        self._validate_source(db, project_id, state, fact.get('source', {}))
                    db.execute('INSERT INTO commits VALUES(?,?,?,?,?,?,?,?)', (cid_map[c['id']], project_id, bid_map[c['branch_id']], cid_map.get(c.get('parent_id')), dump(state), c['message'], None, c['created_at']))
                    inserted.add(c['id'])
                    del pending[c['id']]
            for b in branches:
                db.execute('UPDATE branches SET head=?,fork_commit=? WHERE id=?', (cid_map[b['head']], cid_map.get(b.get('fork_commit')), bid_map[b['id']]))
            for draw in package.get('dice_results', []):
                preserved = copy.deepcopy(draw)
                if isinstance(preserved.get('payload'), str):
                    preserved['payload'] = dump(remap(json.loads(preserved['payload'])))
                db.execute('INSERT INTO archived_dice VALUES(?,?,?)', (project_id, preserved['id'], dump(preserved)))
            for file_hash, binary in file_data.items():
                db.execute('INSERT OR IGNORE INTO sample_files VALUES(?,?)', (file_hash, binary))
            for sample in samples:
                status = 'uploaded' if sample['status'] in ('processing', 'analyzing') else sample['status']
                db.execute('INSERT INTO style_samples VALUES(?,?,?,?,?,?,?,?,?)', (sid_map[sample['id']], project_id, sample['category'], sample['name'], sample['file_hash'], dump(remap(sample['payload'])), status, sample['created_at'], sample['updated_at']))
            # Frozen dice remain in the package receipt, never masquerade as resumable jobs.
            receipt = {'imported_at': now(), 'source_manifest': manifest, 'revision_map': rid_map, 'commit_map': cid_map, 'branch_map': bid_map, 'dice_results': package.get('dice_results', [])}
            receipt_path = self.data_dir / ('import_' + project_id + '.json')
            receipt_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding='utf-8')
        return {'project_id': project_id, 'branch_id': default_branch, 'head': cid_map[next(b['head'] for b in branches if b['id']==source_project['default_branch'])], 'note': '正文、状态与版本已恢复；基础设施ID已映射，逻辑实体ID保留。旧任务不续跑，骰子账本保存在导入回执。'}

    def import_text(self, project_id, branch_id, expected, text, title='导入正文'):
        require(bool(text.strip()) and len(text) <= 10000000, 'INVALID_TEXT', '导入正文为空或超过一千万字符。')
        sections = re.split(r'(?m)^\s*(第[零一二三四五六七八九十百千0-9]+[章节回][^\n]*)\n', text)
        chapters = []
        if len(sections)>1:
            if sections[0].strip():
                chapters.append(('序言', sections[0].strip()))
            chapters += [(sections[i].strip(), sections[i+1].strip()) for i in range(1, len(sections), 2) if sections[i+1].strip()]
        else:
            chapters = [(title, text)]
        require(len(chapters) <= 3000, 'TOO_MANY_CHAPTERS', '本地版单次导入至多三千章。')
        with self.transaction() as db:
            branch, state = self.read_state(db, project_id, branch_id)
            self.assert_head(branch, expected)
            seq = max([c['seq'] for c in state['chapters']], default=0)
            for i,(title, content) in enumerate(chapters):
                chapter_id = uid('chapter')
                rev = self._revision(db, project_id, {'id':chapter_id, 'chapter_id':chapter_id, 'title':title, 'seq':seq+i+1, 'text':content, 'volume_id':state['volumes'][0]['id'], 'unit_id':'', 'world_start':state['world_day'], 'world_end':state['world_day'], 'pov':state['contract'].get('protagonist_id',''), 'scenes':[]})
                state['chapters'].append(self.chapter_meta(rev))
            head = self._commit(db, project_id, branch_id, state, '导入已有正文 %s 章（未自动确认抽取事实）' % len(chapters), expected)
        return {'head':head, 'chapters':len(chapters)}

    def process_outbox(self):
        with self.transaction() as db:
            rows = db.execute("SELECT * FROM outbox WHERE status='pending' LIMIT 10").fetchall()
            refreshed = set()
            for row in rows:
                c = self.one(db, 'SELECT state,project_id,branch_id FROM commits WHERE id=?', (row['commit_id'],))
                state = json.loads(c['state'])
                key = (c['project_id'], c['branch_id'])
                if key not in refreshed and not db.execute('SELECT 1 FROM project_trash WHERE project_id=?',(key[0],)).fetchone():
                    # Old queued commits must never overwrite the current memory.
                    _, current = self.read_state(db, *key)
                    memories, _ = self.automatic_memory(db, key[0], current)
                    chapters = [self.chapter_revision(db, key[0], ch) for ch in current['chapters']]
                    self.write_story_memory(*key, current, chapters, [m for m in memories if m['kind'] != 'passage'])
                    refreshed.add(key)
                payload = {'source_commit':row['commit_id'], 'chars':sum(c['chars'] for c in state['chapters']), 'chapters':len(state['chapters']), 'method':'authoritative_snapshot_counts'}
                db.execute("UPDATE outbox SET status='ready',payload=? WHERE id=?", (dump(payload), row['id']))
            return len(rows)

    def backup(self):
        directory = self.root / 'exports'
        directory.mkdir(exist_ok=True)
        path = directory / ('database_' + now().replace(':','').replace('-','').split('.')[0] + '_' + uid('backup')[-6:] + '.sqlite3')
        with self.lock, self.connect() as db, closing(sqlite3.connect(str(path))) as dest:
            db.backup(dest)
        os.chmod(path, 0o600)
        return {'path':str(path), 'note':'SQLite 一致性备份含正文、版本、任务与骰子；模型凭据另存于 .data/provider.json，不在此备份中。'}

    @staticmethod
    def _workspace_fingerprint(db, tables):
        # Compare authoritative records to the completed backup before deletion.
        import hashlib
        checksum = hashlib.sha256()
        for table in tables:
            checksum.update(table.encode('ascii'))
            for row in db.execute('SELECT * FROM ' + table + ' ORDER BY rowid'):
                checksum.update(dump([{'blob_sha256': hashlib.sha256(value).hexdigest()} if isinstance(value, bytes) else value for value in row]).encode('utf-8'))
                checksum.update(b'\n')
        return checksum.hexdigest()

    def reset_workspace(self):
        """Offline reset, with a validated recovery copy. Caller must stop servers."""
        tables = ('task_record_deletions', 'project_trash', 'story_jobs', 'planning_jobs', 'memory_documents', 'outbox', 'job_events', 'dice', 'archived_dice', 'jobs', 'runs', 'drafts', 'commits', 'branches', 'revisions', 'style_samples', 'sample_files', 'projects', 'idea_jobs')
        backup_root = self.root / '.backups'
        require(not backup_root.is_symlink(), 'INVALID_BACKUP_PATH', '备份目录不能是指向其他位置的符号链接。')
        backup_root.mkdir(exist_ok=True, mode=0o700)
        stamp = now().replace(':', '').replace('-', '').split('.')[0]
        directory = backup_root / ('workspace-reset_' + stamp + '_' + uid('reset')[-6:])
        directory.mkdir(mode=0o700)
        backup_path = directory / 'novel.sqlite3'
        with self.lock, self.connect() as db:
            actual = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            require(actual == set(tables), 'UNSUPPORTED_SCHEMA', '数据库表结构已变化，请先升级重置工具。')
            with closing(sqlite3.connect(str(backup_path))) as dest:
                db.backup(dest)
                require(dest.execute('PRAGMA integrity_check').fetchone()[0] == 'ok', 'BACKUP_FAILED', '备份完整性检查失败，未清空作品。', 500)
                before = {t: dest.execute('SELECT COUNT(*) FROM ' + t).fetchone()[0] for t in tables}
                backed_up = self._workspace_fingerprint(dest, tables)
            os.chmod(backup_path, 0o600)
            db.execute('BEGIN IMMEDIATE')
            require(self._workspace_fingerprint(db, tables) == backed_up, 'WORKSPACE_CHANGED', '备份期间有新写入；未清空作品。请停止服务后重试。', 409)
            for table in tables:
                db.execute('DELETE FROM ' + table)
            db.execute("DELETE FROM sqlite_sequence WHERE name='job_events'")
            require(not db.execute('PRAGMA foreign_key_check').fetchone(), 'RESET_FAILED', '重置后的引用检查失败。', 500)
            # Preserve existing exports and import receipts as recovery material.
            archived = []
            export_dir = self.root / 'exports'
            require(not export_dir.is_symlink(), 'INVALID_EXPORT_PATH', '导出目录不能是符号链接。')
            if export_dir.is_dir() and any(export_dir.iterdir()):
                shutil.move(str(export_dir), str(directory / 'exports'))
                export_dir.mkdir()
                archived.append('exports/')
            receipts = sorted(self.data_dir.glob('import_*.json'))
            if receipts:
                receipt_dir = directory / 'import-receipts'
                receipt_dir.mkdir()
                for receipt in receipts:
                    shutil.move(str(receipt), str(receipt_dir / receipt.name))
                archived.append('import-receipts/')
            report = {'format': 'narra-workspace-reset-v1', 'created_at': now(), 'backup_path': str(backup_path), 'cleared_records': before, 'backup_fingerprint': backed_up, 'provider_config_preserved': True, 'archived': archived, 'restore': '停止服务后，将 novel.sqlite3 备份还原到 .data/novel.sqlite3，移开旧 WAL/SHM；API 配置独立保留。'}
            (directory / 'manifest.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        return dict(report, backup_directory=str(directory))

    def _check_job_write(self, db, project_id, branch_id, job_id):
        task=db.execute('SELECT jobs.status,runs.status AS run_status,runs.project_id,runs.branch_id FROM jobs JOIN runs ON runs.id=jobs.run_id WHERE jobs.id=?',(job_id,)).fetchone()
        # Standalone store operations have no worker job; worker writes must still
        # be active inside the same transaction which will change the manuscript.
        if task:
            require(task['project_id']==project_id and task['branch_id']==branch_id,'SCOPE_MISMATCH','任务与章节不属于同一作品分支。',409)
            require(task['run_status']=='running' and task['status'] in ('queued','preparing','planning','writing','rewriting','reviewing','committing'),
                    'RUN_NOT_ACTIVE','任务已暂停或取消，返回结果已保留，尚未修改正文。',409)

    def save_generated_output(self, project_id, branch_id, draft_id, output, expected_version, job_id, progress=None, verification_targets=None):
        with self.transaction() as db:
            self._check_job_write(db,project_id,branch_id,job_id)
            row = self.one(db, "SELECT * FROM drafts WHERE id=? AND project_id=? AND branch_id=? AND status IN ('draft','rewrite_proposal')", (draft_id, project_id, branch_id))
            require(row['version'] == expected_version, 'STALE_DRAFT', '章节已有新修改，请重新开始本次审核。', 409)
            draft = json.loads(row['payload'])
            self.check_proposal_source(db,project_id,branch_id,draft)
            assert_revision_scope(draft,output)
            self.assert_head(self.branch(db,project_id,branch_id),row['base_commit'])
            if draft.get('text'):
                if output.get('repair_edits'):
                    previous_texts = [h.get('text') for h in draft.get('rewrite_history', [])] + [draft['text']]
                    require(output['text'] not in previous_texts, 'REPAIR_NO_PROGRESS', '本轮回到了已有版本，已保留当前候选和未解决问题，请调整具体修改要求。', 409)
                draft.setdefault('rewrite_history', []).append({k: copy.deepcopy(draft.get(k)) for k in ('title', 'text', 'model_review', 'review', 'target_chars', 'context_manifest', 'planning_context', 'memory_retrieval')})
            draft.update({'title': output['title'], 'text': output['text'], 'changes': [dict(c, id=uid('change')) for c in output.get('changes', [])], 'review': None, 'model_review': None, 'job_id': job_id})
            draft['story_summary'] = output.get('story_summary', '')
            if output.get('repair_edits'):
                draft.setdefault('repair_history', []).append({'edits': copy.deepcopy(output['repair_edits']), 'created_at': now()})
            if verification_targets is not None:
                draft['repair_targets'] = copy.deepcopy(verification_targets)
            task_row = db.execute('SELECT payload FROM jobs WHERE id=?', (job_id,)).fetchone()
            task_context = json.loads(task_row['payload']) if task_row else {}
            config_row = db.execute('SELECT runs.payload FROM runs JOIN jobs ON jobs.run_id=runs.id WHERE jobs.id=?', (job_id,)).fetchone()
            config = json.loads(config_row['payload']) if config_row else {}
            if config.get('delivery') == 'editor':
                draft['last_ai_edit'] = {'created_at': now(), 'instruction': config.get('rewrite_note', ''), 'issue_ids': config.get('issue_ids', [])}
                draft.pop('repair_targets', None)
            for key in ('context_manifest', 'planning_context', 'memory_retrieval'):
                if key in task_context:
                    draft[key] = copy.deepcopy(task_context[key])
            if row['status']=='rewrite_proposal':draft['proposal_generated']=True
            db.execute('UPDATE drafts SET payload=?,version=version+1,updated_at=? WHERE id=?', (dump(draft), now(), draft_id))
            if progress:
                task = self.one(db, 'SELECT payload FROM jobs WHERE id=?', (job_id,))
                job_payload = json.loads(task['payload'])
                job_payload.update(progress)
                db.execute('UPDATE jobs SET payload=?,updated_at=? WHERE id=?', (dump(job_payload), now(), job_id))
        return self.draft(project_id, branch_id, draft_id)

    def save_model_review(self, project_id, branch_id, draft_id, output, expected_version, base_head, model, review_version, *, requirements_current=True):
        from .logic import issue
        with self.transaction() as db:
            branch, state = self.read_state(db, project_id, branch_id)
            self.assert_head(branch, base_head)
            row = self.one(db, "SELECT * FROM drafts WHERE id=? AND project_id=? AND branch_id=? AND status IN ('draft','rewrite_proposal')", (draft_id, project_id, branch_id))
            require(row['version'] == expected_version, 'STALE_DRAFT', '章节已修改，请审核最新正文。', 409)
            draft = json.loads(row['payload'])
            self.check_proposal_source(db,project_id,branch_id,draft)
            validate_repair_checks(output, draft.get('repair_targets', []), draft['text'])
            ps = paragraphs(draft['text'])
            normalized = []
            for item in output.get('issues', []):
                quote = item.get('quote', '')
                paragraph = next((p for p in ps if quote and quote in p['text']), None)
                require(quote and quote in draft['text'], 'INVALID_MODEL_OUTPUT', '审核原句定位有误，请重新审核。', 502)
                known={r['id'] for r in state.get('style_rules',[]) if r.get('id')}
                rule_ids=[key for key in item.get('rule_ids',[]) if key in known]
                record = issue(item.get('category', 'language'), item['severity'], item['explanation'], quote, draft_id, paragraph, rule_ids or ['MODEL-REVIEW'], suggested=item.get('suggested_text', ''))
                if not paragraph:
                    start=draft['text'].index(quote);end=start+len(quote)
                    spans=[]
                    for p in ps:
                        a,b=max(start,p['start_codepoint']),min(end,p['end_codepoint'])
                        if a<b:
                            spans.append({'revision_id':draft_id,'paragraph_id':p['id'],
                                          'start_codepoint':a-p['start_codepoint'],'end_codepoint':b-p['start_codepoint'],
                                          'source_hash':p['source_hash'],'quote':draft['text'][a:b]})
                    require(spans,'INVALID_MODEL_OUTPUT','审核引用缺少可定位的正文。',502)
                    record.update(source_spans=spans,current_quote=quote)
                record['layer']=issue_layer(record)
                record['extensions']['reviewer'] = model
                record['extensions']['reference_quote'] = item.get('reference_quote', '')
                normalized.append(record)
            draft['changes'] = [dict(c, id=uid('change')) for c in output.get('changes', []) if c.get('quote') and c['quote'] in draft['text']]
            if isinstance(output.get('story_summary'), str) and output['story_summary'].strip():
                draft['story_summary'] = output['story_summary'][:1000]
            draft['model_review'] = {'passed': output['passed'], 'summary': output['summary'], 'issues': normalized, 'signature': draft_signature(draft), 'draft_hash': digest(draft['text']), 'base_commit': base_head, 'plan_version': state['plan_version'], 'style_version': state['style_version'], 'model': model, 'review_version': review_version, 'requirements_current':requirements_current, 'created_at': now()}
            if output.get('layers'):draft['model_review']['layers']=copy.deepcopy(output['layers'])
            if output.get('consistency_adjustments'):draft['model_review']['consistency_adjustments']=copy.deepcopy(output['consistency_adjustments'])
            if output.get('category_adjustments'):draft['model_review']['category_adjustments']=copy.deepcopy(output['category_adjustments'])
            if output.get('rule_reference_adjustments'):draft['model_review']['rule_reference_adjustments']=copy.deepcopy(output['rule_reference_adjustments'])
            if output.get('change_adjustments'):draft['model_review']['change_adjustments']=copy.deepcopy(output['change_adjustments'])
            if draft.get('repair_targets'):
                draft['model_review']['repair_checks'] = copy.deepcopy(output['repair_checks'])
            draft['review'] = None
            db.execute('UPDATE drafts SET payload=?,version=version+1,updated_at=? WHERE id=?', (dump(draft), now(), draft_id))
        return self.review_draft(project_id, branch_id, draft_id)

    @staticmethod
    def _apply_idea(state, idea):
        state.update({k: copy.deepcopy(idea[k]) for k in ('world_bible', 'world_map') if k in idea})
        state['contract'].update({k: idea[k] for k in ('story_outline', 'ending') if k in idea})
        characters = []
        for source in idea.get('characters', []):
            record = {k: str(source.get(k, '')) for k in ('name', 'role', 'goal', 'long_goal', 'belief', 'location', 'injury', 'boundary', 'voice', 'planned_arc')}
            record.update({'id': uid('char'), 'observed_arc': '', 'relations': [], 'state_at_day': 0})
            characters.append(record)
        state['characters'] = characters
        if characters:
            state['contract']['protagonist_id'] = characters[0]['id']
        for i, volume in enumerate(state['volumes']):
            source = (idea.get('volumes') or [])[i] if i < len(idea.get('volumes', [])) else {}
            volume['title'] = str(source.get('title') or volume['title'])
            volume.update({k: source[k] for k in ('summary', 'opening', 'turning_point', 'character_arc', 'ending', 'handoff', 'growth_plan', 'time_span', 'completion_criteria') if k in source})
            if 'chapter_count_estimate' in source: volume['chapter_count_estimate'] = source['chapter_count_estimate']
            for number, unit in enumerate(source.get('units') or ([source['unit']] if source.get('unit') else []), 1):
                record = {**copy.deepcopy(unit), 'id': uid('unit'), 'volume_id': volume['id'], 'seq': number, 'status': '候选'}
                if 'chapter_start' in record or 'chapter_end' in record:
                    from .chapter_segments import normalize_range
                    normalize_range(record)
                state['units'].append(record)
            milestone = state['milestones'][i]
            milestone.update({k: source.get(k, milestone.get(k, '')) for k in ('core_event', 'cause', 'participation', 'outcome', 'aftermath')})
            milestone['title'] = str(source.get('event_title') or milestone['title'])
            day = source.get('day')
            milestone['day'] = float(day) if isinstance(day, (int, float)) and day >= 0 else None
        for rule in idea.get('world_rules', [])[:12]:
            if isinstance(rule, str) and rule.strip():
                state['facts'].append({'id': uid('fact'), 'kind': 'author', 'text': rule, 'known_by': [c['id'] for c in characters], 'world_day': 0, 'acquired_day': 0, 'source': {'type': 'author', 'note': '建书时确认的初始世界规则'}})
        opening = idea.get('opening') or {}
        if isinstance(opening, dict) and opening.get('title'):
            volume_id = state['volumes'][0]['id']
            existing_unit = next((u for u in state['units'] if u['volume_id'] == volume_id), None)
            unit_id = existing_unit['id'] if existing_unit else uid('unit')
            if not existing_unit:
                state['units'].append({'id': unit_id, 'volume_id': volume_id, 'title': '故事的开端', 'goal': str(opening.get('goal', '')), 'causal_reason': state['contract'].get('conflict', ''), 'chapter_range': '1—5', 'seq': 1, 'status': '候选'})
            scenes = []
            for scene in opening.get('scenes', [])[:8]:
                if isinstance(scene, dict) and scene.get('title'):
                    scenes.append({'id': uid('scene'), 'title': str(scene['title']), 'purpose': str(scene.get('purpose', '')), 'setting': str(scene.get('setting', '')), 'participants': [c['id'] for c in characters]})
            state['plans'].append({'id': uid('plan'), 'title': str(opening['title'])[:120], 'volume_id': volume_id, 'unit_id': unit_id, 'goal': str(opening.get('goal', '')), 'pov': state['contract'].get('protagonist_id', ''), 'world_start': 0, 'world_end': 1, 'target_chars': state['contract']['chapter_target'], 'scenes': scenes})
            state['plans'][-1].update({k: opening[k] for k in ('bridge_from', 'turning_point', 'result', 'next_hook', 'pacing', 'tension_curve', 'release', 'payoff', 'next_rhythm') if k in opening})

    def trash(self, project_id, branch_id):
        with self.connect() as db:
            _, state = self.read_state(db, project_id, branch_id)
            result = [dict(item, kind='chapter') for item in state.get('chapter_trash', [])]
            grouped = {draft_id for item in result for draft_id in item.get('draft_ids', [])}
            for row in db.execute("SELECT * FROM drafts WHERE project_id=? AND branch_id=? AND status='trashed' ORDER BY updated_at DESC", (project_id, branch_id)):
                if row['id'] not in grouped:
                    draft = json.loads(row['payload'])
                    result.append({'id': row['id'], 'kind': 'draft', 'title': draft['title'], 'seq': draft['seq'], 'chars': count_chars(draft.get('text', '')), 'deleted_at': row['updated_at']})
            return result

    def _cancel_draft_tasks(self, db, project_id, branch_id, draft_ids):
        for row in db.execute("SELECT jobs.* FROM jobs JOIN runs ON jobs.run_id=runs.id WHERE runs.project_id=? AND runs.branch_id=? AND jobs.status NOT IN ('completed','cancelled')", (project_id, branch_id)).fetchall():
            payload = json.loads(row['payload'])
            if payload.get('draft_id') in draft_ids:
                db.execute("UPDATE runs SET status='cancelled' WHERE id=?", (row['run_id'],))
                db.execute("UPDATE jobs SET status='cancelled',updated_at=? WHERE run_id=? AND status NOT IN ('completed','cancelled')", (now(), row['run_id']))

    def trash_draft(self, project_id, branch_id, draft_id, version=None):
        with self.transaction() as db:
            self.branch(db, project_id, branch_id)
            row = self.one(db, 'SELECT * FROM drafts WHERE id=? AND project_id=? AND branch_id=?', (draft_id, project_id, branch_id))
            if row['status'] == 'trashed':
                return {'id': draft_id, 'kind': 'draft'}
            require(row['status'] == 'draft', 'DRAFT_CLOSED', '请从章节目录中选择要删除的正文。', 409)
            require(version is None or version == row['version'], 'STALE_DRAFT', '草稿已有新内容，请重新打开后删除。', 409)
            db.execute("UPDATE drafts SET status='trashed',updated_at=? WHERE id=?", (now(), draft_id))
            self._cancel_draft_tasks(db, project_id, branch_id, {draft_id})
        return {'id': draft_id, 'kind': 'draft'}

    def trash_chapter(self, project_id, branch_id, chapter_id, expected):
        with self.transaction() as db:
            branch, state = self.read_state(db, project_id, branch_id)
            self.assert_head(branch, expected)
            chapter = next((c for c in state['chapters'] if c['id'] == chapter_id), None)
            require(chapter, 'NOT_FOUND', '章节已移出目录。', 404)
            entries = state.setdefault('chapter_trash', [])
            index = state['chapters'].index(chapter)
            rid = chapter['revision_id']
            entry = {'id': uid('trash'), 'chapter': copy.deepcopy(chapter), 'title': chapter['title'], 'seq': chapter['seq'], 'chars': chapter['chars'], 'index': index, 'deleted_at': now(), 'facts': [f for f in state['facts'] if f.get('source', {}).get('revision_id') == rid], 'promises': [copy.deepcopy(p) for p in state['promises'] if p.get('source', {}).get('revision_id') == rid], 'milestones': [m['id'] for m in state['milestones'] if m.get('occurred_chapter_id') == chapter_id], 'draft_ids': []}
            state['chapters'] = [c for c in state['chapters'] if c['id'] != chapter_id]
            state['facts'] = [f for f in state['facts'] if f.get('source', {}).get('revision_id') != rid]
            for promise in state['promises']:
                if promise.get('source', {}).get('revision_id') == rid:
                    promise.update({'status': '待重规划', 'stale_source': True})
            for milestone in state['milestones']:
                if milestone.get('occurred_chapter_id') == chapter_id:
                    milestone.update({'occurred_chapter_id': None, 'revalidation_required': True})
            for row in db.execute("SELECT * FROM drafts WHERE project_id=? AND branch_id=? AND status='draft'", (project_id, branch_id)).fetchall():
                if json.loads(row['payload']).get('chapter_id') == chapter_id:
                    entry['draft_ids'].append(row['id'])
                    db.execute("UPDATE drafts SET status='trashed',updated_at=? WHERE id=?", (now(), row['id']))
            self._cancel_draft_tasks(db, project_id, branch_id, set(entry['draft_ids']))
            entries.append(entry)
            self._refresh_story_clock(db, project_id, branch['head'], state)
            head = self._commit(db, project_id, branch_id, state, '移入回收站 · 第%s章《%s》' % (chapter['seq'], chapter['title']), expected)
        return {'id': entry['id'], 'kind': 'chapter', 'head': head, 'affected_facts': len(entry['facts'])}

    def restore_trash(self, project_id, branch_id, item_id, kind, expected):
        with self.transaction() as db:
            branch, state = self.read_state(db, project_id, branch_id)
            if kind == 'draft':
                row = self.one(db, "SELECT * FROM drafts WHERE id=? AND project_id=? AND branch_id=? AND status='trashed'", (item_id, project_id, branch_id))
                draft = json.loads(row['payload'])
                draft.update({'review': None, 'model_review': None})
                db.execute("UPDATE drafts SET status='draft',base_commit=?,payload=?,version=version+1,updated_at=? WHERE id=?", (branch['head'], dump(draft), now(), item_id))
                return {'id': item_id, 'kind': kind, 'head': branch['head']}
            self.assert_head(branch, expected)
            entries = state.setdefault('chapter_trash', [])
            entry = next((item for item in entries if item['id'] == item_id), None)
            require(entry, 'NOT_FOUND', '这项内容已经恢复。', 404)
            chapter = copy.deepcopy(entry['chapter'])
            require(not any(c['id'] == chapter['id'] for c in state['chapters']), 'CHAPTER_EXISTS', '章节已在目录中。', 409)
            items = sorted(state['chapters'], key=lambda c: c['seq'])
            items.insert(min(entry['index'], len(items)), chapter)
            if len({c['seq'] for c in items}) != len(items):
                start = min(c['seq'] for c in items)
                for i, item in enumerate(items):
                    item['seq'] = start + i
            state['chapters'] = items
            known = {f['id'] for f in state['facts']}
            state['facts'].extend(f for f in entry.get('facts', []) if f['id'] not in known)
            for old in entry.get('promises', []):
                current = next((p for p in state['promises'] if p['id'] == old['id']), None)
                if current and current.get('stale_source') and current.get('status') == '待重规划':
                    current.update(old)
                    current.pop('stale_source', None)
            for milestone in state['milestones']:
                if milestone['id'] in entry.get('milestones', []) and not milestone.get('occurred_chapter_id') and milestone.get('revalidation_required'):
                    milestone.update({'occurred_chapter_id': chapter['id'], 'revalidation_required': False})
            entries.remove(entry)
            state['world_day'] = max(state['world_day'], chapter.get('world_end') or 0)
            head = self._commit(db, project_id, branch_id, state, '恢复章节 · 《%s》' % chapter['title'], expected)
            for draft_id in entry.get('draft_ids', []):
                row = db.execute("SELECT * FROM drafts WHERE id=? AND project_id=? AND branch_id=? AND status='trashed'", (draft_id, project_id, branch_id)).fetchone()
                if row:
                    payload = json.loads(row['payload'])
                    payload.update({'review': None, 'model_review': None})
                    db.execute("UPDATE drafts SET status='draft',base_commit=?,payload=?,version=version+1,updated_at=? WHERE id=?", (head, dump(payload), now(), draft_id))
        return {'id': chapter['id'], 'kind': kind, 'head': head}

    def move_chapter(self, project_id, branch_id, chapter_id, direction, expected):
        require(direction in ('up', 'down'), 'INVALID_DIRECTION', '请选择上移或下移。')
        with self.transaction() as db:
            branch, state = self.read_state(db, project_id, branch_id)
            self.assert_head(branch, expected)
            items = sorted(state['chapters'], key=lambda c: c['seq'])
            index = next((i for i, c in enumerate(items) if c['id'] == chapter_id), -1)
            require(index >= 0, 'NOT_FOUND', '章节已移出目录。', 404)
            target = index - 1 if direction == 'up' else index + 1
            if 0 <= target < len(items):
                items[index]['seq'], items[target]['seq'] = items[target]['seq'], items[index]['seq']
                state['chapters'] = sorted(items, key=lambda c: c['seq'])
                head = self._commit(db, project_id, branch_id, state, '调整章节顺序', expected)
            else:
                head = branch['head']
        return {'head': head}
