#!/usr/bin/env python3
"""Run from this project: python3 -B app.py"""
import argparse
import os
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parent
sys.dont_write_bytecode=True
os.environ['PYTHONPYCACHEPREFIX']=str(ROOT/'.cache'/'python')
for variable in ('TMPDIR', 'TEMP', 'TMP'):
    os.environ[variable]=str(ROOT/'.cache'/'tmp')
(ROOT/'.cache'/'tmp').mkdir(parents=True,exist_ok=True)

from novel_app.store import Store
from novel_app.provider import Provider
from novel_app.jobs import Worker
from novel_app.ideas import IdeaService
from novel_app.samples import SampleService
from novel_app.plan_completion import PlanningService
from novel_app.story_workspace import StoryWorkspaceService
from novel_app.http import LocalServer, make_handler


def main():
    parser=argparse.ArgumentParser(description='叙事 · 本地长篇创作工作台')
    parser.add_argument('--port',type=int,default=8765)
    demo_options=parser.add_mutually_exclusive_group()
    demo_options.add_argument('--demo',action='store_true',help='空工作区中建立演示作品（默认不建立）')
    demo_options.add_argument('--no-demo',action='store_true',help='从空白工作区开始（兼容旧参数；现在是默认行为）')
    args=parser.parse_args()
    store=Store(ROOT)
    if args.demo: store.seed_if_empty()
    provider=Provider(ROOT)
    worker=Worker(store,provider)
    ideas=IdeaService(store,provider)
    samples=SampleService(store,provider)
    planning=PlanningService(store,provider)
    story=StoryWorkspaceService(store,provider)
    try:
        server=LocalServer(('127.0.0.1',args.port),make_handler(store,worker,provider,args.port,ideas,samples,planning,story))
    except OSError as error:
        print('无法监听本机端口 %s：%s。可使用 --port 8766。'%(args.port,error),file=sys.stderr)
        return 1
    ideas.recover()
    samples.recover()
    planning.recover()
    story.recover()
    worker.start()
    print('\n  叙事 NARRA · 长篇小说创作工作台\n  http://127.0.0.1:%s\n  数据仅保存在：%s\n  按 Ctrl+C 停止服务。\n'%(args.port,ROOT/'.data'),flush=True)
    try:
        server.serve_forever(poll_interval=0.3)
    except KeyboardInterrupt:
        print('\n正在停止；所有已保存草稿和版本均保留。')
    finally:
        ideas.stop.set()
        worker.stop.set()
        worker.wake.set()
        server.server_close()
    return 0

if __name__=='__main__':
    raise SystemExit(main())
