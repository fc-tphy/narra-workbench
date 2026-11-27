"""Reversible whole-project deletion, including all branches and background work."""
import json
from .logic import dump, now, require, uid


class ProjectLifecycleMixin:
    def deleted_projects(self):
        with self.connect() as db:
            return [dict(r) for r in db.execute('SELECT * FROM project_trash ORDER BY deleted_at DESC')]

    def delete_project(self, project_id, title):
        with self.transaction() as db:
            project = self.one(db, 'SELECT * FROM projects WHERE id=?', (project_id,))
            branch, state = self.read_state(db, project_id, project['default_branch'])
            require(title == state['contract']['title'], 'TITLE_CONFIRMATION', '请输入完整作品名称确认删除。')
            db.execute('INSERT INTO project_trash VALUES(?,?,?)', (project_id, state['contract']['title'], now()))
            # Late model responses cannot commit: branch() rejects deleted projects.
            # Preserve checkpoints and originals for an explicit restore, never auto-resume.
            jobs = db.execute("SELECT jobs.id FROM jobs JOIN runs ON runs.id=jobs.run_id WHERE runs.project_id=? AND jobs.status NOT IN ('completed','cancelled')", (project_id,)).fetchall()
            for row in jobs:
                db.execute("UPDATE jobs SET status='cancelled',updated_at=? WHERE id=?", (now(), row['id']))
            db.execute("UPDATE runs SET status='cancelled' WHERE project_id=? AND status NOT IN ('completed','deleted')", (project_id,))
            for table in ('planning_jobs', 'story_jobs'):
                db.execute(f"UPDATE {table} SET status='cancelled',updated_at=? WHERE project_id=? AND status IN ('running','paused','completed','needs_review')", (now(), project_id))
            for row in db.execute("SELECT * FROM style_samples WHERE project_id=? AND status IN ('processing','analyzing')", (project_id,)).fetchall():
                payload = json.loads(row['payload'])
                payload['processing_id'] = uid('stopped_sample')
                payload['error'] = {'code': 'PROJECT_DELETED', 'message': '作品已删除，分析已停止。'}
                db.execute("UPDATE style_samples SET status='failed',payload=?,updated_at=? WHERE id=?", (dump(payload), now(), row['id']))
        return {'project_id': project_id, 'deleted': True, 'recoverable': True}

    def restore_project(self, project_id):
        with self.transaction() as db:
            self.one(db, 'SELECT * FROM project_trash WHERE project_id=?', (project_id,))
            db.execute('DELETE FROM project_trash WHERE project_id=?', (project_id,))
        return {'project_id': project_id, 'restored': True}
