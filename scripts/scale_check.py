#!/usr/bin/env python3
"""Synthetic persistence/retrieval validation, never a literary generation result."""
import json
import sys
import tempfile
import time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.dont_write_bytecode=True
sys.path.insert(0,str(ROOT))
from novel_app.store import Store
from novel_app.logic import count_chars


def main():
    directory=ROOT/'.cache'/'qa'
    directory.mkdir(parents=True,exist_ok=True)
    report={'kind':'synthetic-storage-retrieval','chapters':1200,'chapter_chars':2600,'model_calls':0,'literary_quality_evaluated':False}
    with tempfile.TemporaryDirectory(prefix='scale-',dir=directory) as tmp:
        store=Store(tmp)
        p=store.create_project({'title':'合成规模验收','volume_count':12,'target_chars':3120000})
        pid,bid,head=p['project_id'],p['branch_id'],p['head']
        marker='旧约：在白露前归还那枚青铜钥匙。'
        filler='山路延伸到雾中，远处的人收起行囊，沿着河岸继续向前。'
        bodies=[]
        for n in range(1,1201):
            prefix=marker if n==12 else '此为合成容量测试材料。'
            body=(prefix+filler*110)[:2600]
            assert count_chars(body)==2600
            bodies.append('第%s章 合成样本%s\n\n%s'%(n,n,body))
        start=time.perf_counter()
        store.import_text(pid,bid,head,'\n\n'.join(bodies))
        report['import_seconds']=round(time.perf_counter()-start,3)
        snapshot=store.snapshot(pid,bid)
        assert snapshot['counts']['chars']==3120000 and snapshot['counts']['chapters']==1200
        target=snapshot['state']['chapters'][11]
        revision=store.revision(pid,bid,target['revision_id'])
        para=revision['paragraphs'][0]
        store.mutate(pid,bid,snapshot['branch']['head'],'fact',{'kind':'world','text':marker,'known_by':[],'world_day':0,'source':{'type':'text','revision_id':revision['revision_id'],'paragraph_id':para['id'],'quote':marker,'source_hash':para['source_hash']}})
        start=time.perf_counter()
        found=store.search(pid,bid,'青铜钥匙')
        report['retrieval_seconds']=round(time.perf_counter()-start,3)
        assert any(r.get('source',{}).get('revision_id')==revision['revision_id'] for r in found['results'])
        report['correct_evidence_in_top_40']=True
        start=time.perf_counter()
        exported=store.export(pid,bid)
        report['export_seconds']=round(time.perf_counter()-start,3)
        report['package_bytes']=Path(exported['path']).stat().st_size
        package=json.loads(Path(exported['path']).read_text(encoding='utf-8'))
        start=time.perf_counter()
        result=store.import_package(package)
        report['restore_seconds']=round(time.perf_counter()-start,3)
        restored=store.snapshot(result['project_id'],result['branch_id'])
        original=store.snapshot(pid,bid)
        assert [c['source_hash'] for c in original['state']['chapters']]==[c['source_hash'] for c in restored['state']['chapters']]
        assert restored['counts']['chars']==3120000 and restored['counts']['chapters']==1200
        assert len(restored['state']['facts'])==1
        report['all_1200_text_hashes_match']=True
        report['stable_chapter_ids_match']=[c['id'] for c in original['state']['chapters']]==[c['id'] for c in restored['state']['chapters']]
        report['result']='pass'
    output=directory/'scale-report.json'
    output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
