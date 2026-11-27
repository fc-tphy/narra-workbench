"""Logical chapter slots and non-destructive grouping of legacy candidate drafts."""
from .logic import require,digest


def revision_scope(chapter):
    return {'operation':'revise_existing_chapter' if chapter.get('text','').strip() else 'fill_empty_chapter','chapter_id':chapter.get('chapter_id'),'chapter_seq':chapter.get('seq'),'title':chapter.get('title'),'source_hash':digest(chapter.get('text','')),'world_start':chapter.get('world_start'),'world_end':chapter.get('world_end'),'scenes':[{k:s.get(k) for k in ('title','purpose','setting')} for s in chapter.get('scenes',[])]}


def assert_revision_scope(chapter,output):
    if not chapter.get('text','').strip():return
    same_title=str(output.get('title','')).strip()==str(chapter.get('title','')).strip()
    same_id='chapter_id' not in output or output['chapter_id']==chapter.get('chapter_id')
    same_seq='seq' not in output or output['seq']==chapter.get('seq')
    require(same_title and same_id and same_seq,'REWRITE_SCOPE_MISMATCH','重写结果改变了当前章的标题或章号，已保留原稿和模型返回结果。请按本章原有情节重新修订。',409,details={'chapter_id':chapter.get('chapter_id'),'chapter_seq':chapter.get('seq'),'expected_title':chapter.get('title'),'returned_title':output.get('title')})


def draft_layout(state, drafts):
    formal={c['id']:c for c in state['chapters']}
    plans={(c.get('volume_id'),c.get('plan_id')):c for c in state['chapters'] if c.get('plan_id')}
    groups={}
    for draft in drafts:
        anchor=formal.get(draft.get('chapter_id')) or (plans.get((draft.get('volume_id'),draft.get('plan_id'))) if draft.get('plan_id') else None)
        key='chapter:'+anchor['id'] if anchor else 'plan:'+str(draft.get('volume_id'))+':'+draft['plan_id'] if draft.get('plan_id') else 'chapter:'+draft['chapter_id']
        groups.setdefault(key,{'anchor':anchor,'drafts':[]})['drafts'].append(draft)
    used={c['seq'] for c in state['chapters']};result={}
    ordered=sorted(groups.items(),key=lambda pair:(min(d.get('seq') or 1 for d in pair[1]['drafts']),min(d.get('created_at','') for d in pair[1]['drafts']),pair[0]))
    for key,group in ordered:
        candidates=sorted(group['drafts'],key=lambda d:(d.get('created_at',''),d['id']))
        anchor=group['anchor']
        seq=anchor['seq'] if anchor else min(d.get('seq') or 1 for d in candidates)
        if not anchor and seq in used:seq=max(used or {0})+1
        used.add(seq)
        preferred=max(candidates,key=lambda d:(bool(d.get('is_processing')),bool(d.get('text','').strip()),d.get('updated_at',''),d['id']))
        for index,d in enumerate(candidates,1):
            result[d['id']]={'seq':seq,'chapter_group_id':key,'draft_variant_index':index,'draft_variant_count':len(candidates),'preferred_draft_id':preferred['id'],'formal_chapter_id':anchor['id'] if anchor else None}
    return result


def next_draft_seq(state, drafts):
    layout=draft_layout(state,drafts)
    return max([c['seq'] for c in state['chapters']]+[v['seq'] for v in layout.values()]+[0])+1
