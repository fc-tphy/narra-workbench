"""Persistent, scoped task discovery and live cumulative budget controls."""
import json
from .logic import require, dump, now
from .task_budget import TABLES, budget_summary, valid_budget

NAMES = {'run': '写作与审校', 'story': '一键规划', 'planning': '规划补全',
         'sample': '下载与风格学习', 'idea': '新作品构思'}


class TaskCenter:
    def __init__(self, store, worker, ideas, samples, planning, story):
        self.store, self.worker = store, worker
        self.ideas, self.samples, self.planning, self.story = ideas, samples, planning, story

    def _row(self, db, pid, bid, kind, task_id, allow_removed=False):
        require(kind in TABLES, 'INVALID_TASK_KIND', '请选择有效任务。')
        if kind != 'idea': self.store.branch(db, pid, bid)
        row = self.store.one(db, 'SELECT * FROM ' + TABLES[kind] + ' WHERE id=?', (task_id,))
        p = json.loads(row['payload'])
        if kind != 'idea':
            require(row['project_id'] == pid and (row.get('branch_id') or p.get('branch_id')) == bid,
                    'NOT_FOUND', '任务不属于当前作品或分支。', 404)
        if not allow_removed:
            require(row['status'] not in ('deleted', 'archived') and not db.execute(
                'SELECT 1 FROM task_record_deletions WHERE kind=? AND task_id=?', (kind, task_id)).fetchone(),
                'NOT_FOUND', '任务记录已移除。', 404)
        return row, p

    @staticmethod
    def _active(db, kind, row):
        if row['status'] in ('running', 'queued', 'processing', 'analyzing'):
            return True
        # A pause request takes effect at a checkpoint; an in-flight chapter
        # must finish stopping before its parent record can be removed.
        return kind == 'run' and bool(db.execute(
            "SELECT 1 FROM jobs WHERE run_id=? AND status IN ('preparing','planning','writing','rewriting','reviewing','committing') LIMIT 1",
            (row['id'],)).fetchone())

    def _summary(self, db, kind, row):
        p = json.loads(row['payload'])
        if kind != 'run' and row['status'] not in ('running', 'processing', 'analyzing'):
            if p.get('active_call'):
                if not p.get('attempts') and p.get('usage'): p['attempts'] = [{'usage': p['usage']}]
                p.setdefault('attempts', []).append({'usage': {'cost': None}})
                p['active_call'] = False
        records = None
        title = NAMES[kind]
        progress = ''
        if kind == 'run':
            records = [self.worker.priced_payload(json.loads(j['payload']), p)
                       for j in db.execute('SELECT payload FROM jobs WHERE run_id=?', (row['id'],))]
            title = {'review': '章节审核', 'rewrite': 'AI 修改', 'generate': '连续写作'}.get(p.get('operation', 'generate'), NAMES[kind])
        elif kind == 'story':
            if p.get('config', {}).get('scope') == 'volume_segments': title = '本卷章段安排'
            progress = '%s / %s 个阶段 · %s' % (p.get('step', 0), len(p.get('stages', [])), p.get('progress', '正在准备'))
        elif kind == 'planning':
            title = '%s · %s' % (p.get('scope_label', '规划补全'), p.get('target_title', ''))
            progress = '%s 个项目' % len(p.get('targets', []))
        elif kind == 'sample':
            title = row['name']
            lp, dp = p.get('learning_progress') or {}, p.get('download_progress') or {}
            progress = ('已学 %s / %s 段' % (lp.get('completed', 0), lp.get('total', 0))) if lp else ('下载 %s / %s 章' % (dp.get('completed', 0), dp.get('total', 0))) if dp else '样本导入与分析'
        else:
            field = {'all': '整套构思', 'title': '起名', 'genre': '题材', 'theme': '核心主题', 'conflict': '核心冲突'}.get(p.get('field'), '构思')
            title = '%s · %s' % (field, p.get('preferences', {}).get('title') or '新作品')
            progress = '新作品构思 · 全局记录'
        error = p.get('error') or p.get('apply_error')
        if isinstance(error, dict): error = {k: error.get(k) for k in ('code', 'message')}
        return {'kind': kind, 'id': row['id'], 'title': title, 'status': row['status'],
                'created_at': row['created_at'], 'progress': progress,
                'can_delete': not self._active(db, kind, row),
                'error': error, 'budget': budget_summary(p, records),
                'has_result': bool(p.get('output') or p.get('analysis') or (kind == 'story' and p.get('step'))),
                'download_pending': bool(p.get('download_pending'))}

    def list(self, pid, bid):
        tasks, totals = [], {'spent': 0, 'reserved': 0, 'estimated': 0, 'unknown_calls': 0, 'input_tokens': 0, 'output_tokens': 0, 'unknown_tokens': False}
        with self.store.connect() as db:
            if pid or bid: self.store.branch(db, pid, bid)
            removed = {(r['kind'], r['task_id']) for r in db.execute('SELECT kind,task_id FROM task_record_deletions')}
            for kind, table in TABLES.items():
                if kind == 'idea': rows = db.execute('SELECT * FROM idea_jobs').fetchall()
                elif not pid: continue
                elif kind == 'sample':
                    rows = [r for r in db.execute('SELECT * FROM style_samples WHERE project_id=?', (pid,)) if json.loads(r['payload']).get('branch_id') == bid]
                else: rows = db.execute('SELECT * FROM '+table+' WHERE project_id=? AND branch_id=?', (pid, bid)).fetchall()
                for row in rows:
                    summary = self._summary(db, kind, dict(row))
                    for key in totals:
                        if key == 'unknown_tokens': totals[key] |= summary['budget'][key]
                        else: totals[key] += summary['budget'][key]
                    if row['status'] not in ('deleted', 'archived') and (kind, row['id']) not in removed:
                        tasks.append(summary)
        tasks.sort(key=lambda t: (t['created_at'], t['id']), reverse=True)
        return {'tasks': tasks, 'totals': totals}

    def detail(self, pid, bid, kind, task_id):
        with self.store.connect() as db:
            row, p = self._row(db, pid, bid, kind, task_id)
            result = self._summary(db, kind, row)
        # Only user-facing results; never model routes, credentials, or full source context.
        keys = {'idea': ('field', 'preferences', 'constraints', 'output'),
                'planning': ('targets', 'output', 'field_mode', 'base_head', 'applied_count'),
                'sample': ('analysis', 'learning_progress', 'download_progress', 'analysis_mode'),
                'story': (), 'run': ()}[kind]
        return {**result, 'result': {k: p[k] for k in keys if k in p}}

    def increase(self, pid, bid, kind, task_id, amount):
        cap = valid_budget(amount)
        with self.store.transaction() as db:
            row, p = self._row(db, pid, bid, kind, task_id)
            old = p.get('budget') or 0
            require(cap >= old, 'BUDGET_CHANGED', '预算已更新，请刷新后填写不低于当前值的累计上限。', 409)
            if cap > old:
                p['budget'] = cap
                p.setdefault('budget_updates', []).append({'from': old, 'to': cap, 'at': now()})
                db.execute('UPDATE '+TABLES[kind]+' SET payload=? WHERE id=?', (dump(p), task_id))
            row['payload'] = dump(p)
            return self._summary(db, kind, row)

    def resume(self, pid, bid, kind, task_id):
        with self.store.connect() as db:
            row, p = self._row(db, pid, bid, kind, task_id)
        if kind == 'run': return self.worker.control(pid, bid, task_id, 'resume')
        if kind == 'story': return self.story.control(pid, bid, task_id, 'resume', {})
        if kind == 'sample':
            if p.get('download_pending'): return self.samples.resume_download(pid, bid, task_id)
            return self.samples.analyze(pid, bid, task_id, {})
        if kind == 'idea': return self.ideas.resume(task_id)
        return self.planning.resume(pid, bid, task_id)

    def delete(self, pid, bid, kind, task_id):
        """Remove a stopped task from history while retaining results and usage."""
        with self.store.transaction() as db:
            row, p = self._row(db, pid, bid, kind, task_id, allow_removed=True)
            require(not self._active(db, kind, row), 'TASK_BUSY',
                    '任务仍在执行，请等它停止后再删除记录。', 409)
            db.execute('INSERT OR IGNORE INTO task_record_deletions VALUES(?,?,?)', (kind, task_id, now()))
            if kind != 'sample':
                p.setdefault('deleted_at', now())
                p.setdefault('status_before_deletion', row['status'])
                db.execute('UPDATE '+TABLES[kind]+" SET status='deleted',payload=? WHERE id=?", (dump(p), task_id))
                if kind == 'run':
                    db.execute("UPDATE jobs SET status='cancelled',updated_at=? WHERE run_id=? AND status!='completed'", (now(), task_id))
            # A sample is both a task and an asset: keep its ready state,
            # downloaded text and learned rules available in the sample library.
        return {'id': task_id, 'kind': kind, 'status': 'deleted', 'chapters_preserved': True,
                'drafts_preserved': True, 'results_preserved': True, 'usage_preserved': True}
