import json
import mimetypes
import threading
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from .logic import AppError, require, timeline_validate
from .model_connections import assert_connection_idle


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def make_handler(store, worker, provider, port, ideas=None, samples=None, planning=None, story=None):
    if story is None:
        from .story_workspace import StoryWorkspaceService
        story = StoryWorkspaceService(store, provider)
    if planning is None:
        from .plan_completion import PlanningService
        planning = PlanningService(store, provider)
    if ideas is None:
        from .ideas import IdeaService
        ideas = IdeaService(store, provider)
    if samples is None:
        from .samples import SampleService
        samples = SampleService(store, provider)
    from .task_center import TaskCenter
    tasks = TaskCenter(store, worker, ideas, samples, planning, story)
    class Handler(BaseHTTPRequestHandler):
        server_version = 'Narra/0.12.7'

        def log_message(self, fmt, *args):
            # Request paths never contain credentials; suppress routine poll traffic.
            if args and str(args[1] if len(args)>1 else '') not in ('200','202'):
                super().log_message(fmt,*args)

        def headers_for(self, status, content_type, length):
            self.send_response(status)
            self.send_header('Content-Type',content_type)
            self.send_header('Content-Length',str(length))
            self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Referrer-Policy','no-referrer')
            self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
            self.end_headers()

        def respond(self,value,status=200):
            data=json.dumps(value,ensure_ascii=False).encode('utf-8')
            self.headers_for(status,'application/json; charset=utf-8',len(data))
            self.wfile.write(data)

        def validate_host(self):
            parsed=urllib.parse.urlsplit('http://' + self.headers.get('Host',''))
            require(parsed.hostname in ('127.0.0.1','localhost','::1'),'INVALID_HOST','此应用只接受本机访问。',403)
            origin=self.headers.get('Origin')
            if origin:
                require(origin in ('http://127.0.0.1:%s'%port,'http://localhost:%s'%port),'INVALID_ORIGIN','不接受其他站点发起的请求。',403)

        def read_json(self):
            require(self.headers.get('Content-Type','').split(';')[0]=='application/json','JSON_REQUIRED','请使用 JSON 请求。',415)
            size=int(self.headers.get('Content-Length','0'))
            require(0<size<=35*1024*1024,'INVALID_BODY','请求为空或超过 35MB。',413)
            try:
                def reject_constant(value):
                    raise ValueError('Non-finite number: ' + value)
                data=json.loads(self.rfile.read(size).decode('utf-8'), parse_constant=reject_constant)
            except (ValueError,UnicodeDecodeError):
                raise AppError('INVALID_JSON','请求不是有效的 UTF-8 JSON。')
            require(isinstance(data,dict),'INVALID_JSON','请求主体必须是 JSON 对象。')
            return data

        def do_GET(self):
            try:
                self.validate_host()
                parsed=urllib.parse.urlsplit(self.path)
                path=urllib.parse.unquote(parsed.path)
                q={k:v[-1] for k,v in urllib.parse.parse_qs(parsed.query).items()}
                pid,bid=q.get('project_id'),q.get('branch_id')
                if path=='/api/tasks': return self.respond(tasks.detail(pid,bid,q.get('kind'),q['id']) if q.get('id') else tasks.list(pid,bid))
                if path=='/api/health': return self.respond({'status':'ok','version':'0.12.7','storage':'project-local SQLite'})
                if path=='/api/projects': return self.respond({'projects':store.projects()})
                if path=='/api/projects/trash': return self.respond({'projects':store.deleted_projects()})
                if path=='/api/books/search':
                    from .online_books import search_books
                    return self.respond(search_books(q.get('title'),q.get('scope','catalog')))
                if path=='/api/story-planning':
                    return self.respond(story.public(story.get(pid,bid,q['id'])) if q.get('id') else {'jobs':story.list(pid,bid,compact=q.get('compact')=='1')})
                if path=='/api/provider': return self.respond(provider.public())
                if path=='/api/models': return self.respond(provider.public())
                if path=='/api/ideas': return self.respond(ideas.get(q.get('id')))
                if path=='/api/state': return self.respond(store.snapshot(pid,bid))
                if path=='/api/history': return self.respond({'commits':store.history(pid,bid)})
                if path=='/api/commit': return self.respond(store.commit_view(pid,bid,q.get('id')))
                if path=='/api/draft': return self.respond(store.draft(pid,bid,q.get('id')))
                if path=='/api/rewrite-proposal': return self.respond(store.rewrite_proposal(pid,bid,q.get('id')))
                if path=='/api/planning/preview': return self.respond(planning.prepare(pid,bid,q))
                if path=='/api/planning/completions': return self.respond(planning.get(pid,bid,q['id']) if q.get('id') else {'jobs':planning.list(pid,bid)})
                if path=='/api/samples': return self.respond({'samples':samples.list(pid,bid)})
                if path=='/api/trash': return self.respond({'items':store.trash(pid,bid)})
                if path=='/api/revision': return self.respond(store.revision(pid,bid,q.get('id')))
                if path=='/api/search': return self.respond(store.search(pid,bid,q.get('q',''),q.get('pov') or None,q.get('world_day')))
                if path=='/api/canon': return self.respond(store.canon(pid,bid,q.get('world_day'),q.get('pov') or None))
                if path=='/api/runs': return self.respond({'runs':worker.list_runs(pid,bid,compact=True),'totals':worker.usage_totals(pid,bid)})
                if path=='/api/runs/activity': return self.respond(worker.activity(pid,bid))
                if path=='/api/context': return self.respond(store.context(pid,bid,q.get('plan_id'), {'volume_id':q['volume_id']} if q.get('volume_id') else None))
                if path.startswith('/api/'):
                    raise AppError('NOT_FOUND','接口不存在。',404)
                if path.startswith('/exports/'):
                    name=path[len('/exports/'):]
                    require('/' not in name and '\\' not in name and name not in ('','.','..'),'INVALID_PATH','无效导出路径。',404)
                    base=store.root/'exports'
                    target=(base/name).resolve()
                else:
                    base=store.root/'web'
                    target=(base/('index.html' if path=='/' else path.lstrip('/'))).resolve()
                require(target.is_relative_to(base.resolve()) if hasattr(target,'is_relative_to') else str(target).startswith(str(base.resolve())+'/'),'INVALID_PATH','文件不在应用目录中。',404)
                require(target.is_file(),'NOT_FOUND','文件不存在。',404)
                data=target.read_bytes()
                # Serve module scripts consistently across OS MIME registries.
                mime={'.js':'text/javascript','.css':'text/css','.html':'text/html','.json':'application/json','.svg':'image/svg+xml'}.get(target.suffix.lower()) or mimetypes.guess_type(str(target))[0] or 'application/octet-stream'
                if target.suffix in ('.js','.css','.html','.txt','.md','.json'):
                    mime += '; charset=utf-8'
                self.headers_for(200,mime,len(data))
                self.wfile.write(data)
            except AppError as error:
                self.respond({'error':error.as_dict()},error.status)
            except (ValueError,TypeError,KeyError):
                self.respond({'error':{'code':'INVALID_INPUT','message':'输入格式不正确或缺少必要字段。','retryable':False}},400)
            except (BrokenPipeError,ConnectionResetError):
                pass
            except Exception:
                traceback.print_exc()
                self.respond({'error':{'code':'INTERNAL_ERROR','message':'本地服务内部错误，数据与历史版本已保留。','retryable':True}},500)

        def do_POST(self):
            try:
                self.validate_host()
                data=self.read_json()
                path=urllib.parse.urlsplit(self.path).path
                pid,bid=data.get('project_id'),data.get('branch_id')
                expected=data.get('expected_head')
                status=200
                if path=='/api/projects': result=store.create_project(data)
                elif path=='/api/projects/delete': result=store.delete_project(pid,data.get('title'))
                elif path=='/api/projects/restore': result=store.restore_project(pid)
                elif path=='/api/story-planning':
                    result=story.start(pid,bid,data)
                    status=202
                elif path=='/api/story-planning/preview': result=story.public(story.prepare(pid,bid,data))
                elif path=='/api/story-planning/apply': result=story.apply(pid,bid,data.get('id'),expected)
                elif path=='/api/story-planning/control': result=story.control(pid,bid,data.get('id'),data.get('action'),data)
                elif path=='/api/import-project': result=store.import_package(data.get('package',{}))
                elif path=='/api/provider': result=provider.save(data)
                elif path=='/api/models': result=provider.manage(data, lambda pid: assert_connection_idle(store, provider, pid))
                elif path=='/api/ideas':
                    result=ideas.start(data)
                    status=202
                elif path=='/api/planning/completions':
                    result=planning.start(pid,bid,data)
                    status=202
                elif path=='/api/planning/preview': result=planning.prepare(pid,bid,data)
                elif path=='/api/planning/completions/apply': result=planning.apply(pid,bid,data.get('id'),expected)
                elif path=='/api/samples/upload':
                    result=samples.upload(pid,bid,data)
                    status=202
                elif path=='/api/samples/import-book':
                    result=samples.import_book(pid,bid,data)
                    status=202
                elif path=='/api/books/inspect':
                    from .web_novels import inspect_book
                    result=inspect_book(data.get('url'),data.get('catalog_pages',20))
                elif path=='/api/samples/resume-download':
                    result=samples.resume_download(pid,bid,data.get('id'))
                    status=202
                elif path=='/api/samples/pause-download':
                    result=samples.pause_download(pid,bid,data.get('id'))
                elif path=='/api/samples/analyze':
                    result=samples.analyze(pid,bid,data.get('id'),data)
                    status=202
                elif path=='/api/samples/apply': result=samples.apply(pid,bid,data.get('id'),bool(data.get('enabled')),expected)
                elif path=='/api/mutate': result=store.mutate(pid,bid,expected,data.get('op'),data.get('data',{}))
                elif path=='/api/drafts': result=store.create_draft(pid,bid,data)
                elif path=='/api/draft/save': result=store.update_draft(pid,bid,data.get('id'),data)
                elif path=='/api/draft/undo-ai': result=store.undo_ai_edit(pid,bid,data.get('id'),data)
                elif path=='/api/draft/delete': result=store.trash_draft(pid,bid,data.get('id'),data.get('version'))
                elif path=='/api/chapter/delete': result=store.trash_chapter(pid,bid,data.get('chapter_id'),expected)
                elif path=='/api/chapter/move': result=store.move_chapter(pid,bid,data.get('chapter_id'),data.get('direction'),expected)
                elif path=='/api/trash/restore': result=store.restore_trash(pid,bid,data.get('id'),data.get('kind'),expected)
                elif path=='/api/draft/rebase': result=store.rebase_draft(pid,bid,data.get('id'),expected)
                elif path=='/api/draft/revise-candidate': result=store.revise_candidate(pid,bid,data.get('id'),data)
                elif path=='/api/rewrite-proposal/apply': result=store.resolve_rewrite_proposal(pid,bid,data.get('id'),data,apply=True)
                elif path=='/api/rewrite-proposal/discard': result=store.resolve_rewrite_proposal(pid,bid,data.get('id'),data)
                elif path=='/api/draft/review': result=store.review_draft(pid,bid,data.get('id'))
                elif path=='/api/draft/resolve': result=store.resolve_issue(pid,bid,data.get('id'),data)
                elif path=='/api/draft/patch-preview': result=store.patch_preview(pid,bid,data.get('id'),data)
                elif path=='/api/draft/patch': result=store.apply_patch(pid,bid,data.get('id'),data)
                elif path=='/api/draft/accept':
                    result=store.accept_draft(pid,bid,data.get('id'),data)
                    worker.wake.set()
                elif path=='/api/draft/publish':
                    result=store.save_manuscript(pid,bid,data.get('id'),data)
                elif path=='/api/impact': result=store.impact(pid,bid,data.get('chapter_id'))
                elif path=='/api/branches': result=store.fork(pid,bid,expected,data.get('name',''))
                elif path=='/api/restore': result=store.restore(pid,bid,expected,data.get('commit_id'))
                elif path=='/api/runs':
                    result=worker.create_run(pid,bid,data)
                    status=202
                elif path=='/api/tasks/budget': result=tasks.increase(pid,bid,data.get('kind'),data.get('id'),data.get('budget'))
                elif path=='/api/tasks/resume': result=tasks.resume(pid,bid,data.get('kind'),data.get('id'))
                elif path=='/api/tasks/delete': result=tasks.delete(pid,bid,data.get('kind'),data.get('id'))
                elif path=='/api/runs/control': result=worker.control(pid,bid,data.get('run_id'),data.get('action'),data.get('confirm_unknown',False),data.get('budget'),data)
                elif path=='/api/runs/delete': result=tasks.delete(pid,bid,'run',data.get('run_id'))
                elif path=='/api/jobs/reconcile': result=worker.reconcile_usage(pid,bid,data.get('job_id'),data)
                elif path=='/api/timeline/validate':
                    snap=store.snapshot(pid,bid)
                    require(not expected or expected==snap['branch']['head'],'STALE_HEAD','时间线版本已更新。',409)
                    result=timeline_validate(snap['state'],data.get('current_day'))
                elif path=='/api/export': result=store.export(pid,bid,data.get('format','project'))
                elif path=='/api/import-text': result=store.import_text(pid,bid,expected,data.get('text',''),data.get('title','导入正文'))
                elif path=='/api/backup': result=store.backup()
                else: raise AppError('NOT_FOUND','接口不存在。',404)
                self.respond(result,status)
            except AppError as error:
                self.respond({'error':error.as_dict()},error.status)
            except (ValueError,TypeError,KeyError,OverflowError):
                self.respond({'error':{'code':'INVALID_INPUT','message':'输入格式不正确或缺少必要字段。','retryable':False}},400)
            except (BrokenPipeError,ConnectionResetError):
                pass
            except Exception:
                traceback.print_exc()
                self.respond({'error':{'code':'INTERNAL_ERROR','message':'本地服务内部错误，数据与历史版本已保留。','retryable':True}},500)
    return Handler
