"""Keep explicit AI revisions separate from the author's current manuscript."""
import copy
import json

from .logic import AppError, require, uid, now, dump, count_chars
from .quality import draft_signature
from .chapters import assert_revision_scope


BUSY = ('queued', 'preparing', 'planning', 'writing', 'rewriting', 'reviewing', 'committing')


class RewriteProposalMixin:
    def check_proposal_source(self, db, project_id, branch_id, proposal):
        ref = proposal.get('proposal_source')
        if not ref:
            return
        row = self.one(db, 'SELECT * FROM drafts WHERE id=? AND project_id=? AND branch_id=?',
                       (ref['draft_id'], project_id, branch_id))
        source = json.loads(row['payload'])
        require(row['status'] == 'draft' and row['version'] == ref['version']
                and draft_signature(source) == ref['signature']
                and source['chapter_id'] == proposal['chapter_id'],
                'STALE_REWRITE_SOURCE', '原稿已更新，候选修订仍保留，请对照最新原稿处理。', 409)
        self.assert_head(self.branch(db, project_id, branch_id), ref['base_commit'])
        require(row['base_commit'] == ref['base_commit'], 'STALE_HEAD', '原稿基准已更新，请重新修订。', 409)

    def create_rewrite_proposal(self, project_id, branch_id, source_id, job_id):
        with self.transaction() as db:
            task = self.one(db, 'SELECT jobs.payload,runs.payload AS config FROM jobs JOIN runs ON runs.id=jobs.run_id '
                            'WHERE jobs.id=? AND runs.project_id=? AND runs.branch_id=?',
                            (job_id, project_id, branch_id))
            progress = json.loads(task['payload'])
            if progress.get('proposal_id'):
                row = self.one(db, "SELECT * FROM drafts WHERE id=? AND project_id=? AND branch_id=? AND status='rewrite_proposal'",
                               (progress['proposal_id'], project_id, branch_id))
                self.check_proposal_source(db, project_id, branch_id, json.loads(row['payload']))
                proposal_id = row['id']
            else:
                row = self.one(db, "SELECT * FROM drafts WHERE id=? AND project_id=? AND branch_id=? AND status='draft'",
                               (source_id, project_id, branch_id))
                self.assert_head(self.branch(db, project_id, branch_id), row['base_commit'])
                source = json.loads(row['payload'])
                config=json.loads(task['config'])
                require(not config.get('source_signature') or draft_signature(source)==config['source_signature'],
                        'STALE_DRAFT','原稿已更新，请按最新原稿重新生成修订。',409)
                proposal = copy.deepcopy(source)
                reuse = config.get('proposal_id')
                if reuse:
                    previous = self.one(db, "SELECT * FROM drafts WHERE id=? AND project_id=? AND branch_id=? AND status='rewrite_proposal'", (reuse, project_id, branch_id))
                    require(previous['version'] == config.get('proposal_version'), 'STALE_DRAFT', '候选已更新，请重新打开对照。', 409)
                    proposal = json.loads(previous['payload'])
                    require(proposal['proposal_source']['draft_id'] == source_id, 'WRONG_BRANCH', '候选不属于当前原稿。', 409)
                    self.check_proposal_source(db, project_id, branch_id, proposal)
                for key in ('rewrite_history', 'recovery_info', 'accepted_commit', 'accepted_revision'):
                    proposal.pop(key, None)
                proposal_id = reuse or uid('proposal')
                timestamp = now()
                proposal.update({'id': proposal_id, 'job_id': job_id, 'proposal_generated': False,
                                 'proposal_source': {'draft_id': source_id, 'version': row['version'],
                                                     'signature': draft_signature(source), 'base_commit': row['base_commit']}})
                if config.get('rewrite_mode') == 'issues':
                    proposal['repair_targets'] = copy.deepcopy(config['repair_targets'])
                    proposal['repair_mode'] = 'issues'
                if reuse:
                    proposal['proposal_generated'] = True
                    db.execute('UPDATE drafts SET payload=?,version=version+1,updated_at=? WHERE id=?', (dump(proposal), timestamp, proposal_id))
                else:
                    db.execute('INSERT INTO drafts VALUES(?,?,?,?,?,?,?,?,?)',
                               (proposal_id, project_id, branch_id, row['base_commit'], dump(proposal), 1, 'rewrite_proposal', timestamp, timestamp))
                progress.update({'proposal_id': proposal_id, 'forced_rewrite_done': False, 'quality_round': 0})
                db.execute('UPDATE jobs SET payload=?,updated_at=? WHERE id=?', (dump(progress), timestamp, job_id))
        return self.draft(project_id, branch_id, proposal_id)

    def proposal_metadata(self, db, project_id, branch_id):
        grouped = {}
        for row in db.execute("SELECT * FROM drafts WHERE project_id=? AND branch_id=? AND status='rewrite_proposal' ORDER BY created_at DESC",
                              (project_id, branch_id)):
            proposal = json.loads(row['payload'])
            if not proposal.get('proposal_generated'):
                continue
            ref = proposal['proposal_source']
            task = db.execute('SELECT status FROM jobs WHERE id=?', (proposal.get('job_id'),)).fetchone()
            report = proposal.get('review') or {}
            item = {'id': row['id'], 'version': row['version'], 'source_id': ref['draft_id'],
                    'title': proposal['title'], 'chars': count_chars(proposal['text']), 'created_at': row['created_at'],
                    'processing': bool(task and task['status'] in BUSY),
                    'reviewed': bool(report.get('model_checked')),
                    'repair_mode': proposal.get('repair_mode'),
                    'repair_total': len(proposal.get('repair_targets', [])),
                    'repair_resolved': sum(c.get('resolved', False) for c in (proposal.get('model_review') or {}).get('repair_checks', [])),
                    'passed': bool(report.get('model_passed')) and not any(i['severity'] == 'must_fix' for i in report.get('issues', []))}
            grouped.setdefault(ref['draft_id'], []).append(item)
        return grouped

    def rewrite_proposal(self, project_id, branch_id, proposal_id):
        with self.connect() as db:
            row = self.one(db, 'SELECT * FROM drafts WHERE id=? AND project_id=? AND branch_id=?', (proposal_id, project_id, branch_id))
            proposal = json.loads(row['payload'])
            require(proposal.get('proposal_source'), 'NOT_FOUND', '候选修订不存在。', 404)
            source_id = proposal['proposal_source']['draft_id']
            task = db.execute('SELECT status FROM jobs WHERE id=?', (proposal.get('job_id'),)).fetchone()
            processing = bool(task and task['status'] in BUSY)
            reason = ''
            try:
                self.check_proposal_source(db, project_id, branch_id, proposal)
            except AppError as error:
                reason = error.message
            can_apply = row['status'] == 'rewrite_proposal' and proposal.get('proposal_generated', False) and not processing and not reason
            if processing:
                reason = '候选修订正在处理，完成后可以采用。'
            elif not proposal.get('proposal_generated'):
                reason = '尚未生成可采用的修订，原稿保持不变。'
            elif row['status'] != 'rewrite_proposal':
                reason = '这份候选修订已处理。'
        return {'proposal': self.draft(project_id, branch_id, proposal_id),
                'source': self.draft(project_id, branch_id, source_id),
                'can_apply': bool(can_apply), 'processing': processing, 'reason': reason}

    def resolve_rewrite_proposal(self, project_id, branch_id, proposal_id, data, apply=False):
        with self.transaction() as db:
            row = self.one(db, "SELECT * FROM drafts WHERE id=? AND project_id=? AND branch_id=? AND status='rewrite_proposal'",
                           (proposal_id, project_id, branch_id))
            require(row['version'] == data.get('proposal_version'), 'STALE_DRAFT', '候选修订已更新，请重新查看对照。', 409)
            proposal = json.loads(row['payload'])
            ref = proposal['proposal_source']
            task = self.one(db, 'SELECT jobs.status,jobs.run_id,runs.status AS run_status FROM jobs JOIN runs ON runs.id=jobs.run_id WHERE jobs.id=?', (proposal['job_id'],))
            require(task['status'] not in BUSY, 'DRAFT_BUSY', '候选修订正在处理，请等待完成或先暂停任务。', 409)
            source_row = self.one(db, 'SELECT * FROM drafts WHERE id=? AND project_id=? AND branch_id=?', (ref['draft_id'], project_id, branch_id))
            if apply:
                self.assert_head(self.branch(db, project_id, branch_id), data.get('expected_head'))
                self.check_proposal_source(db, project_id, branch_id, proposal)
                require(source_row['version'] == data.get('source_version'), 'STALE_DRAFT', '原稿已更新，请重新查看对照。', 409)
                require(proposal.get('proposal_generated'), 'REWRITE_NOT_READY', '候选修订尚未生成。', 409)
                for pending in db.execute("SELECT jobs.id,jobs.status,jobs.payload FROM jobs JOIN runs ON runs.id=jobs.run_id WHERE runs.project_id=? AND runs.branch_id=? AND runs.status IN ('running','paused')", (project_id, branch_id)):
                    if pending['id'] != proposal['job_id'] and json.loads(pending['payload']).get('draft_id') == ref['draft_id']:
                        require(pending['status'] not in BUSY, 'DRAFT_BUSY', '原稿还有任务正在处理，请完成后再采用修订。', 409)
                source = json.loads(source_row['payload'])
                assert_revision_scope(source, proposal)
                source.setdefault('rewrite_history', []).append({k: source.get(k) for k in ('title', 'text', 'story_summary', 'model_review', 'target_chars')})
                # Evidence refers to the proposal while it is separate; after adoption it refers to this same text in the source draft.
                def rebind(value):
                    if isinstance(value, dict): return {k: rebind(v) for k, v in value.items()}
                    if isinstance(value, list): return [rebind(v) for v in value]
                    return ref['draft_id'] if value == proposal_id else value
                source.update({k: rebind(proposal.get(k)) for k in ('title', 'text', 'story_summary', 'changes', 'review', 'model_review', 'context_manifest', 'planning_context', 'memory_retrieval', 'repair_history') if k in proposal})
                source.pop('job_id', None)
                source['last_rewrite_proposal'] = proposal_id
                db.execute('UPDATE drafts SET payload=?,version=version+1,updated_at=? WHERE id=?', (dump(source), now(), ref['draft_id']))
            db.execute('UPDATE drafts SET status=?,updated_at=? WHERE id=?', ('proposal_applied' if apply else 'proposal_discarded', now(), proposal_id))
            if task['run_status'] not in ('deleted', 'cancelled'):
                status = 'completed' if apply else 'cancelled'
                db.execute('UPDATE jobs SET status=?,phase=?,updated_at=? WHERE id=?', (status, status, now(), proposal['job_id']))
                db.execute('UPDATE runs SET status=? WHERE id=?', (status, task['run_id']))
                db.execute('INSERT INTO job_events(job_id,phase,message,created_at) VALUES(?,?,?,?)',
                           (proposal['job_id'], status, '已采用候选修订，原稿保留在修改历史中。' if apply else '已保留原稿，候选修订已收起。', now()))
        return self.draft(project_id, branch_id, ref['draft_id'])
