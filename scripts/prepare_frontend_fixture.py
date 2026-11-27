#!/usr/bin/env python3
"""Build an isolated demo fixture for pure JS rendering checks."""
import json
import sys
import tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.dont_write_bytecode=True
sys.path.insert(0,str(ROOT))
from novel_app.store import Store
from novel_app.provider import Provider
from novel_app.jobs import Worker

def main():
    out=ROOT/'.cache'/'qa'
    out.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='frontend-',dir=out) as temp:
        store=Store(temp)
        p=store.create_project({},demo=True)
        pid,bid=p['project_id'],p['branch_id']
        provider=Provider(temp)
        worker=Worker(store,provider)
        worker.create_run(pid,bid,{'idempotency_key':'fixture','expected_head':p['head'],'plan_id':'plan_next','engine':'demo','mode':'collaborative','max_chapters':1})
        worker.tick()
        snapshot=store.snapshot(pid,bid)
        fixture={'snapshot':snapshot,'projects':{'projects':store.projects()},'provider':provider.public(),'revisions':{c['revision_id']:store.revision(pid,bid,c['revision_id']) for c in snapshot['state']['chapters']},'drafts':{d['id']:store.draft(pid,bid,d['id']) for d in snapshot['drafts']},'history':{'commits':store.history(pid,bid)},'runs':{'runs':worker.list_runs(pid,bid)}}
        path=out/'frontend-fixture.json'
        path.write_text(json.dumps(fixture,ensure_ascii=False),encoding='utf-8')
    print('已生成隔离的前端演示夹具：'+str(path))

if __name__=='__main__':main()
