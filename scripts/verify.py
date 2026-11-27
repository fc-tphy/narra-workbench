#!/usr/bin/env python3
"""Run critical regression + loopback HTTP checks; all artifacts stay in project."""
import hashlib
import json
import sys
import time
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.dont_write_bytecode=True
sys.path.insert(0,str(ROOT))


def main():
    start=time.perf_counter()
    suite=unittest.TestLoader().discover(str(ROOT/'tests'),pattern='test_*.py')
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    files=[ROOT/'app.py',*sorted((ROOT/'novel_app').glob('*.py')),ROOT/'novel_app'/'schema.sql',*sorted((ROOT/'prompts').glob('*.txt')),ROOT/'requirements.txt',*sorted((ROOT/'web').glob('*.js')),ROOT/'web'/'styles.css',ROOT/'web'/'index.html']
    report={'kind':'regression-and-loopback-http','tests':result.testsRun,'failures':len(result.failures),'errors':len(result.errors),'passed':result.wasSuccessful(),'seconds':round(time.perf_counter()-start,3),'real_provider_called':False,'browser_tested':False,'source_sha256':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files}}
    directory=ROOT/'.cache'/'qa'
    directory.mkdir(parents=True,exist_ok=True)
    (directory/'regression-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k!='source_sha256'},ensure_ascii=False,indent=2))
    return 0 if result.wasSuccessful() else 1

if __name__=='__main__':raise SystemExit(main())
