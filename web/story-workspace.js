// Unified story planning, world editing, whole-project lifecycle, and book discovery.
export function createStoryUI({G, $, h, num, btn, tag, field, selectField, openModal, closeModal, api, toast, scope, sameScope, S, head, refresh, renderShell, saveEditor, switchProject, updateURL, renderCharacters, updateSamples, taskBudgetHTML}) {
const WORLD = {overview:'世界观',era:'时代与背景',geography:'地理与疆域',history:'历史脉络',society:'社会与制度',power_system:'力量体系与代价',factions:'势力及其关系',daily_life:'生活、经济与风俗'};
let books=[], bookOwner=null, progressTimer=null;
let activityTimer=null, activityEpoch=0, detailRequest=0;
const taskNames={running:'正在规划',paused:'已暂停',completed:'待保存',applied:'已保存',cancelled:'已取消'};
const stageCount=job=>job.stage_count??job.stages?.length??0;
function rememberJobs(owner,jobs){G.storyJobs=jobs;G.storyJobsOwner=owner;}
function taskCards(jobs, {detail=false}={}) {
    return jobs.map(job=>`<article class="story-task"><div class="spread"><strong>${h(job.progress||'一键规划')}</strong>${tag(taskNames[job.status]||h(job.status),job.status==='paused'?'orange':'')}</div><p>完成 ${num(job.step)} / ${num(stageCount(job))} 个阶段 · ${num(job.counts?.volumes)} 卷 / ${num(job.counts?.units)} 个剧情单元${job.counts?.plans?` · 保留 ${num(job.counts.plans)} 项已有章节计划`:""}</p><progress aria-label="规划完成阶段" max="${stageCount(job)||1}" value="${job.step||0}"></progress>${taskBudgetHTML?.({kind:'story',id:job.id,budget:job.budget_info})||''}${job.error?`<p class="notice orange">${h(job.error.message)}</p>`:''}<div class="row wrap mt">${detail?'':btn('任务详情','story-details','',`data-id="${h(job.id)}"`)}${job.has_result||job.result?btn('查看已完成内容','story-result','',`data-id="${h(job.id)}"`):''}${job.can_reduce_scope?btn('改为总纲规划','story-outline','',`data-id="${h(job.id)}"`):''}${job.status==='paused'?btn('继续规划','story-resume','primary',`data-id="${h(job.id)}"`):''}${job.status==='completed'?btn('保存规划','story-apply','primary',`data-id="${h(job.id)}"`):''}${['running','paused','completed'].includes(job.status)?btn('取消任务','story-cancel','',`data-id="${h(job.id)}"`):''}</div></article>`).join('')||'<p class="subtle">还没有一键规划任务。开始规划后，记录会一直保存在这里。</p>';
}
function activityPlaceholder(){return '<div id="story-activity" class="card story-activity" hidden aria-live="polite"></div>';}
function stopActivity(){clearTimeout(activityTimer);activityEpoch++;}
function renderTaskPage(el) {
    el.innerHTML=`<div class="page-heading"><div><div class="eyebrow">STORY PLANNING TASKS</div><h1>一键规划任务</h1><p>查看生成进度、已完成内容，或从暂停处继续。</p></div><div class="row wrap">${btn('刷新任务','story-refresh')}${btn('新建一键规划','story-planner','primary')}</div></div><p class="source-line">关闭弹窗或刷新网页后，任务记录仍保存在这里。关闭窗口不会取消正在进行的规划。</p><div id="story-task-list" class="card card-pad mt">正在读取规划任务…</div>`;
}
function startActivity() {
    stopActivity();
    const owner=scope(),page=G.page,epoch=activityEpoch;
    if(!G.snap||!['overview','planner','characters','writer','story_tasks'].includes(page))return;
    const node=$(page==='story_tasks'?'#story-task-list':'#story-activity');
    if(!node)return;
    const current=()=>sameScope(owner)&&G.page===page&&epoch===activityEpoch;
    const update=async()=>{
        if(!current())return;
        try {
            const data=await api('story-planning',null,{...owner,compact:1});
            if(!current())return;
            rememberJobs(owner,data.jobs);
            let html;
            if(page==='story_tasks')html=taskCards(data.jobs);
            else {
                const job=data.jobs.find(j=>['running','paused','completed'].includes(j.status))||data.jobs[0];
                node.hidden=!job;
                html=job?`<div class="spread"><div><strong>AI 一键规划 · ${taskNames[job.status]||h(job.status)}</strong><p>${h(job.progress||'正在准备')} · ${num(job.step)} / ${num(stageCount(job))} 个阶段</p></div>${btn('任务与用量','nav','primary','data-page="tasks"')}</div>${job.error?`<p class="story-activity-error">${h(job.error.message)}</p>`:''}`:'';
            }
            if(node.innerHTML!==html)node.innerHTML=html;
            if(!G.dirty&&data.jobs.some(j=>j.status==='applied'&&j.base_head===head()&&j.applied_head!==head())) {
                await refresh();if(current())renderShell();return;
            }
        } catch(e) {
            if(!current())return;
            node.hidden=false;
            const html=`<p>${h(e.message)}</p>${btn('重新读取规划任务','story-refresh','small')}`;
            if(node.innerHTML!==html)node.innerHTML=html;
        }
        if(current())activityTimer=setTimeout(update,3000);
    };
    G.storyActivityPromise=update();return G.storyActivityPromise;
}
async function taskDetail(id) {
    const owner=scope(),epoch=G.modalEpoch,page=G.page,request=++detailRequest;
    const job=await api('story-planning',null,{...owner,id});
    if(!sameScope(owner)||epoch!==G.modalEpoch||page!==G.page||request!==detailRequest)return null;
    const others=G.storyJobsOwner&&sameScope(G.storyJobsOwner)?(G.storyJobs||[]).filter(j=>j.id!==job.id):[];
    rememberJobs(owner,[job,...others]);
    return job;
}
async function showDetails(id) {
    const job=await taskDetail(id);if(!job)return;
    openModal('一键规划任务详情',taskCards([job],{detail:true})+`<details class="mt" open><summary>阶段与结果</summary>${job.stages.map((s,i)=>`<p>${i<job.step?'✓':'○'} ${h(s.label)}</p>${job.summaries[i]?`<p class="subtle">${h(job.summaries[i])}</p>`:''}`).join('')}</details>`,null,null,true);
}
const atlas=()=>S().world_map||{summary:'',locations:[],routes:[]};
const copy=value=>JSON.parse(JSON.stringify(value));
const asText=value=>typeof value==='object'?JSON.stringify(value):String(value??'');

function mapHTML(map) {
    const locations=map.locations||[], routes=map.routes||[];
    const point=p=>({x:30+Number(p.x)*7.4,y:30+Number(p.y)*4.4});
    return locations.length ? `<svg class="world-atlas" viewBox="0 0 800 500" role="img" aria-label="全书地点与路线总图"><text x="760" y="28" class="map-label">北 ↑</text>${routes.map(r=>{const a=locations.find(p=>p.id===r.from_id), b=locations.find(p=>p.id===r.to_id);if(!a||!b)return '';const x=point(a),y=point(b);return `<g><title>${h(r.label)} · ${h(r.travel)}</title><line x1="${x.x}" y1="${x.y}" x2="${y.x}" y2="${y.y}" class="map-route"/><text x="${(x.x+y.x)/2}" y="${(x.y+y.y)/2-7}" text-anchor="middle" class="map-route-label">${h(r.label)}</text></g>`;}).join('')}${locations.map(p=>{const v=point(p);return `<g><circle cx="${v.x}" cy="${v.y}" r="8" class="map-point"/><text x="${v.x}" y="${v.y+26}" text-anchor="middle" class="map-label">${h(p.name)}</text></g>`;}).join('')}</svg>` : '<p class="subtle">添加故事发生的地点，或用一键规划生成总地图。</p>';
}
function worldHTML() {
    const s=S(), bible=s.world_bible||{}, map=atlas(), status=s.world_status||{}, entities=status.entities||[];
    return `<section class="card card-pad mt"><div class="spread wrap"><h2>世界观</h2>${btn('编辑世界观','world-edit')}</div><p class="source-line">与人物、全书规划和各章写作共同使用 · 规划版本 ${s.plan_version}</p><div class="world-fields">${Object.entries(WORLD).map(([key,label])=>`<div><h3>${label}</h3><p>${h(bible[key]||'尚未填写')}</p></div>`).join('')}</div></section><section class="card card-pad mt"><div class="spread wrap"><h2>全书地图</h2><div class="row wrap">${btn('地图说明','world-map-note')}${btn('添加地点','world-location')}${btn('添加路线','world-route')}</div></div><p>${h(map.summary||'用地点和路线把人物行动与各卷剧情串起来。')}</p>${mapHTML(map)}<p class="source-line">地图为可编辑的示意图，具体行程使用路线记录。</p><div class="world-location-list">${(map.locations||[]).map(p=>`<article><div class="spread"><strong>${h(p.name)}</strong>${btn('编辑','world-location','small',`data-id="${h(p.id)}"`)}</div><p>${h(p.description)}</p></article>`).join('')}</div>${(map.routes||[]).map(r=>`<div class="spread world-route-row"><span>${h(map.locations.find(p=>p.id===r.from_id)?.name)} → ${h(map.locations.find(p=>p.id===r.to_id)?.name)} · ${h(r.label)}<small>${h(r.travel)}</small></span>${btn('编辑路线','world-route','small',`data-id="${h(r.id)}"`)}</div>`).join('')}</section><section class="card card-pad mt"><h2>正文同步的人物与世界变化</h2><p class="source-line">已读取当前分支 ${status.chapter_count??s.chapters.length} 章正文 · 世界第 ${status.world_day??s.world_day} 天。保存、修订或删除正文后自动重算；下一章规划与写作读取同一份资料。</p>${entities.length?`<div class="world-fields">${entities.map(e=>`<article><h3>${h(e.name)}</h3>${Object.entries(e.fields||{}).map(([k,v])=>`<details><summary>${h(({location:'位置',injury:'伤势',goal:'当前目标',long_goal:'长期目标',observed_arc:'成长变化'})[k]||k)}：${h(asText(v.value))}</summary><p>${h(v.text)}</p>${v.chapter_seq?`<small>第 ${v.chapter_seq} 章</small>`:''}<blockquote>${h(v.source?.quote||v.source?.note||'作者设定')}</blockquote></details>`).join('')}</article>`).join('')}</div>`:'<p>已保存章节中有原文依据的状态变化会显示在这里。</p>'}</section>`;
}
function renderWorld(el) { renderCharacters(el); el.innerHTML+=worldHTML(); }
async function saveWorld(owner, expected, changes) {
    await api('mutate',{...owner,expected_head:expected,op:'world',data:changes});
    if(sameScope(owner)){await refresh();renderShell();}
}
function editWorld() {
    const owner=scope(), expected=head(), bible=copy(S().world_bible||{});
    openModal('世界观',`<div class="form-grid">${Object.entries(WORLD).map(([k,label])=>field(label,k,bible[k]||'',{area:true,full:true})).join('')}</div>`,async f=>saveWorld(owner,expected,{world_bible:Object.fromEntries(f)}),'保存世界观',true);
}
function mapNote() {
    const owner=scope(), expected=head(), map=copy(atlas());
    openModal('全书地图说明',field('地理总览','summary',map.summary,{area:true,full:true}),async f=>{map.summary=f.get('summary');await saveWorld(owner,expected,{world_map:map});});
}
function editLocation(id) {
    const owner=scope(), expected=head(), map=copy(atlas()), row=map.locations.find(p=>p.id===id)||{id:'place_'+crypto.randomUUID().replaceAll('-',''),name:'',description:'',x:50,y:50};
    openModal(id?'编辑地点':'添加地点',`<div class="form-grid">${field('地点名称','name',row.name,{required:true,full:true})}${field('环境、势力与剧情作用','description',row.description,{area:true,full:true})}${field('东西位置（0 西—100 东）','x',row.x,{type:'number',min:0,max:100})}${field('南北位置（0 北—100 南）','y',row.y,{type:'number',min:0,max:100})}</div>${id?btn('删除此地点及相连路线','world-location-delete','danger-ghost',`data-id="${h(id)}"`):''}`,async f=>{Object.assign(row,Object.fromEntries(f),{x:Number(f.get('x')),y:Number(f.get('y'))});if(!id)map.locations.push(row);await saveWorld(owner,expected,{world_map:map});});
}
function editRoute(id) {
    const owner=scope(), expected=head(), map=copy(atlas());
    if(map.locations.length<2)throw new Error('请先添加至少两个地点。');
    const row=map.routes.find(p=>p.id===id)||{id:'route_'+crypto.randomUUID().replaceAll('-',''),from_id:map.locations[0].id,to_id:map.locations[1].id,label:'',travel:''};
    const opts=selected=>map.locations.map(p=>`<option value="${h(p.id)}" ${p.id===selected?'selected':''}>${h(p.name)}</option>`).join('');
    openModal(id?'编辑路线':'添加路线',`<div class="form-grid"><label>起点<select name="from_id">${opts(row.from_id)}</select></label><label>终点<select name="to_id">${opts(row.to_id)}</select></label>${field('路线与通行方式','label',row.label,{full:true,required:true})}${field('距离、耗时和限制','travel',row.travel,{area:true,full:true})}</div>${id?btn('删除路线','world-route-delete','danger-ghost',`data-id="${h(id)}"`):''}`,async f=>{Object.assign(row,Object.fromEntries(f));if(!id)map.routes.push(row);await saveWorld(owner,expected,{world_map:map});});
}
async function deleteMapItem(id,kind) {
    const owner=scope(), expected=head(), map=copy(atlas());
    if(kind==='location'){map.locations=map.locations.filter(p=>p.id!==id);map.routes=map.routes.filter(r=>r.from_id!==id&&r.to_id!==id);}
    else map.routes=map.routes.filter(r=>r.id!==id);
    await saveWorld(owner,expected,{world_map:map});closeModal();
}
function planner() {
    const owner=scope(), expected=head();
    openModal('AI 一键规划整部作品',`<p>规划世界观、地图、必要人物、全书主线、各卷走向与粗略章段。章段按一段连续章节安排主要故事、转折、结果与张弛；单章细纲留到实际写作前生成。</p><div class="form-grid">${field('本次总预算','budget',1,{type:'number',min:0.000001,required:true})}${field('至少补足多少处地点','location_count',Math.max(6,atlas().locations.length),{type:'number',min:2})}${field('补充规划要求','notes','',{area:true,full:true})}</div><label class="checkbox-row mt"><input type="checkbox" name="replace_planning">重做已有的全书、分卷和章段规划</label><label class="checkbox-row mt"><input type="checkbox" name="restart_from_beginning">从开篇重做：旧正文保留，新规划不沿用旧章结果</label><label class="checkbox-row mt"><input type="checkbox" name="auto_apply" checked>完成后保存到当前作品</label><p class="source-line">预算累计所有阶段。中断可继续，保留正文和锁定事件；勾选重做后替换已有规划；生成期间若作品更新，结果先保留供检查。</p><p>人物随剧情需要逐步增加，不设人数指标。开篇只确定当前必要的核心人物，后续各卷和章节按需安排新人物登场。</p><div id="story-estimate"></div>${btn('预览本次范围','story-preview')}${btn('查看已有规划任务','story-progress')}`,async f=>{
        const result=await api('story-planning',{...owner,expected_head:expected,...planningInput(f),idempotency_key:crypto.randomUUID()});
        if(sameScope(owner))await showProgress(result.id);return false;
    },'开始一键规划',true);
    $('#modal').dataset.storyHead=expected;
}
function segmentPlanner(id) {
    const owner=scope(),expected=head(),volume=S().volumes.find(v=>v.id===id);
    if(!volume)return;
    const written=S().chapters.filter(c=>c.volume_id===id).length;
    const count=volume.chapter_count_estimate||Math.max(written,Math.ceil(volume.target_chars/Math.max(1,S().contract.chapter_target||2600)));
    openModal('AI 安排章段 · '+volume.title,`<p>根据本卷大纲、已有剧情单元和记忆，安排若干连续章段。每段包含主要故事、转折、阶段结果与张弛；生成后先预览，再决定保存。</p><div class="form-grid">${field('本卷预计章数','chapter_count',count,{type:'number',min:Math.max(1,written),required:true})}${field('本次预算','budget',1,{type:'number',min:0.000001,required:true})}${field('补充要求','notes','',{area:true,full:true,placeholder:'希望哪些阶段展开，哪些内容概述，何时兑现成长与伏笔…'})}</div><p class="source-line">章号从本卷第 1 章开始。采用后更新本卷章段安排，保留现有正文和单章细纲。任务可在「任务与用量」找回。</p>`,async f=>{
        if(!sameScope(owner))return;
        const count=Number(f.get('chapter_count'));
        if(!Number.isSafeInteger(count)||count<Math.max(1,written))throw new Error('预计章数需为正整数，并覆盖已写章节。');
        await api('story-planning',{...owner,expected_head:expected,scope:'volume_segments',volume_id:id,chapter_count:count,budget:Number(f.get('budget')),notes:f.get('notes')||'',auto_apply:false,idempotency_key:crypto.randomUUID()});
        if(sameScope(owner))await showProgress();return false;
    },'生成章段预览',true);
}
function planningInput(f) {return {planning_depth:'outline',replace_planning:f.has('replace_planning')||f.has('restart_from_beginning'),restart_from_beginning:f.has('restart_from_beginning'),location_count:Number(f.get('location_count')||6),budget:Number(f.get('budget')),notes:f.get('notes')||'',auto_apply:f.has('auto_apply')};}
async function preview() {
    const owner=scope(), epoch=G.modalEpoch, form=$('#modal-form'), values=planningInput(new FormData(form));
    const data=await api('story-planning/preview',{...owner,expected_head:$('#modal').dataset.storyHead,...values});
    if(!sameScope(owner)||epoch!==G.modalEpoch)return;
    $('#story-estimate').innerHTML=`<p>本次 ${data.stages.length} 个阶段：${data.counts.volumes} 卷，已有 ${data.counts.units} 个剧情单元；随后按本卷故事分配章段，联动人物与世界设定。已有 ${data.counts.plans} 项章节计划保留，本次不逐章展开。</p>`;
}
async function showProgress() {
    const owner=scope();
    openModal('一键规划进度','<p>关闭窗口后，可从「任务与用量」找回。正在进行的规划会在后台继续。</p><div id="story-progress-list">正在读取…</div>',null,null,true);
    const epoch=G.modalEpoch;
    const update=async()=>{
        clearTimeout(progressTimer);
        const data=await api('story-planning',null,{...owner,compact:1});
        if(!sameScope(owner)||epoch!==G.modalEpoch||!$('#modal').open)return;
        rememberJobs(owner,data.jobs);
        const html=taskCards(data.jobs);
        if($('#story-progress-list').innerHTML!==html)$('#story-progress-list').innerHTML=html;
        if(!G.dirty&&data.jobs.some(j=>j.status==='applied'&&j.base_head===head()&&j.applied_head!==head())){await refresh();if(sameScope(owner))renderShell();}
        if(data.jobs.some(j=>j.status==='running'))progressTimer=setTimeout(()=>update().catch(e=>toast(e.message,true)),2000);
    };
    await update();
}
function resume(id) {
    const job=G.storyJobs?.find(j=>j.id===id),owner=scope();
    if(!job||!G.storyJobsOwner||!sameScope(G.storyJobsOwner))return;
    openModal('继续一键规划',field('累计预算上限','budget',job.budget,{type:'number',min:0.000001}),async f=>{await api('story-planning/control',{...owner,id,action:'resume',budget:Number(f.get('budget'))});if(sameScope(owner))await showProgress();return false;},'继续');
}
async function showResult(id) {
    const job=await taskDetail(id),r=job?.result;if(!r)return;
    const section=(object,labels)=>Object.entries(labels).filter(([key])=>object?.[key]).map(([key,label])=>`<p><strong>${label}</strong><br>${h(object[key])}</p>`).join('');
    const book=section(r.book,{story_outline:'全书主线',ending:'全书收束'});
    const world=section(r.world_bible,WORLD)+mapHTML(r.world_map||{locations:[],routes:[]});
    const people=(r.characters||[]).map(c=>`<details><summary>${h(c.name)} · ${h(c.role)}</summary>${section(c,{goal:'当前目标',long_goal:'长期追求',belief:'信念',location:'位置',injury:'身体状况',boundary:'底线',voice:'声音',planned_arc:'人物弧光'})}</details>`).join('');
    const segmentsOnly=job.config?.scope==='volume_segments';
    const volumes=(r.volumes||[]).filter(v=>!segmentsOnly||v.id===job.config.volume_id).map(v=>`<details class="story-task" open><summary>第 ${v.seq} 卷 · ${h(v.title)}</summary>${section(v,{summary:'本卷主线',opening:'开局',turning_point:'转折',character_arc:'人物变化',ending:'结局',handoff:'下卷承接'})}${(r.units||[]).filter(u=>u.volume_id===v.id).map(u=>`<h4>${u.range_scope==='volume'?'本卷第 '+h(u.chapter_start)+'—'+h(u.chapter_end)+' 章 · ':''}${h(u.title)}</h4>${section(u,{goal:'主要故事',turning_point:'关键转折',end_state:'阶段结果',pacing:'张弛与余波',growth_plan:'成长变化',time_span:'时期跨度',handoff:'后续衔接'})}`).join('')}${segmentsOnly?'':(r.plans||[]).filter(p=>p.volume_id===v.id).map(p=>`<details><summary>${h(p.title||'未命名章节')}</summary>${section(p,{bridge_from:'承接',goal:'目标',turning_point:'转折',result:'结果',next_hook:'下一章',pacing:'节奏职责',tension_curve:'强弱变化',release:'缓冲',payoff:'兑现',next_rhythm:'前后节奏',scene_lines:'场景安排'})}</details>`).join('')}</details>`).join('');
    openModal(segmentsOnly?'章段安排预览':'一键规划内容',`<div class="story-result"><h2>${h(r.book?.title)}</h2>${segmentsOnly?'':book+'<h3>世界与地图</h3>'+world+'<h3>人物</h3>'+people}<h3>分卷与章段安排</h3>${volumes}${job.status==='completed'?btn('保存这份规划','story-apply','primary',`data-id="${h(job.id)}"`):''}</div>`,null,null,true);
}
function deleteProject(id) {
    const project=G.projects.find(p=>p.id===id);if(!project)return;
    openModal('删除整部作品',`<p>将《${h(project.title)}》及其所有分支、章节、人物、世界设定、规划和样本移到作品回收站，进行中的任务会停止。可以从回收站恢复。</p>${field('输入完整作品名确认','title','',{required:true,full:true})}`,async f=>{
        if(f.get('title')!==project.title)throw new Error('作品名称不一致。');
        if(G.project===id)await saveEditor();
        await api('projects/delete',{project_id:id,title:f.get('title')});
        G.projects=(await api('projects')).projects;
        if(G.project===id){G.editor=null;G.dirty=false;G.snap=null;G.project=null;G.branch=null;G.page='overview';if(G.projects.length)await switchProject(G.projects[0].id);else{updateURL();renderShell();}}
        toast('作品已移到回收站。');
    },'删除作品');
}
async function trash() {
    const data=await api('projects/trash');
    openModal('作品回收站',data.projects.map(p=>`<div class="spread story-task"><span>${h(p.title)}</span>${btn('恢复作品','project-restore','',`data-id="${h(p.project_id)}"`)}</div>`).join('')||'<p>没有已删除的作品。</p>',null,null);
}
function bookSearch() {
    bookOwner=scope();books=[];
    openModal('按书名或链接导入小说',`<div class="form-grid">${field('书名','book_title','',{full:true})}<label>搜索范围<select name="book_scope"><option value="web">网络小说网页</option><option value="all">网文与公开书库</option><option value="catalog">维基文库 / Gutenberg</option></select></label></div><p>按书名寻找来源，或粘贴已找到的目录、TXT／EPUB 链接。识别目录后可选择章节范围下载学习。</p>${btn('搜索书名','book-search','primary')}<hr class="mt">${field('目录或文件链接','book_url','',{full:true,type:'url'})}${field('最多读取多少页目录','catalog_pages',20,{type:'number',min:1})}${btn('识别链接','book-link')}<div id="book-results" class="mt" aria-live="polite"></div>`,null,null,true);
}
let bookRequest=0;
async function search() {
    const owner=bookOwner, epoch=G.modalEpoch, request=++bookRequest, title=$('[name="book_title"]',$('#modal'))?.value;
    $('#book-results').textContent='正在搜索小说来源…';
    try {
        const data=await api('books/search',null,{...owner,title,scope:$('[name="book_scope"]',$('#modal'))?.value||'web'});
        if(!sameScope(owner)||epoch!==G.modalEpoch||request!==bookRequest)return;
        books=data.results;
        $('#book-results').innerHTML=books.map((b,i)=>`<article class="story-task"><div class="spread"><h3>${h(b.title)}</h3>${btn(b.source==='web'?'检查目录':'下载并学习','book-import','small primary',`data-id="${i}"`)}</div><p>${h(b.author)} · ${h(b.source_label)} · ${h(b.language)}</p><a href="${h(b.url)}" target="_blank" rel="noopener noreferrer">查看来源与目录</a></article>`).join('')||'<p>未找到结果。可以直接粘贴目录或文件链接，也可上传本地文本。</p>';
        if(data.warnings?.length)$('#book-results').innerHTML+=`<p>${h(data.warnings.join('；'))}</p>`;
    } catch(e){if(sameScope(owner)&&epoch===G.modalEpoch&&request===bookRequest)$('#book-results').textContent=e.message;}
}
async function inspectLink(url) {
    const owner=bookOwner, epoch=G.modalEpoch, request=++bookRequest;
    const target=url||$('[name="book_url"]',$('#modal'))?.value;
    $('#book-results').textContent='正在读取目录与章节顺序…';
    try {
        const book=await api('books/inspect',{...owner,url:target,catalog_pages:Number($('[name="catalog_pages"]',$('#modal'))?.value||20)});
        if(!sameScope(owner)||epoch!==G.modalEpoch||request!==bookRequest)return;
        importOptions(book,owner);
    }catch(e){if(sameScope(owner)&&epoch===G.modalEpoch&&request===bookRequest)$('#book-results').textContent=e.message;}
}
function importBook(index) {
    const book=books[Number(index)],owner=bookOwner;if(!book||!sameScope(owner))return;
    return book.source==='web'?inspectLink(book.url):importOptions(book,owner);
}
function importOptions(book,owner) {
    const chapters=book.chapters||[], web=book.source==='web';
    openModal('下载与学习 · '+h(book.title),`<p>${h(book.source_label||book.author||'')} <a href="${h(book.url)}" target="_blank" rel="noopener noreferrer">查看原始来源</a></p>${web?field('样本书名','sample_title',book.title,{full:true,required:true}):''}${chapters.length?`<p>目录共 ${num(chapters.length)} 章。按下方顺序下载所选章节，每章完成即保存；全部所选章节下载成功后才开始学习。</p><details><summary>查看识别的章节顺序</summary><div style="max-height:240px;overflow:auto">${chapters.map((c,i)=>`<p>${i+1}. ${h(c.title)}</p>`).join('')}</div></details><div class="form-grid">${field('从目录第几项开始','chapter_start',1,{type:'number',min:1,required:true})}${field('到目录第几项结束','chapter_end',chapters.length,{type:'number',min:1,required:true})}</div><label class="checkbox-row mt"><input type="checkbox" name="reverse">所选目录为倒序，下载时反转顺序</label>`:'<p>导入来源提供的全文，逐段学习并综合语言与叙事方法。</p>'}<div class="form-grid"><label>学习方向<select name="category"><option value="language">语言风格</option><option value="narrative">叙事手法</option><option value="character">人物描写</option></select></label>${field('总预算','budget',1,{type:'number',min:0.000001,required:true})}${field('每段字符数','segment_chars',12000,{type:'number',min:1000,required:true})}</div><label class="checkbox-row mt"><input type="checkbox" name="analyze" checked>下载完成后立即学习</label><label class="checkbox-row mt"><input type="checkbox" name="apply" checked>学习完成后用于当前作品</label>`,async f=>{
        const selected=copy(book);
        if(web)selected.title=f.get('sample_title')||book.title;
        if(chapters.length){
            const start=Number(f.get('chapter_start')),end=Number(f.get('chapter_end'));
            if(!Number.isInteger(start)||!Number.isInteger(end)||start<1||end<start||end>chapters.length)throw new Error('请选择有效的目录起止范围。');
            selected.chapters=chapters.slice(start-1,end);if(f.has('reverse'))selected.chapters.reverse();
        }
        if(!sameScope(owner))return;
        await api('samples/import-book',{...owner,book:selected,category:f.get('category'),budget:Number(f.get('budget')),segment_chars:Number(f.get('segment_chars')),analyze:f.has('analyze'),apply:f.has('apply')});
        if(sameScope(owner)){G.page='styles';G.sampleCategory=null;renderShell();}toast('已开始下载，进度显示在样本卡片。');
    },'开始下载',true);
}
function learningHTML(sample) {
    const p=sample.learning_progress, source=sample.online_source, d=sample.download_progress;
    return `${d?`<p class="source-line">章节下载 ${num(d.completed)} / ${num(d.total)} · ${d.stage==='completed'?'已完成':h(d.current||'准备中')}</p>`:''}${source?.url?`<p class="source-line"><a href="${h(source.url)}" target="_blank" rel="noopener noreferrer">全文来源：${h(source.title||sample.name)}</a></p>`:''}${sample.analysis_mode==='full'?`<p class="source-line">全文学习${p?` · 已读 ${num(p.read_chars)} / ${num(p.total_chars)} 字符 · ${p.completed}/${p.total} 段 · ${({reading:'分段学习',synthesizing:'综合全书方法',completed:'已完成'})[p.stage]||p.stage}`:' · 等待读取全文'}</p>`:''}`;
}
const actions={
    'story-segments':e=>segmentPlanner(e.dataset.id),
    'story-planner':planner,'story-progress':showProgress,'story-preview':preview,'story-resume':e=>resume(e.dataset.id),'story-result':e=>showResult(e.dataset.id),
    'story-details':e=>showDetails(e.dataset.id),'story-refresh':startActivity,
    'story-outline':async e=>{const owner=scope();await api('story-planning/control',{...owner,id:e.dataset.id,action:'outline'});if(sameScope(owner))await showProgress();},
    'story-cancel':async e=>{const owner=scope();await api('story-planning/control',{...owner,id:e.dataset.id,action:'cancel'});if(sameScope(owner))await showProgress();},
    'story-apply':async e=>{const owner=scope();await api('story-planning/apply',{...owner,id:e.dataset.id,expected_head:head()});if(!sameScope(owner))return;await refresh();if(sameScope(owner)){renderShell();await showProgress();}},
    'world-edit':editWorld,'world-map-note':mapNote,'world-location':e=>editLocation(e.dataset.id),'world-route':e=>editRoute(e.dataset.id),
    'world-location-delete':e=>deleteMapItem(e.dataset.id,'location'),'world-route-delete':e=>deleteMapItem(e.dataset.id,'route'),
    'project-delete':e=>deleteProject(e.dataset.id),'project-trash':trash,
    'project-restore':async e=>{await api('projects/restore',{project_id:e.dataset.id});G.projects=(await api('projects')).projects;await switchProject(e.dataset.id);toast('作品已恢复，写作任务保持停止。');},
    'book-find':bookSearch,'book-search':search,'book-link':()=>inspectLink(),'book-import':e=>importBook(e.dataset.id),
    'sample-download-resume':async e=>{const owner=scope();await api('samples/resume-download',{...owner,id:e.dataset.id});if(sameScope(owner))await updateSamples();toast('正在从已保存的章节继续下载。');},
    'sample-download-pause':async e=>{const owner=scope();await api('samples/pause-download',{...owner,id:e.dataset.id});if(sameScope(owner))await updateSamples();toast('下载已暂停，已下载章节保留。');}
};
return {renderWorld,worldHTML,mapHTML,learningHTML,actions,planner,showProgress,renderTaskPage,activityPlaceholder,startActivity,stopActivity};
}
