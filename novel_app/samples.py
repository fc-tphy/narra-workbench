"""Uploaded fiction, style-method extraction, and immutable writing references."""
import base64
import hashlib
import json
import threading
from pathlib import Path
from .logic import AppError, require, uid, now, dump, count_chars
from .documents import extract_document, select_passages, MAX_UPLOAD

CATEGORIES = {'language': '语言风格', 'narrative': '叙事手法', 'character': '人物描写'}


from .full_learning import FullLearningMixin
from .online_books import validate_selection, download_book, search_books
from .task_budget import merge_budget, refresh_budget, budget_summary, valid_budget
from .usage import aggregate_usage


class SampleService(FullLearningMixin):
    def __init__(self, store, provider):
        self.store, self.provider = store, provider
        self.limit = threading.Semaphore(2)

    def _submit(self, project_id, sample_id, analyze_only):
        with self.store.connect() as db:
            processing_id = json.loads(self.store.one(db, 'SELECT payload FROM style_samples WHERE id=? AND project_id=?', (sample_id, project_id))['payload']).get('processing_id')
        def task():
            with self.limit:
                self._process(project_id, sample_id, analyze_only, processing_id)
        threading.Thread(target=task, name='narra-style', daemon=True).start()

    def recover(self):
        with self.store.transaction() as db:
            for row in db.execute("SELECT * FROM style_samples WHERE status IN ('processing','analyzing')").fetchall():
                payload = json.loads(row['payload'])
                uncertain = bool(payload.get('active_call'))
                payload['error'] = '上次分析中断，请核对服务商调用记录后重新分析。' if uncertain else '样本读取已中断，可重新分析。'
                if uncertain:
                    payload['usage'] = {**payload.get('active_connection', {}), 'task': 'style_learning', 'cost': None}
                    payload.setdefault('attempts', []).append({'usage': payload['usage'], 'created_at': now()})
                payload['active_call'] = False
                db.execute("UPDATE style_samples SET status=?,payload=?,updated_at=? WHERE id=?", ('result_unknown' if uncertain else 'uploaded', dump(payload), now(), row['id']))

    def list(self, project_id, branch_id):
        with self.store.connect() as db:
            _, state = self.store.read_state(db, project_id, branch_id)
            active = {e['sample_id'] for e in state.get('style_examples', []) if e.get('enabled', True)}
            result = []
            for row in db.execute("SELECT * FROM style_samples WHERE project_id=? AND status!='archived' ORDER BY created_at DESC", (project_id,)):
                payload = json.loads(row['payload'])
                item = {'id': row['id'], 'name': row['name'], 'category': row['category'], 'status': row['status'], 'file_hash': row['file_hash'], 'created_at': row['created_at'], 'active': row['id'] in active, **{k: payload.get(k) for k in ('chars', 'metadata', 'analysis', 'error', 'usage', 'passages', 'analysis_mode', 'learning_progress', 'online_source', 'download_progress', 'download_pending')}}
                if item.get('online_source'):
                    item['online_source'] = {k:v for k,v in item['online_source'].items() if k != 'chapters'}
                result.append(item)
            return result

    def upload(self, project_id, branch_id, data):
        category = data.get('category', 'language')
        require(category in CATEGORIES, 'INVALID_CATEGORY', '请选择语言、叙事或人物描写样本。')
        name = Path(str(data.get('name', '')).replace('\\', '/')).name[:180]
        require(name, 'MISSING_FILE', '请选择要上传的小说或文本。')
        encoded = data.get('content_base64', '')
        require(isinstance(encoded, str) and len(encoded) <= MAX_UPLOAD * 4 // 3 + 16, 'UPLOAD_SIZE', '每个样本最多 12 MB。', 413)
        try:
            raw = base64.b64decode(encoded, validate=True)
        except Exception:
            raise AppError('INVALID_FILE', '文件内容读取失败，请重新选择。')
        require(0 < len(raw) <= MAX_UPLOAD, 'UPLOAD_SIZE', '每个样本最多 12 MB。', 413)
        budget = float(data.get('budget', 1))
        require(budget > 0, 'INVALID_BUDGET', '请填写大于零的样本分析预算。')
        auto = bool(data.get('analyze'))
        if auto:
            self.provider.require_tasks(['style_learning'])
        file_hash, sample_id = hashlib.sha256(raw).hexdigest(), uid('sample')
        payload = {'branch_id': branch_id, 'budget': budget, 'auto_apply': bool(data.get('apply', True)), 'analyze_after_parse': auto,
                   'model_routes': self.provider.route_snapshot(['style_learning']) if auto else None}
        payload.update(self.learning_options(data))
        payload['processing_id'] = uid('sample_task')
        with self.store.transaction() as db:
            self.store.branch(db, project_id, branch_id)
            db.execute('INSERT OR IGNORE INTO sample_files VALUES(?,?)', (file_hash, raw))
            db.execute('INSERT INTO style_samples VALUES(?,?,?,?,?,?,?,?,?)', (sample_id, project_id, category, name, file_hash, dump(payload), 'processing', now(), now()))
        self._submit(project_id, sample_id, False)
        return {'id': sample_id, 'status': 'processing'}

    @staticmethod
    def learning_options(data):
        mode = data.get('analysis_mode', 'sample')
        size = data.get('segment_chars', 12000)
        require(mode in ('sample', 'full') and isinstance(size, int) and not isinstance(size, bool) and size >= 1000, 'INVALID_INPUT', '请选择学习范围，分段长度至少为 1000 字符。')
        return {'analysis_mode': mode, 'segment_chars': size}

    def import_book(self, project_id, branch_id, data):
        source = validate_selection(data.get('book', {}))
        category = data.get('category', 'language')
        require(category in CATEGORIES, 'INVALID_CATEGORY', '请选择学习方向。')
        budget = float(data.get('budget', 1))
        require(0 < budget < float('inf'), 'INVALID_BUDGET', '请填写大于零的总预算。')
        analyze = data.get('analyze', True) is True
        if analyze: self.provider.require_tasks(['style_learning'])
        payload = {'branch_id': branch_id, 'budget': budget, 'auto_apply': data.get('apply', True) is True,
                   'analyze_after_parse': analyze, 'online_source': source, 'download_pending': True,
                   'model_routes': self.provider.route_snapshot(['style_learning']) if analyze else None,
                   **self.learning_options(dict(data, analysis_mode='full'))}
        sample_id = uid('sample'); empty_hash = hashlib.sha256(b'').hexdigest()
        payload['processing_id'] = uid('sample_task')
        with self.store.transaction() as db:
            self.store.branch(db, project_id, branch_id)
            db.execute('INSERT OR IGNORE INTO sample_files VALUES(?,?)', (empty_hash, b''))
            db.execute('INSERT INTO style_samples VALUES(?,?,?,?,?,?,?,?,?)', (sample_id, project_id, category,
                       source.get('title', '正在下载书目全文'), empty_hash, dump(payload), 'processing', now(), now()))
        self._submit(project_id, sample_id, False)
        return {'id': sample_id, 'status': 'processing'}

    def analyze(self, project_id, branch_id, sample_id, data):
        self.provider.require_tasks(['style_learning'])
        with self.store.transaction() as db:
            self.store.branch(db, project_id, branch_id)
            row = self.store.one(db, 'SELECT * FROM style_samples WHERE id=? AND project_id=?', (sample_id, project_id))
            if row['status'] in ('processing', 'analyzing'):
                return {'id': sample_id, 'status': row['status']}
            require(row['status'] != 'archived', 'SAMPLE_REMOVED', '样本已移出列表。', 409)
            require(row['status'] != 'result_unknown' or data.get('confirm_unknown'), 'UPSTREAM_RESULT_UNKNOWN', '请核对上次调用记录，并确认再次分析。', 409)
            payload = json.loads(row['payload'])
            payload.update({'branch_id': branch_id, 'budget': max(payload.get('budget', 0), valid_budget(float(data.get('budget', payload.get('budget', 1))))), 'auto_apply': bool(data.get('apply', True)), 'analyze_after_parse': True})
            settings = self.learning_options({**payload, **data})
            if any(payload.get(k) != v for k, v in settings.items()):
                for key in ('segment_analyses', 'synthesis_level', 'synthesis_done', 'learning_progress', 'analysis'):
                    payload.pop(key, None)
                if payload.get('metadata', {}).get('truncated'):
                    payload.pop('passages', None)
            payload.update(settings)
            payload['processing_id'] = uid('sample_task')
            payload['model_routes'] = self.provider.route_snapshot(['style_learning'])
            require(payload['budget'] > 0, 'INVALID_BUDGET', '请填写大于零的分析预算。')
            payload.pop('error', None)
            db.execute("UPDATE style_samples SET status=?,payload=?,updated_at=? WHERE id=?", ('processing' if payload.get('download_pending') else 'analyzing', dump(payload), now(), sample_id))
            db.execute("DELETE FROM task_record_deletions WHERE kind='sample' AND task_id=?", (sample_id,))
        self._submit(project_id, sample_id, True)
        return {'id': sample_id, 'status': 'analyzing'}

    def resume_download(self, project_id, branch_id, sample_id):
        with self.store.transaction() as db:
            self.store.branch(db, project_id, branch_id)
            row = self.store.one(db, 'SELECT * FROM style_samples WHERE id=? AND project_id=?', (sample_id, project_id))
            payload = json.loads(row['payload'])
            require(payload.get('download_pending') and row['status'] != 'archived', 'BOOK_DOWNLOAD_COMPLETE', '这个样本已完成下载。', 409)
            if row['status'] in ('processing', 'analyzing'):
                return {'id': sample_id, 'status': row['status']}
            if payload.get('analyze_after_parse'):
                self.provider.require_tasks(['style_learning'])
            payload.update(branch_id=branch_id, processing_id=uid('sample_task'))
            payload.pop('error', None)
            db.execute("UPDATE style_samples SET status='processing',payload=?,updated_at=? WHERE id=?", (dump(payload), now(), sample_id))
            db.execute("DELETE FROM task_record_deletions WHERE kind='sample' AND task_id=?", (sample_id,))
        self._submit(project_id, sample_id, False)
        return {'id': sample_id, 'status': 'processing'}

    def _download_checkpoint(self, project_id, sample_id, payload):
        with self.store.transaction() as db:
            self.store.branch(db, project_id, payload['branch_id'])
            row = self.store.one(db, 'SELECT status,payload FROM style_samples WHERE id=? AND project_id=?', (sample_id, project_id))
            require(row['status'] == 'processing' and json.loads(row['payload']).get('processing_id') == payload.get('processing_id'),
                    'SAMPLE_REMOVED', '本次下载已停止，旧结果已保留。', 409)
            merge_budget(db, 'sample', sample_id, payload)
            db.execute('UPDATE style_samples SET payload=?,updated_at=? WHERE id=?', (dump(payload), now(), sample_id))

    def pause_download(self, project_id, branch_id, sample_id):
        with self.store.transaction() as db:
            self.store.branch(db, project_id, branch_id)
            row = self.store.one(db, 'SELECT payload FROM style_samples WHERE id=? AND project_id=?', (sample_id, project_id))
            payload = json.loads(row['payload'])
            require(payload.get('download_pending'), 'BOOK_DOWNLOAD_COMPLETE', '这个样本已完成下载。', 409)
            payload.update(processing_id=uid('sample_task'), error='下载已暂停，已下载章节保留，可继续下载。')
            db.execute("UPDATE style_samples SET status='failed',payload=?,updated_at=? WHERE id=?", (dump(payload), now(), sample_id))
        return {'id': sample_id, 'status': 'failed'}

    def _finish_processing(self, project_id, sample_id, payload, status):
        with self.store.transaction() as db:
            if db.execute('SELECT 1 FROM project_trash WHERE project_id=?', (project_id,)).fetchone(): return False
            row = self.store.one(db, 'SELECT payload,status FROM style_samples WHERE id=? AND project_id=?', (sample_id, project_id))
            if row['status'] not in ('processing', 'analyzing', 'ready') or json.loads(row['payload']).get('processing_id') != payload.get('processing_id'): return False
            merge_budget(db, 'sample', sample_id, payload)
            db.execute('UPDATE style_samples SET status=?,payload=?,updated_at=? WHERE id=?', (status, dump(payload), now(), sample_id))
            return True

    def _process(self, project_id, sample_id, analyze_only, processing_id=None):
        with self.store.connect() as db:
            row = self.store.one(db, 'SELECT * FROM style_samples WHERE id=? AND project_id=?', (sample_id, project_id))
            raw = self.store.one(db, 'SELECT data FROM sample_files WHERE hash=?', (row['file_hash'],))['data']
        payload = json.loads(row['payload'])
        if processing_id is not None and payload.get('processing_id') != processing_id: return
        try:
            with self.store.connect() as db:
                self.store.branch(db, project_id, payload['branch_id'])
            if payload.get('download_pending'):
                if payload['online_source']['source'] == 'web':
                    from .web_novels import download_web_book
                    name, raw, source = download_web_book(payload['online_source'], payload,
                        lambda: self._download_checkpoint(project_id, sample_id, payload))
                else:
                    name, raw, source = download_book(payload['online_source'])
                file_hash = hashlib.sha256(raw).hexdigest()
                payload.update(online_source=source, download_pending=False)
                payload.pop('downloaded_chapters', None)
                with self.store.transaction() as db:
                    self.store.branch(db, project_id, payload['branch_id'])
                    current = self.store.one(db, 'SELECT payload,status FROM style_samples WHERE id=?', (sample_id,))
                    require(current['status'] == 'processing' and json.loads(current['payload']).get('processing_id') == payload.get('processing_id'), 'SAMPLE_REMOVED', '本次下载已经停止。', 409)
                    db.execute('INSERT OR IGNORE INTO sample_files VALUES(?,?)', (file_hash, raw))
                    merge_budget(db, 'sample', sample_id, payload)
                    db.execute("UPDATE style_samples SET name=?,file_hash=?,payload=? WHERE id=? AND status='processing'", (name, file_hash, dump(payload), sample_id))
                row.update(name=name, file_hash=file_hash)
            if not payload.get('passages'):
                text, metadata = extract_document(row['name'], raw, full_text=True) if payload.get('analysis_mode') == 'full' else extract_document(row['name'], raw)
                payload.update({'text': text, 'chars': count_chars(text), 'metadata': metadata, 'passages': select_passages(text)})
            status = 'uploaded'
            if payload.get('analyze_after_parse'):
                full = payload.get('analysis_mode') == 'full'
                result, usage = (self._analyze_full if full else self._analyze)(project_id, sample_id, row['category'], payload)
                if not full: payload.setdefault('attempts', []).append({'usage': usage, 'created_at': now()})
                payload.update({'analysis': result, 'usage': aggregate_usage(payload)})
                payload['active_call'] = False
                payload.pop('error', None)
                status = 'ready'
            if not self._finish_processing(project_id, sample_id, payload, status): return
            if status == 'ready' and payload.get('auto_apply'):
                self.apply(project_id, payload['branch_id'], sample_id, True)
        except AppError as error:
            payload['error'] = error.message
            if isinstance(error.details, dict) and error.details.get('usage'):
                payload['usage'] = error.details['usage']
                payload.setdefault('attempts', []).append({'usage': payload['usage'], 'reservation': payload.get('active_reservation', 0), 'created_at': now()})
            elif payload.get('active_call'):
                payload['usage'] = {**payload.get('active_connection', {}), 'task': 'style_learning', 'cost': None}
                payload.setdefault('attempts', []).append({'usage': payload['usage'], 'reservation': payload.get('active_reservation', 0), 'created_at': now()})
            payload['active_call'] = False
            status = 'result_unknown' if error.code == 'UPSTREAM_RESULT_UNKNOWN' else 'ready' if payload.get('analysis') else 'failed'
            self._finish_processing(project_id, sample_id, payload, status)
        except Exception:
            payload['error'] = '样本处理未完成，请重新上传或分析。'
            status = 'result_unknown' if payload.get('active_call') else 'failed'
            if payload.get('active_call'):
                payload['usage'] = {**payload.get('active_connection', {}), 'task': 'style_learning', 'cost': None}
                payload.setdefault('attempts', []).append({'usage': payload['usage'], 'created_at': now()})
            payload['active_call'] = False
            self._finish_processing(project_id, sample_id, payload, status)

    def _analyze(self, project_id, sample_id, category, payload):
        with self.provider.using_routes(payload.get('model_routes')):
            cfg = self.provider.config('style_learning')
            with self.provider.using_config('style_learning', cfg):
                self.provider.require_tasks(['style_learning'])
                context = self.store.context(project_id, payload['branch_id'])
                reserve = self.provider.estimate({'category': category, 'passages': payload['passages'], 'context': self.provider.prompt_context(context, 'style_learning')}, system=self.provider.system_prompt(context, 'style_learning'), task='style_learning')
                require(reserve is not None, 'UNKNOWN_PRICING', '请填写模型单价后继续分析。', 409)
                refresh_budget(self.store, 'sample', sample_id, payload)
                costs = budget_summary(payload)
                require(not costs['unknown_calls'], 'UNKNOWN_COST', '已有学习调用费用待核对，学习记录已保留。', 409)
                require(costs['spent'] + reserve <= payload['budget'], 'BUDGET_LIMIT_REACHED', '样本分析预算不足，请增加预算后重试。', 409)
                payload['active_call'] = True
                payload['active_reservation'] = reserve
                payload['active_connection'] = self.provider.identity(cfg)
                self._sample_checkpoint(project_id, sample_id, payload)
                return self.provider.analyze_sample(payload['passages'], category, context=context)

    def apply(self, project_id, branch_id, sample_id, enabled, expected=None):
        with self.store.transaction() as db:
            branch, state = self.store.read_state(db, project_id, branch_id)
            if expected:
                self.store.assert_head(branch, expected)
            row = self.store.one(db, 'SELECT * FROM style_samples WHERE id=? AND project_id=?', (sample_id, project_id))
            payload = json.loads(row['payload'])
            require(row['status'] == 'ready' and payload.get('analysis'), 'SAMPLE_NOT_READY', '请先完成样本分析。', 409)
            examples = state.setdefault('style_examples', [])
            for example in examples:
                if example['sample_id'] == sample_id:
                    example['enabled'] = False
            if enabled:
                profile = payload['analysis']
                techniques = [{k: str(t.get(k, ''))[:600] for k in ('name', 'description', 'application', 'quote')} for t in profile['techniques'][:8]]
                examples.append({'id': uid('example'), 'sample_id': sample_id, 'file_hash': row['file_hash'], 'category': row['category'], 'name': row['name'], 'enabled': True, 'summary': str(profile['summary'])[:1200], 'techniques': techniques, 'writing_notes': str(profile['writing_notes'])[:1600], 'review_points': [str(point)[:300] for point in profile.get('review_points', [])[:12]], 'created_at': now()})
                active = [e for e in examples if e['category'] == row['category'] and e.get('enabled', True)]
                for old in active[:-3]:
                    old['enabled'] = False
            state['style_version'] += 1
            head = self.store._commit(db, project_id, branch_id, state, ('学习' if enabled else '停用') + CATEGORIES[row['category']] + ' · ' + row['name'], branch['head'])
        return {'head': head, 'sample_id': sample_id, 'enabled': enabled}
