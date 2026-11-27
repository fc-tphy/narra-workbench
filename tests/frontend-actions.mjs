// Execute application handlers and async flows in a DOM/API double, without a browser.
import fs from 'node:fs/promises';
import vm from 'node:vm';
import assert from 'node:assert/strict';

const decode=s=>String(s||'').replace(/&quot;/g,'"').replace(/&#39;/g,"'").replace(/&lt;/g,'<').replace(/&gt;/g,'>').replace(/&amp;/g,'&');
function deferred(){let resolve;const promise=new Promise(r=>resolve=r);return {promise,resolve};}
async function harness(root,sourcePath){
  const fixture=JSON.parse(await fs.readFile(root+'/.cache/qa/frontend-fixture.json','utf8'));
  const nodes=new Map(),lists=new Map(),listeners={},requests=[],routes=new Map(),timers=[];
  let formElements=[];
  class Element{
    constructor(id=''){this.id=id;this._html='';this._text='';this.textWrites=[];this.htmlWrites=0;this.value='';this.name='';this.type='';this.dataset={};this.checked=false;this.disabled=false;this.hidden=false;this.open=false;this.isConnected=true;this.style={};this.elements=[];this.classList={toggle(){},add(){},remove(){}};}
    get textContent(){return this._text;}
    set textContent(value){this._text=String(value);this.textWrites.push(this._text);}
    get innerHTML(){return this._html;}
    set innerHTML(value){this.htmlWrites++;this._html=String(value);if(this.id==='modal')formElements=[];else formElements=formElements.filter(e=>!this.elements.includes(e));this.elements=[];parseHTML(this._html,this);}
    querySelector(s){return select(s);}
    querySelectorAll(s){if(s==='[data-action="ai-idea"]')return this.elements.filter(e=>e.dataset.action==='ai-idea');return lists.get(s)||[];}
    closest(){return this;}
    matches(){return false;}
    append(){}remove(){}focus(){}setSelectionRange(){}scrollIntoView(){}showModal(){this.open=true;}close(){this.open=false;}
  }
  const node=id=>{id=id.replace(/^#/,'');if(!nodes.has(id))nodes.set(id,new Element(id));return nodes.get(id);};
  const select=s=>{if(s.startsWith('#'))return node(s);return (lists.get(s)||[])[0]||null;};
  function parseHTML(html,parent){
    const pattern=/<(input|textarea|button|select|form|div)\b([^>]*)>/g;let m,activeForm=null,formEnd=-1;
    while((m=pattern.exec(html))){
      if(m.index>formEnd)activeForm=null;
      const attrs={};for(const a of m[2].matchAll(/([\w-]+)(?:="([^"]*)")?/g))attrs[a[1]]=decode(a[2]??'');
      const e=attrs.id?node(attrs.id):new Element();e.name=attrs.name||'';e.type=attrs.type||'';if('value'in attrs)e.value=attrs.value;
      e.checked=/\bchecked\b/.test(m[2]);e.disabled=/\bdisabled\b/.test(m[2]);
      for(const [k,v]of Object.entries(attrs))if(k.startsWith('data-'))e.dataset[k.slice(5).replace(/-([a-z])/g,(_,c)=>c.toUpperCase())]=v;
      if(m[1]==='textarea')e.value=decode(html.slice(pattern.lastIndex,html.indexOf('</textarea>',pattern.lastIndex)));
      if(m[1]==='select'){const content=html.slice(pattern.lastIndex,html.indexOf('</select>',pattern.lastIndex));const opts=[...content.matchAll(/<option([^>]*)value="([^"]*)"([^>]*)>/g)];const picked=opts.find(x=>(x[1]+x[3]).includes('selected'))||opts[0];if(picked)e.value=decode(picked[2]);}
      if(e.name&&['modal','idea-preview','writing-initial-draft'].includes(parent.id))formElements.push(e);
      if(m[1]==='form'){activeForm=e;e.elements=[];formEnd=html.indexOf('</form>',pattern.lastIndex);}
      else if(activeForm&&e.name)activeForm.elements.push(e);
      parent.elements.push(e);
    }
  }
  class FD{
    constructor(form){this.entries=[];const inputs=form&&form.id!=='modal-form'?form.elements:formElements;for(const e of inputs){if(e.disabled||((e.type==='checkbox'||e.type==='radio')&&!e.checked))continue;this.entries.push([e.name,e.type==='checkbox'?(e.value||'on'):e.value]);}}
    [Symbol.iterator](){return this.entries[Symbol.iterator]();}get(k){return this.entries.find(x=>x[0]===k)?.[1]??null;}getAll(k){return this.entries.filter(x=>x[0]===k).map(x=>x[1]);}has(k){return this.entries.some(x=>x[0]===k);}
  }
  const document={querySelector:select,querySelectorAll:s=>lists.get(s)||[],body:new Element(),createElement:()=>new Element(),addEventListener:(type,fn)=>listeners[type]=fn};
  const location={href:'http://127.0.0.1:8765/',origin:'http://127.0.0.1:8765',hash:''};
  const sandbox={document,location,URL,console,structuredClone,crypto:globalThis.crypto,FormData:FD,setTimeout:(fn,ms)=>{timers.push({fn,ms});return timers.length;},clearTimeout(){},history:{replaceState(_a,_b,u){location.href=String(u);location.hash=new URL(u).hash;}},window:{addEventListener(){},scrollTo(){}}};
  const jobs=new Map();let nextIdea=0;
  sandbox.fetch=async(input,options={})=>{
    const url=new URL(input),method=options.method||'GET',body=options.body?JSON.parse(options.body):null;requests.push({path:url.pathname,method,body,query:Object.fromEntries(url.searchParams)});
    const route=routes.get(method+' '+url.pathname);let value;
    if(route)value=await route({url,body});
    else switch(url.pathname){
      case '/api/projects':value=fixture.projects;break;
      case '/api/provider':value={...fixture.provider,tasks:undefined,profiles:undefined,configured:true,max_output_tokens:30000};break;
      case '/api/state':value=fixture.snapshot;break;
      case '/api/history':value=fixture.history;break;
      case '/api/runs':value=fixture.runs;break;
      case '/api/tasks':value={tasks:[],totals:{}};break;
      case '/api/runs/activity':value={project_id:url.searchParams.get('project_id'),branch_id:url.searchParams.get('branch_id'),head:fixture.snapshot.branch.head,pending_count:0,runs:[]};break;
      case '/api/planning/completions':value={jobs:[]};break;
      case '/api/story-planning':value={jobs:[]};break;
      case '/api/samples':value={samples:[]};break;
      case '/api/trash':value={items:[]};break;
      case '/api/draft':value=fixture.drafts[url.searchParams.get('id')];break;
      case '/api/draft/save':value={...fixture.drafts[body.id],...body,version:body.version+1};fixture.drafts[body.id]=value;break;
      case '/api/revision':value=fixture.revisions[url.searchParams.get('id')];break;
      case '/api/ideas':
        if(method==='POST'){
          const id='idea-'+(++nextIdea),field=body.field;
          jobs.set(id,{id,field,status:'completed',preferences:body.preferences,output:{[field]:{title:'照夜长生',genre:'修仙 · 宗门悬疑',theme:'有限生命与长生代价的取舍',conflict:'修士为凡人争取灵脉修行资格'}[field]},usage:{input_tokens:120,output_tokens:80},constraints:{generation_fields:[field]}});
          value={id,status:'running',output_tokens_limit:30000};
        }else value=jobs.get(url.searchParams.get('id'));
        break;
      default:throw new Error('Unexpected API '+method+' '+url.pathname);
    }
    return {ok:true,json:async()=>structuredClone(value)};
  };
  const context=vm.createContext(sandbox);
  const modelModule=(await fs.readFile(root+'/web/models.js','utf8')).replace('export function createModelUI','function createModelUI');
  // Separate module scope catches missing dependency injection just as an ES module does.
  sandbox.createModelUI=vm.runInNewContext(modelModule+'\ncreateModelUI', {FormData:FD});
  const storyModule=(await fs.readFile(root+'/web/story-workspace.js','utf8')).replace('export function createStoryUI','function createStoryUI');
  const source=(await fs.readFile(root+'/'+sourcePath,'utf8')).replace("import { createModelUI } from './models.js';",'').replace("import { createStoryUI } from './story-workspace.js';",'');
  sandbox.createStoryUI=vm.runInNewContext(storyModule+'\ncreateStoryUI', {FormData:FD,crypto:sandbox.crypto,setTimeout:sandbox.setTimeout,clearTimeout:sandbox.clearTimeout});
  vm.runInContext(source.replace(/bootstrap\(\);\s*$/,'globalThis.bootPromise=bootstrap();'),context);await context.bootPromise;
  const run=code=>vm.runInContext(code,context);
  const setForm=values=>{for(const [k,v]of Object.entries(values)){const e=formElements.find(x=>x.name===k);assert.ok(e,'Missing form field '+k);e.value=String(v);}};
  return {run,node,setForm,requests,routes,timers,lists,listeners,fixture,context,setChecked(name,value){const e=formElements.find(x=>x.name===name);assert.ok(e,'Missing checkbox '+name);e.checked=value;},async click(field){const e=node('modal').elements.find(x=>x.dataset.action==='ai-idea'&&x.dataset.field===field);assert.ok(e,'Missing AI button '+field);await listeners.click({target:e,preventDefault(){}});},values:()=>Object.fromEntries(new FD()),jobs};
}
export async function runFrontendActions(root,sourcePath='web/app.js'){
  const results=[];
  {
    const h=await harness(root,sourcePath),data=activityFixture(h,'writing'),run=data.runs[0];
    run.writing_scope='book';
    run.progress.volume.book={chapters:5,target_chapters:154,completed_volumes:0,total_volumes:5,chars:18646,target_chars:400000};
    const activity=h.run(`writerActivityHTML(${JSON.stringify(data)})`);
    assert.ok(activity.includes('全书 5 / 154 章'));assert.ok(activity.includes('已完成 0 / 5 卷'));
    const card={id:run.id,status:'running',created_at:run.created_at,payload:{operation:'generate',writing_scope:'book',mode:'automatic',engine:'api'},progress:run.progress,jobs:[]};
    assert.ok(h.run(`runCardHTML(${JSON.stringify(card)})`).includes('全书 5 / 154 章'));
    run.status='completed';
    assert.equal(h.run(`writingActivityPhase(${JSON.stringify(run)})`).text,'全书已写完');
    results.push('Full-book tasks display whole-book and current-volume progress and their own completion state');
  }
  {
    const h=await harness(root,sourcePath);await h.run(`generateDialog(null,'book')`);
    assert.equal(h.values().writing_goal,'book');
    assert.equal(h.node('f-volume_id').disabled,true);assert.equal(h.node('f-plan_id').disabled,true);
    assert.equal(h.node('writing-initial-draft').hidden,true);
    assert.ok(h.node('writing-progress').textContent.includes('每卷完成后自动转入下一卷'));
    h.routes.set('POST /api/runs',()=>({run_id:'book-run',status:'running'}));
    await h.run(`modalSubmit(new FormData(document.querySelector('#modal-form')))`);
    const sent=h.requests.find(x=>x.path==='/api/runs'&&x.method==='POST');
    assert.equal(sent.body.writing_scope,'book');assert.equal(sent.body.mode,'automatic');
    assert.equal(sent.body.volume_id,undefined);assert.equal(sent.body.plan_id,null);
    assert.equal(sent.body.initial_draft_id,undefined);assert.equal(sent.body.revise_existing,undefined);
    results.push('Full-book submission lets the server select unfinished volumes and cannot carry a hidden old draft or plan');
  }
  {
    const h=await harness(root,sourcePath),data=activityFixture(h,'writing'),run=data.runs[0];
    const volume={...run.progress.volume,completion_basis:'chapter_plan',chapters:5,target_chapters:90,chars:300000,target_chars:234000};
    run.writing_scope='volume';run.progress.volume=volume;
    const activity=h.run(`writerActivityHTML(${JSON.stringify(data)})`);
    assert.ok(activity.includes('本卷 5 / 90 章'));
    assert.ok(!activity.includes('width:100%'));
    const card=structuredClone(h.fixture.runs.runs[0]);
    card.payload.writing_scope='volume';card.progress={...card.progress,volume};
    assert.ok(h.run(`runCardHTML(${JSON.stringify(card)})`).includes('本卷 5 / 90 章'));
    results.push('Planned-volume progress remains chapter-based after the reference word target is exceeded');
  }
  for(const kind of ['language','review','memory','revision']){
    const h=await harness(root,sourcePath),owner=h.run('scope()'),base=h.run('head()');
    h.run(`S().style_rules=[];G.reviewDraft={id:'existing-review-draft',text:'正在审校的正文'};G.page='settings';renderShell()`);
    const policy=h.fixture.snapshot[kind+'_policy'];
    assert.ok(policy.default_prompt);assert.equal(h.node(kind+'-prompt').value,policy.prompt);
    assert.equal(h.requests.filter(r=>r.method==='POST').length,0);
    assert.ok(h.node('main').innerHTML.includes('这里可按需补充具体标准'));
    const prompt=kind+' 的独立要求\n保留换行 </textarea><script>bad()</script>';
    h.routes.set('POST /api/mutate',({body})=>{
      assert.equal(body.op,kind+'_policy');assert.equal(body.project_id,owner.project_id);assert.equal(body.branch_id,owner.branch_id);
      h.fixture.snapshot[kind+'_policy']={...policy,...body.data,configured:true,using_default:false};
      h.fixture.snapshot.branch.head='saved-'+kind;
      return {head:'saved-'+kind};
    });
    h.node(kind+'-prompt').value=prompt;h.listeners.input({target:h.node(kind+'-prompt')});
    h.run('renderShell()');assert.equal(h.node(kind+'-prompt').value,prompt);
    await h.listeners.submit({preventDefault(){},target:h.node(kind+'-policy-form')});
    const sent=h.requests.find(r=>r.path==='/api/mutate');
    assert.equal(sent.body.expected_head,base);assert.equal(sent.body.data.prompt,prompt);
    assert.equal(h.run('G.reviewDraft.text'),'正在审校的正文');
    assert.ok(h.node(kind+'-policy-status').textContent.includes('已保存'));
    h.node(kind+'-enabled').checked=false;await h.listeners.change({target:h.node(kind+'-enabled')});
    await h.listeners.submit({preventDefault(){},target:h.node(kind+'-policy-form')});
    assert.equal(h.requests.filter(r=>r.path==='/api/mutate').at(-1).body.data.enabled,false);
    const posts=h.requests.filter(r=>r.method==='POST').length;
    await h.run(`perform('reset-${kind}-prompt',{dataset:{}})`);
    assert.equal(h.node(kind+'-prompt').value,policy.default_prompt);assert.equal(h.node(kind+'-enabled').checked,true);
    assert.equal(h.requests.filter(r=>r.method==='POST').length,posts);
    assert.equal(h.run('G.reviewDraft.id'),'existing-review-draft');
    results.push(kind+' prompt saves independently, preserves review drafts and requires explicit save after reset');
  }
  {
    const h=await harness(root,sourcePath),held=deferred();h.run(`G.page='settings';renderShell()`);
    h.node('review-prompt').value='本次提交的审核方法';h.listeners.input({target:h.node('review-prompt')});
    h.routes.set('POST /api/mutate',()=>held.promise);
    const pending=h.listeners.submit({preventDefault(){},target:h.node('review-policy-form')});
    await new Promise(r=>setImmediate(r));
    h.node('review-prompt').value='保存期间新写的审核方法';h.listeners.input({target:h.node('review-prompt')});
    h.fixture.snapshot.review_policy={...h.fixture.snapshot.review_policy,prompt:'本次提交的审核方法',configured:true,using_default:false};
    held.resolve({head:h.fixture.snapshot.branch.head});await pending;
    assert.equal(h.node('review-prompt').value,'保存期间新写的审核方法');
    assert.ok(h.node('review-policy-status').textContent.includes('当前还有未保存'));
    h.run(`G.project='other-project';G.branch='other-branch';G.snap.review_policy={prompt:'其他作品的审核方法',enabled:true,default_prompt:'默认'};renderShell()`);
    assert.equal(h.node('review-prompt').value,'其他作品的审核方法');
    results.push('Review prompt preserves newer typing and isolates buffers between works');
  }
  {
    const h=await harness(root,sourcePath);
    h.run(`G.page='planner';G.volume=S().volumes[1].id;S().units=[{id:'segment-1',volume_id:G.volume,seq:1,title:'先离宫再立足',goal:'争取离宫条件',turning_point:'盟友改变了选择',end_state:'告别旧宫',pacing:'相处建立信任，分歧后留出余波',range_scope:'volume',chapter_start:1,chapter_end:12}];renderPage()`);
    const html=h.node('main').innerHTML;
    assert.ok(html.includes('本卷章段安排'));assert.ok(html.includes('本卷第 1—12 章'));
    assert.ok(html.includes('告别旧宫'));assert.ok(html.includes('相处建立信任'));
    assert.ok(html.includes('data-action="story-segments"'));assert.ok(html.includes('选择章节'));
    assert.equal((html.match(/先离宫再立足/g)||[]).length,1);
    assert.equal(h.requests.filter(r=>r.method==='POST').length,0);
    results.push('Planner exposes coarse ranges, turn, result and pacing once, above the existing chapter selector');
  }
  {
    const h=await harness(root,sourcePath);
    await h.run(`perform('story-segments',{dataset:{id:S().volumes[1].id}})`);
    h.setForm({chapter_count:90,budget:2,notes:'按数个有结果的故事分配，不写逐章细纲'});
    h.routes.set('POST /api/story-planning',()=>({id:'segments-job',status:'running'}));
    await h.run('modalSubmit(new FormData())');
    const sent=h.requests.find(r=>r.path==='/api/story-planning'&&r.method==='POST').body;
    assert.equal(sent.scope,'volume_segments');assert.equal(sent.volume_id,h.fixture.snapshot.state.volumes[1].id);
    assert.equal(sent.chapter_count,90);assert.equal(sent.budget,2);assert.equal(sent.auto_apply,false);
    assert.equal(sent.expected_head,h.fixture.snapshot.branch.head);assert.equal(sent.chapters_per_volume,undefined);
    assert.ok(h.node('modal').innerHTML.includes('任务与用量'));
    results.push('Volume segment generation is one persisted preview task with editable count and budget');
  }
  {
    const h=await harness(root,sourcePath);
    h.run(`G.volume=S().volumes[0].id;S().units=[{id:'segment-1',volume_id:G.volume,seq:1,title:'原故事',range_scope:'volume',chapter_start:1,chapter_end:12,goal:'原目标'}];editUnit('segment-1')`);
    h.setForm({chapter_start:2,chapter_end:15,pacing:'先争取再消化结果',turning_point:'关系破裂'});
    h.routes.set('POST /api/mutate',()=>({head:'segment-head'}));
    await h.run('modalSubmit(new FormData())');
    const sent=h.requests.find(r=>r.path==='/api/mutate').body;
    assert.equal(sent.op,'unit');assert.equal(sent.data.chapter_start,2);assert.equal(sent.data.chapter_end,15);
    assert.equal(sent.data.pacing,'先争取再消化结果');assert.equal(sent.data.goal,'原目标');
    results.push('Editing a coarse segment saves numeric volume-local bounds and preserves its existing story');
  }
  {
    const h=await harness(root,sourcePath);
    const v=h.fixture.snapshot.state.volumes[0],other=h.fixture.snapshot.state.volumes[1];
    const job={id:'seg-preview',status:'completed',config:{scope:'volume_segments',volume_id:v.id},result:{book:{title:'书名'},volumes:[v,{...other,title:'不属于此次预览的卷'}],units:[{id:'u',volume_id:v.id,title:'阶段',range_scope:'volume',chapter_start:1,chapter_end:15,goal:'有结果的故事',turning_point:'改变局面',end_state:'离宫',pacing:'余波'}]}};
    h.routes.set('GET /api/story-planning',()=>job);
    await h.run(`perform('story-result',{dataset:{id:'seg-preview'}})`);
    const html=h.node('modal').innerHTML;
    assert.ok(html.includes('章段安排预览'));assert.ok(html.includes('本卷第 1—15 章'));
    assert.ok(html.includes('保存这份规划'));assert.ok(!html.includes('不属于此次预览的卷'));
    assert.equal(h.requests.filter(r=>r.method==='POST').length,0);
    results.push('Segment result preview shows only the chosen volume and waits for explicit adoption');
  }
  {
    const h=await harness(root,sourcePath);
    h.run(`G.page='review';G.reviewKind='draft';G.reviewDraft={...G.snap.drafts[0],status:'draft',has_unpublished_changes:true,has_review_session:true,is_processing:false,text:'原正文',review:{base_commit:head(),plan_version:S().plan_version,style_version:S().style_version,model_checked:true,model_passed:true,model_requirements_current:false,model_summary:'原报告通过。',issues:[]}}`);
    assert.equal(h.run('chapterPublicationState(G.reviewDraft).key'),'draft');
    assert.ok(h.run('chapterPublicationState(G.reviewDraft).label').includes('旧审核意见'));
    h.run('renderReviewContent()');assert.ok(h.node('review-content').innerHTML.includes('当前新增要求尚未核对'));
    assert.equal(h.requests.filter(r=>r.method==='POST').length,0);
    results.push('Recovered reports with outdated requirements stay visible without being labeled current review approval or triggering a model call');
  }
  {
    const h=await harness(root,sourcePath);h.run("G.page='settings';renderShell()");
    assert.equal(h.node('emotion-prompt').value,h.fixture.snapshot.emotion_policy.default_prompt);
    assert.equal(h.node('emotion-enabled').checked,true);
    assert.equal(h.requests.filter(r=>r.method==='POST').length,0);
    const base=h.run('head()'),prompt='期待要影响选择。\n保留内心独白。<script>自定内容</script>';
    for(const kind of ['prose','planning']){h.node(kind+'-prompt').value=kind+'尚未保存';h.listeners.input({target:h.node(kind+'-prompt')});}
    h.node('emotion-prompt').value=prompt;h.listeners.input({target:h.node('emotion-prompt')});
    h.routes.set('POST /api/mutate',({body})=>{applyEmotionFixture(h,body.data);return {head:h.fixture.snapshot.branch.head};});
    await h.listeners.submit({preventDefault(){},target:h.node('emotion-policy-form')});
    const sent=h.requests.find(r=>r.path==='/api/mutate');assert.equal(sent.body.op,'emotion_policy');assert.equal(sent.body.data.prompt,prompt);assert.equal(sent.body.data.enabled,true);assert.equal(sent.body.expected_head,base);
    assert.equal(sent.body.project_id,h.fixture.snapshot.project.id);assert.equal(sent.body.branch_id,h.fixture.snapshot.branch.id);
    h.run('renderShell()');
    for(const kind of ['prose','planning'])assert.equal(h.node(kind+'-prompt').value,kind+'尚未保存');
    assert.equal(h.node('emotion-prompt').value,prompt);assert.ok(!h.node('main').innerHTML.includes('<script>自定内容</script>'));
    assert.equal(h.requests.filter(r=>r.method==='POST').length,1);
    results.push('Emotion settings show the full default, save independent author text, preserve other unsaved prompts and never start a model call');
  }
  {
    const h=await harness(root,sourcePath);h.run("G.page='settings';renderShell()");
    h.routes.set('POST /api/mutate',({body})=>{applyEmotionFixture(h,body.data);return {head:h.fixture.snapshot.branch.head};});
    h.node('emotion-enabled').checked=false;await h.listeners.change({target:h.node('emotion-enabled')});
    await h.listeners.submit({preventDefault(){},target:h.node('emotion-policy-form')});
    assert.equal(h.requests.find(r=>r.path==='/api/mutate').body.data.enabled,false);
    assert.ok(h.node('emotion-policy-status').textContent.includes('已关闭'));
    const count=h.requests.filter(r=>r.method==='POST').length;
    await h.run("perform('reset-emotion-prompt',{dataset:{}})");
    assert.equal(h.node('emotion-prompt').value,h.fixture.snapshot.emotion_policy.default_prompt);assert.equal(h.node('emotion-enabled').checked,true);
    assert.equal(h.requests.filter(r=>r.method==='POST').length,count);assert.equal(h.run('G.snap.emotion_policy.enabled'),false);
    h.node('emotion-prompt').value='';h.listeners.input({target:h.node('emotion-prompt')});
    await h.listeners.submit({preventDefault(){},target:h.node('emotion-policy-form')});
    assert.equal(h.requests.filter(r=>r.path==='/api/mutate').at(-1).body.data.prompt,'');assert.ok(h.node('emotion-policy-status').textContent.includes('当前为空白'));
    results.push('Emotion guidance can be disabled and cleared; restoring its default waits for explicit Save');
  }
  {
    const h=await harness(root,sourcePath),pending=deferred();h.run("G.page='settings';renderShell()");
    h.node('emotion-prompt').value='提交的情感要求';h.listeners.input({target:h.node('emotion-prompt')});
    h.routes.set('POST /api/mutate',()=>pending.promise);
    const saving=h.listeners.submit({preventDefault(){},target:h.node('emotion-policy-form')});await new Promise(r=>setImmediate(r));
    h.node('emotion-prompt').value='保存期间补充的新要求';h.listeners.input({target:h.node('emotion-prompt')});
    applyEmotionFixture(h,{prompt:'提交的情感要求',enabled:true});pending.resolve({head:h.fixture.snapshot.branch.head});await saving;
    assert.ok(h.node('emotion-policy-status').textContent.includes('当前还有未保存'));h.run('renderShell()');
    assert.equal(h.node('emotion-prompt').value,'保存期间补充的新要求');
    results.push('Saving emotion guidance preserves text typed while the earlier save is pending');
  }
  {
    const h=await harness(root,sourcePath),pending=deferred();h.run("G.page='settings';renderShell()");
    h.node('emotion-prompt').value='旧作品的情感要求';h.listeners.input({target:h.node('emotion-prompt')});h.routes.set('POST /api/mutate',()=>pending.promise);
    const saving=h.listeners.submit({preventDefault(){},target:h.node('emotion-policy-form')});await new Promise(r=>setImmediate(r));
    h.run("G.project='different-work';G.branch='different-branch';G.snap.emotion_policy={prompt:'另一作品的情感要求',enabled:true,default_prompt:'默认',configured:true};renderShell()");
    pending.resolve({head:'old-head'});await saving;
    assert.equal(h.node('emotion-prompt').value,'另一作品的情感要求');assert.equal(h.run('G.snap.emotion_policy.prompt'),'另一作品的情感要求');
    results.push('Late emotion-setting responses cannot overwrite another work or branch');
  }
  {
    const h=await harness(root,sourcePath);h.run("G.page='settings';renderShell()");
    const base=h.run('head()'),prompt='每卷围绕一次艰难选择。\n人物逐步登场。<script>文本</script>';
    assert.ok(h.node('main').innerHTML.includes('规划提示词'));assert.ok(h.node('main').innerHTML.includes('批量写作前的自动规划'));
    assert.equal(h.node('planning-prompt').value,h.fixture.snapshot.planning_policy.default_prompt);
    h.node('prose-prompt').value='尚未保存的语言要求';h.listeners.input({target:h.node('prose-prompt')});
    h.node('planning-prompt').value=prompt;h.listeners.input({target:h.node('planning-prompt')});
    h.routes.set('POST /api/mutate',({body})=>{applyPlanningFixture(h,body.data);return {head:h.fixture.snapshot.branch.head};});
    await h.listeners.submit({preventDefault(){},target:h.node('planning-policy-form')});
    const sent=h.requests.find(r=>r.path==='/api/mutate');assert.equal(sent.body.op,'planning_policy');assert.equal(sent.body.data.prompt,prompt);assert.equal(sent.body.data.enabled,true);assert.equal(sent.body.expected_head,base);
    assert.equal(sent.body.project_id,h.fixture.snapshot.project.id);assert.equal(sent.body.branch_id,h.fixture.snapshot.branch.id);
    assert.equal(h.node('prose-prompt').value,'尚未保存的语言要求');assert.ok(h.node('planning-policy-status').textContent.includes('已保存'));
    h.run('renderShell()');assert.equal(h.node('planning-prompt').value,prompt);assert.ok(!h.node('main').innerHTML.includes('<script>文本</script>'));
    assert.equal(h.requests.filter(r=>r.method==='POST').length,1);
    results.push('Planning settings save exact author text to the current work, preserve the independent prose draft and never start a model task');
  }
  {
    const h=await harness(root,sourcePath);h.run("G.page='settings';renderShell()");
    h.routes.set('POST /api/mutate',({body})=>{applyPlanningFixture(h,body.data);return {head:h.fixture.snapshot.branch.head};});
    h.node('planning-prompt').value='作者的节奏要求';h.node('planning-enabled').checked=false;await h.listeners.change({target:h.node('planning-enabled')});
    await h.listeners.submit({preventDefault(){},target:h.node('planning-policy-form')});
    assert.equal(h.requests.find(r=>r.path==='/api/mutate').body.data.enabled,false);assert.ok(h.node('planning-policy-status').textContent.includes('已关闭'));
    const n=h.requests.filter(r=>r.method==='POST').length;await h.run("perform('reset-planning-prompt',{dataset:{}})");
    assert.equal(h.node('planning-prompt').value,h.fixture.snapshot.planning_policy.default_prompt);assert.equal(h.node('planning-enabled').checked,true);assert.equal(h.requests.filter(r=>r.method==='POST').length,n);
    assert.equal(h.run('G.snap.planning_policy.enabled'),false);
    h.node('planning-prompt').value='';h.listeners.input({target:h.node('planning-prompt')});await h.listeners.submit({preventDefault(){},target:h.node('planning-policy-form')});
    assert.equal(h.requests.filter(r=>r.path==='/api/mutate').at(-1).body.data.prompt,'');assert.ok(h.node('planning-policy-status').textContent.includes('当前为空白'));
    results.push('Planning prompts can be disabled or cleared; restoring defaults stages the text until the author saves');
  }
  {
    const h=await harness(root,sourcePath),pending=deferred();h.run("G.page='settings';renderShell()");
    h.node('planning-prompt').value='第一次提交的规划';h.listeners.input({target:h.node('planning-prompt')});
    h.routes.set('POST /api/mutate',()=>pending.promise);
    const saving=h.listeners.submit({preventDefault(){},target:h.node('planning-policy-form')});await new Promise(r=>setImmediate(r));
    h.node('planning-prompt').value='保存期间补充的节奏要求';h.listeners.input({target:h.node('planning-prompt')});
    applyPlanningFixture(h,{prompt:'第一次提交的规划',enabled:true});pending.resolve({head:h.fixture.snapshot.branch.head});await saving;
    assert.equal(h.node('planning-prompt').value,'保存期间补充的节奏要求');assert.ok(h.node('planning-policy-status').textContent.includes('当前还有未保存'));
    h.run('renderShell()');assert.equal(h.node('planning-prompt').value,'保存期间补充的节奏要求');
    results.push('A planning save preserves newer typing and the unsaved buffer across a settings rerender');
  }
  {
    const h=await harness(root,sourcePath),pending=deferred();h.run("G.page='settings';renderShell()");
    h.node('planning-prompt').value='旧作品的规划要求';h.listeners.input({target:h.node('planning-prompt')});h.routes.set('POST /api/mutate',()=>pending.promise);
    const saving=h.listeners.submit({preventDefault(){},target:h.node('planning-policy-form')});await new Promise(r=>setImmediate(r));
    h.run("G.project='different-work';G.branch='different-branch';G.snap.planning_policy={prompt:'另一作品的规划要求',enabled:true,default_prompt:'默认',configured:true};renderShell()");
    pending.resolve({head:'old-head'});await saving;
    assert.equal(h.node('planning-prompt').value,'另一作品的规划要求');assert.equal(h.run('G.snap.planning_policy.prompt'),'另一作品的规划要求');
    results.push('Late planning-setting responses cannot overwrite a different work or branch');
  }
  {
    const h=await harness(root,sourcePath);h.run("G.page='settings';delete G.snap.planning_policy;renderShell()");
    assert.ok(h.node('main').innerHTML.includes('重启应用后可编辑本项提示词'));assert.ok(!h.node('main').innerHTML.includes('id="planning-policy-form"'));
    assert.ok(h.node('main').innerHTML.includes('id="prose-policy-form"'));
    results.push('An older running backend keeps prose settings usable and clearly defers the new planning editor until restart');
  }
  {
    const h=await harness(root,sourcePath);h.run("G.page='tasks'");
    const tasks=['run','story','planning','sample','idea'].flatMap(kind=>['completed','running'].map(status=>({kind,id:kind+'-'+status,title:kind+' '+status,status,created_at:'2026-11-16',can_delete:status==='completed',budget:{limit:10,spent:2,remaining:8}})));
    h.routes.set('GET /api/tasks',()=>({tasks,totals:{spent:20}}));h.routes.set('GET /api/runs',()=>({runs:[]}));
    await h.run('updateTasks()');const html=h.node('runs-content').innerHTML;
    assert.equal((html.match(/data-action="task-delete"/g)||[]).length,5);
    for(const kind of ['run','story','planning','sample','idea']){
      assert.ok(html.includes(`data-kind="${kind}" data-id="${kind}-completed"`));
      const card=html.slice(html.indexOf(`data-task-id="${kind}-running"`)).split('</section>')[0];assert.ok(!card.includes('data-action="task-delete"'));
    }
    assert.equal((html.match(/data-action="task-budget"/g)||[]).length,10);
    assert.equal((html.match(/第 1 \/ 1 页/g)||[]).length,1);
    results.push('Every stopped task category has one delete action, running tasks have none, and budgets and pagination are not duplicated');
  }
  {
    const h=await harness(root,sourcePath);h.run("G.page='tasks'");
    const run=structuredClone(h.fixture.runs.runs[0]);run.status='paused';run.jobs[0].status='blocked';run.jobs[0].events=[{created_at:'2026-11-16',message:'只在详情中出现的完整日志'}];
    const task={kind:'run',id:run.id,title:'连续写作',status:'paused',created_at:'2026-11-16',budget:{limit:20,spent:2,remaining:18},can_delete:true};
    h.routes.set('GET /api/tasks',({url})=>url.searchParams.get('id')?task:{tasks:[task],totals:{spent:2}});
    h.routes.set('GET /api/runs',()=>({runs:[run]}));await h.run('updateTasks()');
    assert.ok(!h.node('runs-content').innerHTML.includes('只在详情中出现的完整日志'));assert.ok(h.node('runs-content').innerHTML.includes('已完成'));
    await h.run(`showTaskDetail('run',${JSON.stringify(run.id)})`);
    assert.ok(h.node('modal').innerHTML.includes('只在详情中出现的完整日志'));assert.ok(h.node('modal').innerHTML.includes('刷新详情'));assert.ok(h.node('modal').innerHTML.includes('恢复并续写'));
    results.push('Writing histories stay compact while task details retain chapter progress, full logs and original continuation controls');
  }
  {
    const h=await harness(root,sourcePath);h.run("G.page='tasks'");
    h.routes.set('GET /api/tasks',({url})=>url.searchParams.get('id')?{kind:url.searchParams.get('kind'),id:url.searchParams.get('id'),title:'待删除 <记录>',status:'failed',can_delete:true}:{tasks:[],totals:{spent:8}});
    h.routes.set('POST /api/tasks/delete',()=>({status:'deleted'}));
    for(const kind of ['run','story','planning','sample','idea']){
      await h.run(`deleteTaskDialog('${kind}','${kind}-old')`);
      assert.ok(h.node('modal').innerHTML.includes('待删除 &lt;记录&gt;'));assert.ok(h.node('modal').innerHTML.includes('学习成果也会保留'));
      const n=h.requests.filter(r=>r.method==='POST').length;
      await h.run('modalSubmit(new FormData())');const posts=h.requests.filter(r=>r.method==='POST');assert.equal(posts.length,n+1);
      assert.equal(posts.at(-1).path,'/api/tasks/delete');assert.equal(posts.at(-1).body.kind,kind);assert.equal(posts.at(-1).body.id,kind+'-old');assert.equal(posts.at(-1).body.project_id,h.fixture.snapshot.project.id);
    }
    assert.ok(!h.requests.some(r=>r.path.includes('chapter/delete')||r.path.includes('draft/delete')||r.path.includes('samples/remove')));
    results.push('All five task kinds delete only the scoped history record after confirmation, preserving manuscripts, samples and usage');
  }
  {
    const h=await harness(root,sourcePath);h.run("G.page='tasks'");
    h.routes.set('GET /api/tasks',()=>({kind:'story',id:'resumed',title:'已恢复运行',status:'running',can_delete:false}));
    await h.run("deleteTaskDialog('story','resumed')");assert.ok(!h.node('modal').innerHTML.includes('删除任务记录'));assert.equal(h.requests.filter(r=>r.method==='POST').length,0);
    const pending=deferred();h.routes.set('GET /api/tasks',()=>pending.promise);
    const opening=h.run("deleteTaskDialog('story','old')");h.run("G.project='new-project'");
    pending.resolve({kind:'story',id:'old',title:'旧任务',status:'paused',can_delete:true});await opening;
    assert.ok(!h.node('modal').innerHTML.includes('删除任务记录'));
    results.push('Deletion rechecks current status before confirmation and ignores stale responses after switching works');
  }
  {
    const h=await harness(root,sourcePath);h.run("G.page='tasks'");
    h.routes.set('GET /api/story-planning',()=>({id:'detail',status:'paused',step:1,stages:[{label:'第一阶段'}],summaries:['已保存内容'],budget:10,budget_info:{limit:10,spent:1,remaining:9},counts:{plans:1},result:{}}));
    await h.run("showTaskDetail('story','detail')");
    assert.ok(!h.node('modal').innerHTML.includes('data-action="story-details"'));assert.ok(h.node('modal').innerHTML.includes('data-action="story-result"'));assert.ok(h.node('modal').innerHTML.includes('data-action="story-resume"'));
    results.push('Planning details keep results and resume actions without a redundant link to the same details');
  }
  {
    const h=await harness(root,sourcePath);h.run("G.page='tasks'");
    h.routes.set('GET /api/tasks',()=>({kind:'idea',id:'legacy-service',status:'completed',title:'旧服务中的构思'}));
    await assert.rejects(h.run("deleteTaskDialog('idea','legacy-service')"),/重新启动应用/);
    assert.equal(h.requests.filter(r=>r.method==='POST').length,0);
    assert.equal(h.run("taskCanDelete({kind:'run',id:'stopping',status:'paused',can_delete:false})"),false);
    results.push('An older running server requests a safe restart instead of calling an unavailable delete endpoint, and stopping tasks stay protected');
  }
  {
    const h=await harness(root,sourcePath);
    h.run(`G.page='characters';G.snap.current_characters=[{id:'ref-person',name:'韩医师',role:'正文提及的人物',introduction_status:'referenced',goal:'',location:'',injury:'',relations:[],reference_chapter_seq:1,reference_source:{revision_id:'ref-one',quote:'她听说韩医师明天才会来。<文字>'}}];renderCharacters(document.querySelector('#main'))`);
    assert.ok(h.node('main').innerHTML.includes('正文已提及'));assert.ok(!h.node('main').innerHTML.includes('正文已登场'));
    await h.run("perform('view-character',{dataset:{id:'ref-person'}})");
    assert.ok(h.node('modal').innerHTML.includes('正文已提及'));assert.ok(h.node('modal').innerHTML.includes('明天才会来。&lt;文字&gt;'));assert.ok(h.node('modal').innerHTML.includes('查看原文'));
    assert.equal(h.requests.filter(x=>x.method==='POST').length,0);
    results.push('Source-linked character references show prose mention separately from appearance and keep an escaped original-text link');
  }
  {
    const h=await harness(root,sourcePath);
    const tasks=['story','planning','sample','idea'].map((kind,i)=>({kind,id:kind+'-saved',title:kind+' 可找回结果',status:i?'completed':'running',created_at:'2026-11-16',progress:'保留的阶段',budget:{limit:10,spent:2,reserved:i?0:1,remaining:i?8:7,input_tokens:100,output_tokens:20}}));
    h.routes.set('GET /api/tasks',()=>({tasks,totals:{spent:8,reserved:1}}));
    h.run("G.page='tasks';renderShell()");await h.run('G.taskSyncPromise');
    for(const task of tasks)assert.ok(h.node('runs-content').innerHTML.includes(task.title));
    h.run("G.taskKind='sample';renderTaskContent()");assert.ok(h.node('runs-content').innerHTML.includes('sample 可找回结果'));assert.ok(!h.node('runs-content').innerHTML.includes('story 可找回结果'));
    h.run("G.taskKind='all';G.taskQuery='idea-saved';renderTaskContent()");assert.ok(h.node('runs-content').innerHTML.includes('idea 可找回结果'));assert.ok(!h.node('runs-content').innerHTML.includes('sample 可找回结果'));
    results.push('All task categories share one persistent task center with type and title filtering');
  }
  {
    const h=await harness(root,sourcePath),task={kind:'story',id:'live',title:'正在进行的规划',status:'running',created_at:'2026-11-16',budget:{limit:10,spent:2,reserved:1,remaining:7}};
    h.run("G.page='tasks'");
    h.routes.set('GET /api/tasks',({url})=>url.searchParams.get('id')?task:{tasks:[task],totals:{spent:2}});
    h.routes.set('POST /api/tasks/budget',({body})=>{task.budget.limit=body.budget;return task;});
    await h.run("perform('task-budget',{dataset:{kind:'story',id:'live'}})");
    assert.ok(!h.node('modal').innerHTML.includes('max="'));
    assert.ok(!h.node('modal').innerHTML.includes('data-action="task-budget"'));
    h.setForm({budget:1000});await h.run('modalSubmit(new FormData())');
    const posts=h.requests.filter(x=>x.method==='POST');assert.equal(posts.length,1);assert.equal(posts[0].path,'/api/tasks/budget');assert.equal(posts[0].body.budget,1000);assert.equal(posts[0].body.id,'live');assert.equal(posts[0].body.project_id,h.fixture.snapshot.project.id);
    assert.ok(h.node('runs-content').innerHTML.includes('1,000'));
    results.push('A running task accepts an uncapped budget top-up without restarting, resuming or generating another task');
  }
  {
    const h=await harness(root,sourcePath),pending=deferred();h.run("G.page='tasks'");
    h.routes.set('GET /api/tasks',()=>pending.promise);
    const update=h.run('updateTasks()');h.run("G.project='another-project'");
    pending.resolve({tasks:[{kind:'idea',id:'stale',title:'旧作品不应覆盖',status:'completed',created_at:'2026-11-16'}],totals:{}});await update;
    assert.ok(!h.node('runs-content').innerHTML.includes('旧作品不应覆盖'));
    results.push('Task polling cannot overwrite the new work after switching projects');
  }
  {
    const h=await harness(root,sourcePath),pending=deferred();h.run("G.page='tasks'");
    h.routes.set('GET /api/tasks',()=>pending.promise);
    const opening=h.run("increaseTaskBudget('story','old')");h.run('closeModal()');
    pending.resolve({kind:'story',id:'old',title:'已关闭的预算详情',budget:{limit:1}});await opening;
    assert.ok(!h.node('modal').innerHTML.includes('已关闭的预算详情'));
    results.push('Late budget detail responses cannot reopen a closed dialog');
  }
  {
    const h=await harness(root,sourcePath);h.run("G.page='tasks'");
    h.routes.set('GET /api/tasks',()=>({kind:'idea',id:'old-idea',budget:{limit:4},result:{field:'title',preferences:{title:'',genre:'修仙',audience:'修仙读者',volume_count:3,chapter_target:3000},output:{title:'旧梦灯下'},constraints:{generation_fields:['title']}}}));
    await h.run("restoreIdeaTask('old-idea')");
    assert.equal(h.values().title,'旧梦灯下');assert.equal(h.values().genre,'修仙');assert.equal(h.values().volume_count,'3');assert.equal(h.values().idea_budget,'4');
    assert.equal(h.requests.filter(x=>x.method==='POST').length,0);
    results.push('A stored new-book suggestion restores its original inputs and result without another paid call or creating a book');
  }
  {
    const h=await harness(root,sourcePath);h.run("G.page='tasks'");
    const volume=h.fixture.snapshot.state.volumes[0];
    h.routes.set('GET /api/planning/completions',()=>({id:'field-history',field_mode:true,base_head:h.fixture.snapshot.branch.head,scope:'volume',target_id:volume.id,context:{planning_edit:{kind:'volume',target_id:volume.id,field:'ending',form:{...volume,summary:'关闭前未保存的主线'}}},targets:[{key:'ending-key'}],output:{fills:[{key:'ending-key',value:'保留的结尾构思',reason:'承接主线'}]}}));
    await h.run("restorePlanningTask('field-history')");
    assert.equal(h.values().summary,'关闭前未保存的主线');assert.equal(h.values().ending,'保留的结尾构思');assert.equal(h.requests.filter(x=>x.method==='POST').length,0);
    results.push('Single-field planning restores unsaved source form and generated result without automatic adoption or another model call');
  }
  {
    const h=await harness(root,sourcePath);h.run("G.page='tasks'");
    const tasks=Array.from({length:30},(_,i)=>({kind:'idea',id:'idea-page-'+i,title:'历史记录 '+i,status:'completed',created_at:'2026-11-16'}));
    h.routes.set('GET /api/tasks',()=>({tasks,totals:{}}));await h.run('updateTasks()');
    assert.equal((h.node('runs-content').innerHTML.match(/data-action="task-detail"/g)||[]).length,12);
    await h.run("perform('task-page',{dataset:{direction:'1'}})");assert.ok(h.node('runs-content').innerHTML.includes('历史记录 12'));
    const before=h.node('runs-content').htmlWrites;await h.run('updateTasks()');assert.equal(h.node('runs-content').htmlWrites,before);assert.equal(h.run('G.taskListPage'),1);
    results.push('Long task histories paginate and background refresh preserves the selected page without flashing unchanged content');
  }
  {
    const h=await harness(root,sourcePath);
    h.run("G.page='characters';G.snap.state.world_bible={overview:'世界原理'};G.snap.state.world_map={summary:'总图',locations:[{id:'place_1',name:'北城',description:'关口',x:20,y:30},{id:'place_2',name:'南城',x:70,y:80}],routes:[{id:'road',from_id:'place_1',to_id:'place_2',label:'驿道',travel:'三日'}]};renderPage()");
    assert.ok(h.node('main').innerHTML.includes('世界原理'));assert.ok(h.node('main').innerHTML.includes('<svg'));assert.ok(h.node('main').innerHTML.includes('三日'));
    await h.run("perform('world-location',{dataset:{id:'place_1'}})");
    h.setForm({name:'修改后的北城',x:25});
    h.routes.set('POST /api/mutate',()=>({head:'new'}));
    await h.run("modalSubmit(new FormData())");
    const sent=h.requests.find(x=>x.path==='/api/mutate');
    assert.equal(sent.body.op,'world');assert.equal(sent.body.data.world_map.locations[0].name,'修改后的北城');assert.equal(sent.body.data.world_map.locations[0].x,25);
    assert.equal(sent.body.data.world_map.routes[0].travel,'三日');assert.equal(sent.body.expected_head,h.fixture.snapshot.branch.head);
    results.push('World bible and editable map render together; location editing preserves routes and checks the original version');
  }
  {
    const h=await harness(root,sourcePath);
    await h.run("perform('story-planner',{dataset:{}})");
    h.setForm({budget:12,notes:'人物先解决旧账再入宗门'});
    h.setChecked('auto_apply',false);
    h.routes.set('POST /api/story-planning/preview',()=>({stages:[{}],counts:{characters:3,volumes:2,units:2,plans:54}}));
    await h.run("perform('story-preview',{dataset:{}})");
    const preview=h.requests.find(x=>x.path==='/api/story-planning/preview');
    assert.equal(preview.body.restart_from_beginning,false);
    assert.equal(preview.body.planning_depth,'outline');assert.equal(preview.body.chapters_per_volume,undefined);assert.equal(preview.body.all_chapters,undefined);assert.equal(preview.body.auto_apply,false);
    assert.ok(!h.node('modal').innerHTML.includes('name="chapters_per_volume"'));assert.ok(!h.node('modal').innerHTML.includes('name="all_chapters"'));
    assert.ok(h.node('story-estimate').innerHTML.includes('本次不逐章展开'));
    assert.ok(!('character_count' in preview.body));assert.ok(!h.node('modal').innerHTML.includes('name="character_count"'));
    assert.equal(h.requests.filter(x=>x.path==='/api/story-planning'&&x.method==='POST').length,0);
    h.routes.set('POST /api/story-planning',()=>({id:'story_test',status:'running'}));h.routes.set('GET /api/story-planning',()=>({jobs:[]}));
    h.setChecked('restart_from_beginning',true);
    await h.run("modalSubmit(new FormData())");
    const sent=h.requests.find(x=>x.path==='/api/story-planning'&&x.method==='POST');
    assert.equal(sent.body.budget,12);assert.equal(sent.body.auto_apply,false);assert.equal(sent.body.notes,'人物先解决旧账再入宗门');
    assert.equal(sent.body.restart_from_beginning,true);assert.equal(sent.body.replace_planning,true);
    assert.ok(h.node('modal').innerHTML.includes('一键规划进度'));
    results.push('One-click planning previews outlines without expanding chapters, then sends explicit budget and save preference');
  }
  {
    const h=await harness(root,sourcePath);
    const job={id:'old-expensive-job',status:'paused',step:37,stage_count:251,progress:'第二卷章节安排',can_reduce_scope:true,counts:{volumes:10,units:10,plans:1200},budget:100,has_result:true};
    h.routes.set('GET /api/story-planning',()=>({jobs:[job]}));
    h.routes.set('POST /api/story-planning/control',({body})=>{assert.equal(body.action,'outline');Object.assign(job,{status:'completed',step:11,stage_count:11,can_reduce_scope:false,progress:'全书与分卷大纲已完成',counts:{volumes:10,units:10,plans:130}});return {id:job.id,status:'completed'};});
    await h.run("perform('story-progress',{dataset:{}})");
    assert.ok(h.node('story-progress-list').innerHTML.includes('改为总纲规划'));
    await h.run("perform('story-outline',{dataset:{id:'old-expensive-job'}})");
    const html=h.node('story-progress-list').innerHTML;
    assert.ok(html.includes('11 / 11'));assert.ok(html.includes('保留 130 项已有章节计划'));assert.ok(html.includes('保存规划'));assert.ok(!html.includes('改为总纲规划'));
    const posts=h.requests.filter(x=>x.method==='POST');assert.equal(posts.length,1);assert.equal(posts[0].path,'/api/story-planning/control');
    results.push('Legacy planning can stop chapter expansion locally, preserve paid plans and expose save without starting another model call');
  }
  {
    const h=await harness(root,sourcePath);
    const job={id:'saved-story',status:'paused',step:11,stage_count:251,progress:'第一卷章节安排',counts:{plans:1200},budget:10,has_result:true,error:{message:'人物需要匹配'}};
    h.routes.set('GET /api/story-planning',({url})=>url.searchParams.get('id')?{...job,stages:[{label:'世界观'},{label:'章节'}],summaries:['保留的内容'],result:{book:{title:'原作品',story_outline:'已经完成的主线'},characters:[],volumes:[],plans:[]}}:{jobs:[job]});
    await h.run('storyUI.startActivity()');
    assert.ok(h.node('app').innerHTML.includes('data-page="tasks"'));assert.ok(!h.node('app').innerHTML.includes('data-page="story_tasks"'));
    assert.ok(h.node('story-activity').innerHTML.includes('11 / 251'));
    await h.run("perform('story-progress',{dataset:{}})");h.run('closeModal()');
    assert.ok(h.node('story-activity').innerHTML.includes('任务与用量'));
    h.routes.set('GET /api/tasks',()=>({tasks:[{...job,kind:'story',title:'一键规划',created_at:'2026-11-16',progress:'11 / 251 个阶段',budget:{limit:10,spent:1,reserved:0,remaining:9}}],totals:{}}));
    await h.run("navigate('story_tasks')");await h.run('G.taskSyncPromise');
    assert.ok(h.node('runs-content').innerHTML.includes('从原进度继续'));assert.ok(h.node('runs-content').innerHTML.includes('11 / 251'));
    await h.run("perform('story-result',{dataset:{id:'saved-story'}})");
    assert.ok(h.node('modal').innerHTML.includes('已经完成的主线'));
    assert.equal(h.requests.filter(x=>x.method==='POST').length,0);
    results.push('Closing a planning modal leaves a persistent progress card and sidebar task page; existing results reopen without generation');
  }
  {
    const h=await harness(root,sourcePath);
    h.routes.set('GET /api/story-planning',()=>({jobs:[{id:'persisted',status:'running',step:5,stage_count:30,progress:'第二卷规划',counts:{plans:20}}]}));
    h.routes.set('GET /api/tasks',()=>({tasks:[{kind:'story',id:'persisted',title:'第二卷规划',status:'running',created_at:'2026-11-16',progress:'5 / 30 个阶段'}],totals:{}}));
    h.run("G.storyJobs=null;G.page='story_tasks';renderShell()");await h.run('G.taskSyncPromise');
    const node=h.node('runs-content'),writes=node.htmlWrites;
    await h.run('updateTasks()');assert.equal(node.htmlWrites,writes);
    assert.ok(node.innerHTML.includes('第二卷规划'));assert.equal(h.run('G.page'),'tasks');
    results.push('Planning task page reloads persisted jobs with an empty UI cache and leaves unchanged progress DOM untouched');
  }
  {
    const h=await harness(root,sourcePath),pending=deferred();
    h.routes.set('GET /api/story-planning',()=>pending.promise);
    const update=h.run('storyUI.startActivity()');
    h.run("G.project='another-project'");
    pending.resolve({jobs:[{id:'old',status:'running',progress:'不应出现在新作品',step:1,stage_count:10}]});await update;
    assert.ok(!h.node('story-activity').innerHTML.includes('不应出现在新作品'));
    results.push('Late planning progress cannot replace another work after switching projects');
  }
  {
    const h=await harness(root,sourcePath);
    h.routes.set('GET /api/story-planning',()=>({jobs:[{id:'old-applied',status:'applied',step:20,stage_count:20,base_head:'old-parent',applied_head:'old-applied-head',counts:{plans:10}}]}));
    const before=h.requests.filter(x=>x.path==='/api/state').length;
    await h.run('storyUI.startActivity()');await h.run('storyUI.startActivity()');
    assert.equal(h.requests.filter(x=>x.path==='/api/state').length,before);
    results.push('Previously saved planning jobs do not repeatedly refresh the current work or flash the page');
  }
  {
    const h=await harness(root,sourcePath),pending=deferred();
    h.routes.set('GET /api/story-planning',({url})=>url.searchParams.get('id')?pending.promise:{jobs:[]});
    const detail=h.run("perform('story-details',{dataset:{id:'old'}})");h.run('closeModal()');
    pending.resolve({id:'old',status:'paused',step:1,stages:[],summaries:[],progress:'已关闭的旧详情',counts:{plans:2}});await detail;
    assert.ok(!h.node('modal').innerHTML.includes('已关闭的旧详情'));
    results.push('Closing while loading planning details cannot reopen a late dialog');
  }
  {
    const h=await harness(root,sourcePath);h.run("projectList()");
    assert.ok(h.node('modal').innerHTML.includes('project-delete'));assert.ok(h.node('modal').innerHTML.includes('project-trash'));
    await h.run("perform('project-delete',{dataset:{id:G.project}})");
    h.setForm({title:'不是这部作品'});
    await assert.rejects(h.run("modalSubmit(new FormData())"));
    assert.equal(h.requests.filter(x=>x.path==='/api/projects/delete').length,0);
    results.push('Whole-book deletion has a separate recycle bin and rejects a mismatched title before sending a request');
  }
  {
    const h=await harness(root,sourcePath), pending=deferred();
    await h.run("perform('book-find',{dataset:{}})");h.setForm({book_title:'红楼梦'});
    h.routes.set('GET /api/books/search',()=>pending.promise);
    const search=h.run("perform('book-search',{dataset:{}})");
    h.run("G.project='different_book'");
    pending.resolve({results:[{title:'不应显示的旧书目',source_label:'维基文库'}],warnings:[]});await search;
    assert.ok(!h.node('book-results').innerHTML.includes('不应显示'));
    assert.equal(h.requests.filter(x=>x.path==='/api/samples/import-book').length,0);
    results.push('A late title-search response cannot appear in another work or automatically import a book');
  }
  {
    const h=await harness(root,sourcePath);
    await h.run("perform('book-find',{dataset:{}})");
    h.setForm({book_url:'https://serial.example/book/',catalog_pages:8});
    const chapters=[1,2,3].map(i=>({title:'第'+i+'章',url:'https://serial.example/book/'+i}));
    h.routes.set('POST /api/books/inspect',()=>({source:'web',kind:'chapters',title:'<img src=x onerror=alert(1)>',url:'https://serial.example/book/',source_label:'serial.example',chapters}));
    await h.run("perform('book-link',{dataset:{}})");
    assert.ok(h.node('modal').innerHTML.includes('第3章'));assert.ok(!h.node('modal').innerHTML.includes('<img src=x'));assert.equal(h.requests.filter(x=>x.path==='/api/samples/import-book').length,0);
    h.setForm({chapter_start:2,chapter_end:3,sample_title:'山门选章',category:'character'});h.setChecked('analyze',false);h.setChecked('reverse',true);
    h.routes.set('POST /api/samples/import-book',()=>({id:'sample_web',status:'processing'}));
    await h.run("modalSubmit(new FormData())");
    const request=h.requests.find(x=>x.path==='/api/samples/import-book');
    assert.equal(request.body.analyze,false);assert.equal(request.body.category,'character');assert.equal(request.body.book.title,'山门选章');
    assert.deepEqual(request.body.book.chapters.map(c=>c.title),['第3章','第2章']);
    results.push('Web novel link inspection previews chapters before import; selected range, order and download-only choice reach the server');
  }
  {
    const h=await harness(root,sourcePath),pending=deferred();
    await h.run("perform('book-find',{dataset:{}})");h.setForm({book_url:'https://serial.example/book/'});
    h.routes.set('POST /api/books/inspect',()=>pending.promise);const checking=h.run("perform('book-link',{dataset:{}})");
    h.run("closeModal();G.project='other'");pending.resolve({source:'web',title:'迟到的目录',chapters:[]});await checking;
    assert.ok(!h.node('modal').innerHTML.includes('迟到的目录'));assert.equal(h.requests.filter(x=>x.path==='/api/samples/import-book').length,0);
    results.push('Closing or switching work during directory inspection cannot open or import a stale novel');
  }
  {
    const h=await harness(root,sourcePath);h.run("G.page='styles';renderPage()");
    h.routes.set('GET /api/samples',()=>({samples:[{id:'websample',name:'网文',category:'language',status:'failed',download_pending:true,download_progress:{completed:7,total:10,current:'第八章',stage:'downloading'},created_at:'2026-11-16',chars:0}]}));
    await h.run("updateSamples()");
    assert.ok(h.node('sample-list').innerHTML.includes('继续下载'));assert.ok(!h.node('sample-list').innerHTML.includes('data-action="sample-analyze"'));
    h.routes.set('POST /api/samples/resume-download',()=>({id:'websample',status:'processing'}));
    await h.run("perform('sample-download-resume',{dataset:{id:'websample'}})");
    assert.equal(h.requests.filter(x=>x.path==='/api/samples/resume-download').length,1);
    results.push('Incomplete web novels expose resume-download instead of learning partial content');
  }
  {
    const h=await harness(root,sourcePath);
    h.run("G.page='characters';G.snap.current_characters=[{id:'planned',name:'韩医师',role:'诊治',introduction_status:'planned',entrance_reason:'下一卷伤者需要医师',first_appearance:'第二卷',relations:[]}];renderPage()");
    assert.ok(h.node('main').innerHTML.includes('计划登场'));assert.ok(h.node('main').innerHTML.includes('下一卷伤者需要医师'));
    results.push('Planned characters display entrance needs and timing separately from published character state');
  }
  {
    const h=await harness(root,sourcePath);
    const html=h.run("storyUI.learningHTML({analysis_mode:'full',learning_progress:{stage:'reading',completed:3,total:10,read_chars:36000,total_chars:120000},online_source:{title:'公开小说',url:'https://zh.wikisource.org/wiki/test'}})");
    assert.ok(html.includes('36,000'));assert.ok(html.includes('120,000'));assert.ok(html.includes('3/10'));assert.ok(html.includes('全文来源'));
    h.run("uploadSample()");assert.ok(h.node('modal').innerHTML.includes('analysis_mode'));assert.ok(h.node('modal').innerHTML.includes('全文分段学习'));
    results.push('Style learning distinguishes full-book coverage from excerpts and shows the actual source and read progress');
  }
  {
    const h=await harness(root,sourcePath);await h.run(`perform('new-project-ai',{dataset:{}})`);
    assert.equal(h.requests.filter(x=>x.path==='/api/ideas').length,0);
    assert.ok(!h.timers.some(t=>t.ms===50),'Opening the form must not automatically start paid ideation');
    assert.ok(h.node('modal').innerHTML.includes('使用默认规划提示词'));assert.ok(h.node('modal').innerHTML.includes('新书的初始规划'));
    const fields=['title','genre','theme','conflict'];for(const field of fields)assert.ok(h.node('modal').innerHTML.includes(`data-field="${field}"`));
    results.push('AI entry opens the form without a model call; four field buttons are distinct');
  }
  {
    const h=await harness(root,sourcePath);h.run('newProject()');
    h.run(`G.idea={output:{story_outline:'从矿村走向共修，百年后重逢 <script>坏内容</script>',ending:'建立共生规则',characters:[{name:'陆山',role:'主角',goal:'共同开山'}],volumes:[{title:'矿村共修',summary:'共用灵脉的独立故事',opening:'矿脉断裂',cause:'宗门封山',participation:'主动开山',turning_point:'公开地图',character_arc:'从等待到承担',ending:'取得灵脉控制权',handoff:'山外修士到来',unit:{title:'首个单元',goal:'争取使用权'}}]}};renderIdeaPreview()`);
    const html=h.node('idea-preview').innerHTML;
    for(const text of ['全书发展阶段与主人公长期变化','建立共生规则','共用灵脉的独立故事','矿脉断裂','公开地图','从等待到承担','取得灵脉控制权','山外修士到来','争取使用权'])assert.ok(html.includes(text),text);
    assert.ok(html.includes('<details'));assert.ok(html.indexOf('全书方向')<html.indexOf('分卷规划'));
    assert.ok(!html.includes('<script>'));assert.ok(html.includes('&lt;script&gt;'));
    assert.ok(h.node('use-idea').checked);assert.equal(h.requests.filter(x=>x.method==='POST').length,0);
    h.run(`G.idea={output:{characters:[],volumes:[{title:'旧构思',core_event:'原有主要事件'}]}};renderIdeaPreview()`);
    assert.ok(h.node('idea-preview').innerHTML.includes('原有主要事件'));
    results.push('New-book preview exposes whole-book development and expandable volume plans, escapes text and still opens legacy ideas without a model call');
  }
  {
    const h=await harness(root,sourcePath);h.run('newProject()');
    h.setForm({title:'担山',genre:'修仙',theme:'守信',conflict:'争取修行资格',audience:'长篇修仙小说读者'});
    for(const field of ['title','genre','theme','conflict']){
      const before=h.values();await h.click(field);const after=h.values();
      const sent=h.requests.filter(x=>x.path==='/api/ideas'&&x.method==='POST').at(-1);
      assert.equal(sent.body.field,field);assert.equal(sent.body.preferences.audience,'长篇修仙小说读者');
      for(const key of ['title','genre','theme','conflict','audience','pov','style'])if(key!==field)assert.equal(after[key],before[key],field+' changed '+key);
      assert.ok(h.node('idea-status').innerHTML.includes({title:'书名',genre:'题材',theme:'核心主题',conflict:'核心冲突'}[field]));
    }
    assert.equal(h.requests.filter(x=>x.path==='/api/ideas'&&x.method==='POST').length,4);
    results.push('Each field click sends its own target with current preferences and changes only that field');
  }
  {
    const h=await harness(root,sourcePath);h.run('newProject()');h.setForm({title:'担山',audience:'修仙小说读者'});
    const held=deferred();h.routes.set('GET /api/ideas',()=>held.promise);
    const pending=h.click('theme');await new Promise(r=>setImmediate(r));
    h.setForm({audience:'科幻小说读者'});held.resolve({status:'completed',output:{theme:'长生的代价'},usage:{output_tokens:80}});await pending;
    assert.equal(h.values().theme,'');assert.equal(h.values().audience,'科幻小说读者');
    assert.ok(h.node('idea-status').innerHTML.includes('未填入表单'));
    results.push('A response for old preferences cannot overwrite a newly edited direction');
  }
  {
    const h=await harness(root,sourcePath);h.run('newProject()');h.setForm({title:'担山',audience:'修仙小说读者'});
    const held=deferred();h.routes.set('GET /api/ideas',()=>held.promise);
    const pending=h.click('title');await new Promise(r=>setImmediate(r));h.setForm({title:'我自己起的名字'});
    held.resolve({status:'completed',output:{title:'另一个名字'},usage:{output_tokens:50}});await pending;
    assert.equal(h.values().title,'我自己起的名字');results.push('Typing into a requested field during generation preserves the author edit');
  }
  {
    const h=await harness(root,sourcePath);h.run('newProject()');
    h.setForm({title:'担山',genre:'历史官场悬疑',audience:'修仙小说读者',theme:'守护凡人'});
    h.routes.set('GET /api/ideas',()=>({id:'all-job',status:'completed',constraints:{generation_fields:['genre','conflict']},output:{title:'不应覆盖的书名',genre:'修仙 · 宗门官场悬疑',theme:'不应覆盖的主题',audience:'不应覆盖的读者',conflict:'修士争取灵脉',characters:[],volumes:Array.from({length:12},(_,i)=>({title:'卷'+i}))}}));
    await h.click('all');assert.equal(h.values().title,'担山');assert.equal(h.values().theme,'守护凡人');assert.equal(h.values().audience,'修仙小说读者');assert.equal(h.values().genre,'修仙 · 宗门官场悬疑');
    h.setForm({theme:'新的主题'});h.run('updateIdeaPreviewValidity()');assert.equal(h.run('G.idea.stale'),true);assert.equal(h.node('use-idea').checked,false);
    results.push('Full ideation preserves fixed inputs, adapts genre to audience, and invalidates stale plot reuse');
  }
  {
    const h=await harness(root,sourcePath);h.run("G.page='memory';renderShell()");
    const promise=h.fixture.snapshot.state.promises[0];assert.ok(h.node('main').innerHTML.includes(`data-action="edit-promise" data-id="${promise.id}"`));
    const a={dataset:{search:'第一章 雨港'},hidden:false},b={dataset:{search:'第二章 山门'},hidden:false};h.lists.set('.directory-row',[a,b]);
    h.listeners.input({target:{id:'chapter-search',value:'山门'}});assert.equal(a.hidden,true);assert.equal(b.hidden,false);
    results.push('Promise titles open promises, and chapter search filters all directory rows');
  }
  {
    const h=await harness(root,sourcePath),did=Object.keys(h.fixture.drafts)[0];await h.run(`loadEditor(${JSON.stringify(did)},'draft')`);
    h.run(`G.reviewDraft=structuredClone(G.editor);G.editor.text='这段刚刚修改的正文必须先保存。';markDirty()`);
    await h.run('selectReviewedDraft()');
    const saved=h.requests.find(x=>x.path==='/api/draft/save');assert.equal(saved.body.text,'这段刚刚修改的正文必须先保存。');
    assert.equal(h.run('G.editor.text'),'这段刚刚修改的正文必须先保存。');results.push('Selecting a review draft saves current edits before replacing the editor reference');
  }
  {
    const h=await harness(root,sourcePath),did=Object.keys(h.fixture.drafts)[0],held=deferred();
    h.routes.set('GET /api/draft',()=>held.promise);const pending=h.run(`loadEditor(${JSON.stringify(did)},'draft')`);await new Promise(r=>setImmediate(r));
    h.run(`G.project='different-project';G.branch='different-branch';G.editor=null`);held.resolve(h.fixture.drafts[did]);await pending;
    assert.equal(h.run('G.editor'),null);results.push('A late draft load cannot enter another project or branch');
  }
  {
    const h=await harness(root,sourcePath),held=deferred(),rid=Object.keys(h.fixture.revisions)[0];
    h.routes.set('GET /api/revision',()=>held.promise);const pending=h.run(`viewSource(${JSON.stringify(rid)})`);await new Promise(r=>setImmediate(r));
    h.run(`G.project='different-project';G.branch='different-branch'`);held.resolve(h.fixture.revisions[rid]);await pending;
    assert.equal(h.node('modal').open,false);results.push('A late source lookup cannot open a modal in a different project');
  }
  {
    const h=await harness(root,sourcePath);h.run(`G.snap.state.plans=G.snap.state.plans.map(p=>({...p,id:'already-written'}));G.snap.state.chapters[0].plan_id='already-written'`);
    assert.equal(h.run('nextPlan()'),undefined);results.push('Completed chapter plans are not silently reused as the next chapter');
  }
  {
    const h=await harness(root,sourcePath);h.run(`G.snap.state.plans=[{...S().plans[0],id:'same-title-new-volume',title:S().chapters[0].title,volume_id:S().volumes[1].id}]`);
    assert.equal(h.run('nextPlan().id'),'same-title-new-volume');results.push('A chapter title reused in another volume does not mark its plan completed');
  }
  {
    const h=await harness(root,sourcePath);h.run('newProject()');h.setForm({title:'担山',genre:'修仙',audience:'修仙小说读者'});
    h.routes.set('GET /api/ideas',()=>({status:'completed',constraints:{generation_fields:['theme','conflict']},output:{title:'担山',genre:'修仙',audience:'修仙小说读者',theme:'守护凡人',conflict:'修士争取灵脉',characters:[],volumes:Array.from({length:12},()=>({title:'修行'}))}}));
    await h.click('all');h.setForm({title:'我改过的书名'});
    h.routes.set('POST /api/projects',()=>({project_id:'created',branch_id:'created-branch'}));
    h.routes.set('GET /api/state',()=>({...h.fixture.snapshot,branch:{...h.fixture.snapshot.branch,id:'created-branch'}}));
    await h.run(`modalSubmit(new FormData(document.querySelector('#modal-form')))`);
    const created=h.requests.find(x=>x.path==='/api/projects'&&x.method==='POST');
    assert.equal(created.body.title,'我改过的书名');assert.equal(created.body.audience,'修仙小说读者');assert.equal(created.body.genre,'修仙');assert.ok(created.body.idea_id);
    results.push('Create-book submission uses the reviewed idea with the author title and preserved genre/reader');
  }
  {
    const h=await harness(root,sourcePath);h.run('newProject()');h.setForm({title:'担山',genre:'修仙',audience:'修仙小说读者'});
    h.routes.set('GET /api/ideas',()=>({status:'completed',constraints:{generation_fields:['theme','conflict']},output:{theme:'守护凡人',conflict:'修士争取灵脉',characters:[],volumes:Array.from({length:12},()=>({title:'修行'}))}}));
    await h.click('all');const ideaId=h.run('G.idea.id');
    h.run(`modelSettings('new-project')`);h.setForm({max_output_tokens:64000});
    h.routes.set('POST /api/provider',({body})=>({...body,configured:true}));
    await h.run(`modalSubmit(new FormData(document.querySelector('#modal-form')))`);
    assert.equal(h.values().title,'担山');assert.equal(h.values().audience,'修仙小说读者');assert.equal(h.run('G.idea.id'),ideaId);assert.equal(h.node('use-idea').checked,true);
    results.push('Opening model settings preserves entered book fields and an existing plot preview');
  }
  {
    const h=await harness(root,sourcePath);await h.run(`perform('generate-batch',{dataset:{}})`);
    assert.equal(h.requests.filter(x=>x.path==='/api/runs'&&x.method==='POST').length,0);
    assert.equal(h.values().writing_goal,'chapters');assert.equal(h.values().mode,'automatic');assert.equal(h.node('f-max_chapters').disabled,false);
    assert.ok(!h.node('writing-count').innerHTML.includes('max="5"'));
    h.setForm({max_chapters:17});h.setChecked('include_initial',false);
    h.routes.set('POST /api/runs',()=>({run_id:'new-run',status:'running'}));
    await h.run(`modalSubmit(new FormData(document.querySelector('#modal-form')))`);
    const sent=h.requests.find(x=>x.path==='/api/runs'&&x.method==='POST');
    assert.equal(sent.body.max_chapters,17);assert.equal(sent.body.writing_scope,'chapters');assert.equal(sent.body.mode,'automatic');assert.equal(sent.body.auto_plan,true);
    assert.equal(sent.body.volume_id,h.fixture.snapshot.state.chapters.at(-1).volume_id);
    assert.equal(h.run('G.page'),'writer');assert.ok(h.node('main').innerHTML.includes('writer-activity'));
    results.push('Batch dialog sends an uncapped positive chapter count with automatic saving and next-chapter planning');
  }
  {
    const h=await harness(root,sourcePath),volume=h.fixture.snapshot.state.volumes[1];
    await h.run(`perform('generate-volume',{dataset:{volume:${JSON.stringify(volume.id)}}})`);
    assert.equal(h.values().volume_id,volume.id);assert.equal(h.node('f-max_chapters').disabled,true);assert.equal(h.node('f-volume_target_chars').disabled,false);
    h.setForm({volume_target_chars:123456});h.routes.set('POST /api/runs',()=>({run_id:'volume-run',status:'running'}));
    await h.run(`modalSubmit(new FormData(document.querySelector('#modal-form')))`);
    const sent=h.requests.find(x=>x.path==='/api/runs'&&x.method==='POST');
    assert.equal(sent.body.writing_scope,'volume');assert.equal(sent.body.volume_id,volume.id);assert.equal(sent.body.volume_target_chars,123456);assert.equal(sent.body.plan_id,null);
    results.push('Whole-volume action keeps the selected volume and sends its total word goal rather than a fixed count');
  }
  {
    const h=await harness(root,sourcePath);
    await h.run(`generateDialog(null,'volume')`);
    assert.equal(h.node('writing-revision-option').hidden,false);
    h.setChecked('revise_existing',true);h.setForm({goal:'按新卷纲重构修炼与关系变化，随后续写。'});
    h.routes.set('POST /api/runs',()=>({run_id:'reconstruct-volume',status:'running'}));
    await h.run(`modalSubmit(new FormData(document.querySelector('#modal-form')))`);
    const call=h.requests.find(r=>r.path==='/api/runs'&&r.method==='POST');
    assert.equal(call.body.revise_existing,true);assert.equal(call.body.plan_id,null);
    assert.equal(call.body.initial_draft_id,undefined);assert.equal(call.body.rewrite_note,call.body.plan_overrides.goal);
    results.push('Explicit volume reconstruction carries the author instruction and never also schedules an old initial draft');
  }
  {
    const h=await harness(root,sourcePath);
    h.run(`G.snap.state.contract.timeline_unit='year'`);
    assert.equal(h.run('storyTimeCoordinate(2.5)'),912.5);
    assert.equal(h.run('storyTimeValue(912.5)'),2.5);
    assert.ok(h.run('storyTime(730)').includes('2 年'));
    const html=h.run(`memoryReceiptHTML([{type:'bounded_memory',mode:'bounded_memory',selected_chars:4200,budget_chars:18000,selected_chapters:3}],{})`);
    assert.ok(html.includes('18,000'));assert.ok(!html.includes('章完整正文'));
    results.push('Time values round-trip in years and the memory receipt displays bounded references rather than full historical prose');
  }
  {
    const h=await harness(root,sourcePath),did=Object.keys(h.fixture.drafts)[0];await h.run(`loadEditor(${JSON.stringify(did)},'draft')`);
    await h.run(`generateDialog(null,'next')`);assert.equal(h.values().initial_draft_id,did);
    h.routes.set('POST /api/runs',()=>({run_id:'continuation-run',status:'running'}));
    await h.run(`modalSubmit(new FormData(document.querySelector('#modal-form')))`);
    const sent=h.requests.find(x=>x.path==='/api/runs'&&x.method==='POST');
    assert.equal(sent.body.max_chapters,1);assert.equal(sent.body.initial_draft_id,did);assert.equal(sent.body.initial_draft_version,h.fixture.drafts[did].version);
    assert.equal(h.run('G.editor'),null);
    results.push('Next chapter can first save the current draft without counting it as a newly requested chapter');
  }
  {
    const h=await harness(root,sourcePath);await h.run(`generateDialog(null,'chapters')`);
    h.setForm({writing_goal:'volume'});await h.listeners.change({target:h.node('f-writing_goal')});
    assert.equal(h.node('writing-count').hidden,true);assert.equal(h.node('writing-volume-target').hidden,false);
    const volume=h.fixture.snapshot.state.volumes[1];h.setForm({volume_id:volume.id});await h.listeners.change({target:h.node('f-volume_id')});
    assert.equal(Number(h.values().volume_target_chars),volume.target_chars);assert.equal(h.node('writing-initial-draft').hidden,true);
    results.push('Changing writing goal updates valid inputs; changing volume replaces its plan, target and draft choices');
  }
  {
    const h=await harness(root,sourcePath);h.run(`G.page='tasks';G.runs=[{id:'old-run',status:'paused',payload:{max_chapters:3,budget:2,operation:'generate'},jobs:[{status:'blocked'}]}]`);
    await h.run(`controlRun('old-run','resume')`);h.routes.set('POST /api/runs/control',()=>({status:'running'}));
    assert.equal(h.values().automatic,undefined);h.setChecked('automatic',true);
    await h.run(`modalSubmit(new FormData(document.querySelector('#modal-form')))`);
    const sent=h.requests.find(x=>x.path==='/api/runs/control');assert.equal(sent.body.run_id,'old-run');assert.equal(sent.body.mode,'automatic');assert.equal(sent.body.auto_plan,true);
    results.push('The author can explicitly opt a legacy paused batch into automatic acceptance and chapter planning');
  }
  {
    const h=await harness(root,sourcePath);h.run(`G.page='tasks';G.runs=[{id:'edit-run',status:'paused',payload:{operation:'rewrite',delivery:'editor',budget:2},jobs:[{status:'failed'}]}]`);
    await h.run(`controlRun('edit-run','resume')`);
    assert.ok(h.node('modal').innerHTML.includes('恢复 AI 修改'));
    assert.ok(!h.node('modal').innerHTML.includes('逐章审核、保存并继续写作'));
    h.routes.set('POST /api/runs/control',()=>({status:'running'}));
    await h.run(`modalSubmit(new FormData(document.querySelector('#modal-form')))`);
    const sent=h.requests.filter(x=>x.method==='POST');assert.equal(sent.length,1);
    assert.equal(sent[0].path,'/api/runs/control');assert.equal(sent[0].body.run_id,'edit-run');
    assert.equal(sent[0].body.action,'resume');assert.equal(sent[0].body.mode,undefined);
    results.push('Resuming AI modification reuses the original run without starting a new chapter or an automatic-save workflow');
  }
  {
    const h=await harness(root,sourcePath);h.run(`G.page='tasks';G.runs=[{id:'old-run',status:'paused',payload:{},jobs:[]}]`);
    h.routes.set('GET /api/tasks',({url})=>url.searchParams.get('id')?{kind:'run',id:'old-run',status:'paused',title:'旧任务',can_delete:true}:{tasks:[],totals:{}});
    h.routes.set('POST /api/tasks/delete',()=>({status:'deleted'}));await h.run(`perform('delete-run',{dataset:{id:'old-run'}})`);
    assert.equal(h.requests.filter(x=>x.path==='/api/tasks/delete').length,0);
    assert.ok(h.node('modal').innerHTML.includes('正文、编辑稿和累计用量保留'));
    await h.run(`modalSubmit(new FormData(document.querySelector('#modal-form')))`);
    assert.equal(h.requests.find(x=>x.path==='/api/tasks/delete').body.id,'old-run');assert.ok(!h.requests.some(x=>x.path.includes('chapter/delete')||x.path.includes('draft/delete')));
    results.push('Deleting a task submits only its record ID after a concrete confirmation and never deletes chapter content');
  }
  {
    const h=await harness(root,sourcePath);h.run(`G.page='tasks'`);
    h.routes.set('GET /api/runs',()=>({runs:[],totals:{cost:3.75,input_tokens:5000,output_tokens:9000,unknown_cost_jobs:0,estimated_cost_jobs:1}}));
    h.routes.set('GET /api/tasks',()=>({tasks:[],totals:{spent:3.75,input_tokens:5000,output_tokens:9000,unknown_calls:0,estimated:1}}));
    await h.run('updateTasks()');assert.ok(h.node('runs-content').innerHTML.includes('3.75'));assert.ok(h.node('runs-content').innerHTML.includes('累计统计保留已删除任务的用量'));
    results.push('Usage cards keep server totals even when task history is empty after deleting records');
  }
  {
    const h=await harness(root,sourcePath),data=activityFixture(h,'writing');h.routes.set('GET /api/runs/activity',()=>data);
    h.run(`G.page='writer';G.editor=null;renderShell()`);await h.run('updateWriterActivity()');
    const html=h.node('writer-activity').innerHTML,n=data.runs[0].current_job.chapter.seq;
    assert.ok(html.includes(`正在写第 ${n} 章`));assert.ok(html.includes('已完成 1 / 8 个新章节'));assert.ok(html.includes('本章最低 2,600 字'));
    assert.equal(h.run('G.qualityRun'),undefined);assert.equal(h.requests.filter(x=>x.path==='/api/runs'&&x.method==='POST').length,0);
    results.push('Opening an empty workbench discovers background writing with actual chapter number and batch progress without starting a call');
  }
  {
    const h=await harness(root,sourcePath),data=activityFixture(h,'planning');h.routes.set('GET /api/runs/activity',()=>data);
    h.run(`G.page='writer';renderShell()`);await h.run('updateWriterActivity()');
    const n=data.runs[0].current_job.chapter.seq;
    assert.ok(h.node('writer-activity').innerHTML.includes(`正在规划第 ${n} 章`));
    for(const stage of ['rewriting','reviewing','committing']){
      Object.assign(data.runs[0].current_job,{phase:stage,status:stage,active_call_stage:stage==='committing'?null:stage,quality_round:2});
      data.runs[0].current_job.chapter.chars=2750;await h.run('updateWriterActivity()');
      const html=h.node('writer-activity').innerHTML;
      assert.ok(html.includes({rewriting:`正在重写第 ${n} 章 · 第 2 轮`,reviewing:`正在审核第 ${n} 章`,committing:`正在保存第 ${n} 章`}[stage]));assert.ok(html.includes('已返回 2,750 / 2,600 字'));
    }
    data.runs[0].status='completed';data.runs[0].current_job.status='completed';data.runs[0].current_job.phase='completed';data.runs[0].progress.completed_new_chapters=8;
    await h.run('updateWriterActivity()');assert.ok(h.node('writer-activity').innerHTML.includes('本次写作已完成'));assert.ok(h.node('writer-activity').innerHTML.includes('已完成 8 / 8'));
    results.push('Workspace updates through planning, rewriting rounds, review, saving and final completion using returned word counts');
  }
  {
    const h=await harness(root,sourcePath),did=Object.keys(h.fixture.drafts)[0],data=activityFixture(h,'writing');h.routes.set('GET /api/runs/activity',()=>data);
    await h.run(`loadEditor(${JSON.stringify(did)},'draft')`);h.run(`G.editor.text='我刚刚手动修改的段落。';markDirty()`);h.node('chapter-body').value='我刚刚手动修改的段落。';
    const newer=structuredClone(h.fixture.snapshot);newer.branch.head='new-head-after-another-chapter';data.head=newer.branch.head;h.routes.set('GET /api/state',()=>newer);
    await h.run('updateWriterActivity()');
    assert.equal(h.run('G.editor.text'),'我刚刚手动修改的段落。');assert.equal(h.node('chapter-body').value,'我刚刚手动修改的段落。');assert.equal(h.run('G.dirty'),true);
    assert.ok(h.node('writer-activity').innerHTML.includes('阅读区当前是第 '+h.fixture.drafts[did].seq+' 章'));
    assert.ok(h.node('writer-activity').innerHTML.includes('AI 任务正在处理第 '+data.runs[0].current_job.chapter.seq+' 章'));
    results.push('Polling and a new formal head preserve unsaved manuscript text while identifying a different chapter being written');
  }
  {
    const h=await harness(root,sourcePath),held=deferred();h.routes.set('GET /api/runs/activity',()=>held.promise);
    h.run(`G.page='writer';renderShell()`);const pending=h.run('updateWriterActivity()');await new Promise(r=>setImmediate(r));
    h.run(`G.project='another-project';G.branch='another-branch';G.page='overview';G.writerActivity=null`);
    held.resolve(activityFixture(h,'writing'));await pending;
    assert.equal(h.run('G.writerActivity'),null);
    assert.ok(!h.node('writer-activity').innerHTML.includes('山门夜话'));
    results.push('Late workspace activity cannot enter another project, branch or page');
  }
  {
    const h=await harness(root,sourcePath),data=activityFixture(h,'reviewing');h.routes.set('GET /api/runs/activity',()=>data);
    h.run(`G.page='writer';renderShell()`);await h.run('updateWriterActivity()');const old=h.node('writer-activity').innerHTML;
    h.routes.set('GET /api/runs/activity',()=>{throw new Error('offline');});await h.run('updateWriterActivity()');
    assert.equal(h.node('writer-activity').innerHTML,old);assert.ok(h.node('writer-activity-connection').textContent.includes('正在重试'));assert.ok(h.timers.some(t=>t.ms===1600));
    h.routes.set('GET /api/runs/activity',()=>data);await h.run('updateWriterActivity()');assert.equal(h.node('writer-activity-connection').textContent,'自动更新');
    results.push('A connection error keeps the last known task visible and polling recovers automatically');
  }
  {
    const h=await harness(root,sourcePath),data=activityFixture(h,'writing'),active=data.runs[0];
    const paused=structuredClone(active);paused.id='old-paused';paused.status='paused';paused.created_at='2026-11-09T04:00:00Z';paused.current_job.active_call_stage=null;paused.current_job.status='blocked';paused.current_job.error={message:'请补充预算'};
    const queued=structuredClone(active);queued.id='new-queued';queued.created_at='2026-11-09T05:00:00Z';Object.assign(queued.current_job,{status:'queued',phase:'queued',active_call_stage:null});queued.current_job.chapter.seq=300;
    data.runs=[paused,queued,active];h.routes.set('GET /api/runs/activity',()=>data);
    h.run(`G.page='writer';renderShell()`);await h.run('updateWriterActivity()');
    assert.ok(h.node('writer-activity').innerHTML.indexOf(`正在写第 ${active.current_job.chapter.seq} 章`)<h.node('writer-activity').innerHTML.indexOf('其他任务'));
    await h.run(`perform('select-writing-run',{dataset:{id:'new-queued'}})`);assert.ok(h.node('writer-activity').innerHTML.includes('等待处理第 300 章'));
    results.push('The executing task takes priority over newer queued or old paused records, with a choice to inspect other tasks');
  }
  {
    const h=await harness(root,sourcePath),data=activityFixture(h,'reviewing');data.runs[0].status='paused';Object.assign(data.runs[0].current_job,{status:'blocked',active_call_stage:null,error:{message:'本批预算不足，请增加预算后继续。'}});
    h.routes.set('GET /api/runs/activity',()=>data);h.run(`G.page='writer';renderShell()`);await h.run('updateWriterActivity()');
    const html=h.node('writer-activity').innerHTML;assert.ok(html.includes('需要处理，已暂停'));assert.ok(html.includes('本批预算不足'));assert.ok(html.includes('恢复任务'));
    const run={id:'workspace-run',status:'paused',payload:{operation:'generate',budget:5,max_chapters:8},jobs:[{status:'blocked'}]};h.routes.set('GET /api/runs',()=>({runs:[run]}));
    await h.run(`perform('writer-control-run',{dataset:{id:'workspace-run',control:'resume'}})`);
    assert.equal(h.values().budget,'5');h.routes.set('POST /api/runs/control',()=>({status:'running'}));await h.run(`modalSubmit(new FormData(document.querySelector('#modal-form')))`);
    assert.equal(h.requests.find(x=>x.path==='/api/runs/control').body.run_id,'workspace-run');
    results.push('A blocked workspace task explains the reason and restores the correct batch with its saved budget');
  }
  {
    const h=await harness(root,sourcePath),data=activityFixture(h,'rewriting'),did=Object.keys(h.fixture.drafts)[0];
    data.runs[0].status='paused';data.runs[0].progress={...data.runs[0].progress,completed_new_chapters:3,requested_new_chapters:10};
    Object.assign(data.runs[0].current_job,{status:'result_unknown',active_call_stage:null,error:{code:'UPSTREAM_RESULT_UNKNOWN',message:'接收模型响应时连接中断，现有正文与审核意见已保留。'}});
    data.runs[0].current_job.chapter.draft_id=did;
    h.routes.set('GET /api/runs/activity',()=>data);h.run(`G.page='writer';renderShell()`);await h.run('updateWriterActivity()');
    const html=h.node('writer-activity').innerHTML;assert.ok(html.includes('调用结果待核对'));assert.ok(html.includes('已完成 3 / 10'));
    assert.ok(html.includes('打开这一章'));assert.ok(html.includes('查看审核意见'));
    const run={id:'workspace-run',status:'paused',payload:{operation:'generate',budget:10,max_chapters:10},jobs:[{status:'result_unknown',payload:{usage:{cost:.2}}}]};
    h.routes.set('GET /api/runs',()=>({runs:[run]}));await h.run(`perform('writer-control-run',{dataset:{id:'workspace-run',control:'resume'}})`);
    assert.equal(h.values().budget,'10');assert.ok(h.node('modal').innerHTML.includes('恢复后从中断步骤继续'));
    assert.equal(h.values().confirm_unknown,undefined);assert.ok(!h.requests.some(x=>x.method==='POST'));
    h.setChecked('confirm_unknown',true);h.routes.set('POST /api/runs/control',()=>({status:'running'}));await h.run(`modalSubmit(new FormData(document.querySelector('#modal-form')))`);
    const sent=h.requests.find(x=>x.path==='/api/runs/control');assert.equal(sent.body.run_id,'workspace-run');assert.equal(sent.body.confirm_unknown,true);
    assert.equal(sent.body.budget,10);assert.ok(!h.requests.some(x=>x.path==='/api/runs'&&x.method==='POST'));
    results.push('Interrupted rewriting shows preserved manuscript and review access; resume retains the original batch and requires explicit call confirmation');
  }
  {
    const h=await harness(root,sourcePath),did=Object.keys(h.fixture.drafts)[0],draft=h.fixture.drafts[did];
    h.run(`G.editor={id:'untouched',text:'正在手动编辑'};G.editorKind='draft'`);
    draft.text='<script>bad()</script>她推开了门。';await h.run(`perform('preview-writing-draft',{dataset:{id:${JSON.stringify(did)}}})`);
    assert.equal(h.run('G.editor.id'),'untouched');assert.ok(h.node('modal').innerHTML.includes('最近保存的稿件'));assert.ok(h.node('modal').innerHTML.includes('&lt;script&gt;'));assert.ok(!h.node('modal').innerHTML.includes('<script>'));
    results.push('Previewing an in-flight chapter is read-only, escaped and leaves the current editor in place');
  }
  {
    const h=await harness(root,sourcePath),data=activityFixture(h,'writing'),held=deferred();h.routes.set('GET /api/runs/activity',()=>data);
    h.run(`G.page='writer';renderShell()`);await h.run('updateWriterActivity()');
    h.routes.set('GET /api/runs/activity',()=>held.promise);const old=h.run('updateWriterActivity()');await new Promise(r=>setImmediate(r));
    const newer=structuredClone(data);newer.runs[0].current_job.phase='reviewing';newer.runs[0].current_job.status='reviewing';newer.runs[0].current_job.active_call_stage='reviewing';h.routes.set('GET /api/runs/activity',()=>newer);
    await h.run('updateWriterActivity()');held.resolve(data);await old;
    assert.ok(h.node('writer-activity').innerHTML.includes(`正在审核第 ${newer.runs[0].current_job.chapter.seq} 章`));
    results.push('An older polling response cannot replace a newer chapter stage in the same workspace');
  }
  {
    const h=await harness(root,sourcePath),did=Object.keys(h.fixture.drafts)[0],draft=structuredClone(h.fixture.drafts[did]);
    h.run(`G.editor=structuredClone(${JSON.stringify(draft)});G.editorKind='draft';G.page='styles';G.qualityRun={id:'quality-run',draftId:${JSON.stringify(did)}}`);
    draft.status='accepted';h.routes.set('GET /api/draft',()=>draft);h.routes.set('GET /api/runs',()=>({runs:[{id:'quality-run',jobs:[{status:'completed',payload:{}}]}]}));
    await h.run(`watchQuality('quality-run',${JSON.stringify(did)},true)`);
    assert.equal(h.run('G.page'),'styles');assert.equal(h.run('G.editor'),null);
    assert.ok(!h.requests.some(x=>x.path==='/api/revision'));
    results.push('A quality task finishing in the background does not pull the user away from another page');
  }
  {
    const h=await harness(root,sourcePath),base=structuredClone(h.fixture.snapshot.drafts[0]);
    h.run(`G.snap.state.chapters=[];G.snap.drafts=${JSON.stringify([{
      ...base,draft_variant_count:2,draft_variant_index:1,preferred_draft_id:base.id,chapter_group_id:'plan:same',is_processing:true,processing_phase:'rewriting'
    },{...base,id:'second-candidate',chapter_id:'second-logical-id',draft_variant_count:2,draft_variant_index:2,preferred_draft_id:base.id,chapter_group_id:'plan:same'}])}`);
    const html=h.run('directoryHTML()');assert.equal((html.match(/class="directory-number"/g)||[]).length,1);assert.ok(html.includes('同一章节的 2 份候选稿'));assert.ok(html.includes('second-candidate'));assert.ok(html.includes(base.id));assert.ok(html.includes('重写中'));
    results.push('Two legacy drafts for one planned chapter appear under a single chapter with distinct preserved candidate choices');
  }
  {
    const h=await harness(root,sourcePath),formal=structuredClone(h.fixture.snapshot.state.chapters[0]),base=structuredClone(h.fixture.snapshot.drafts[0]);formal.plan_id='same-plan';
    const alternate={...base,id:'alternate',chapter_id:'alternate-logical',plan_id:'same-plan',formal_chapter_id:formal.id,chapter_group_id:'chapter:'+formal.id};
    h.run(`G.snap.state.chapters=[${JSON.stringify(formal)}];G.snap.drafts=[${JSON.stringify(alternate)}]`);
    const html=h.run('directoryHTML()');assert.equal((html.match(/class="directory-number"/g)||[]).length,1);assert.ok(html.includes('正文 · 已保存'));assert.ok(html.includes('另有 1 份草稿'));assert.ok(html.includes('data-action="view-saved-chapter"'));assert.ok(html.includes('alternate'));
    results.push('A saved chapter has one formal directory entry, with alternate drafts nested below rather than another first chapter');
  }
  {
    const h=await harness(root,sourcePath),rid=Object.keys(h.fixture.revisions)[0];await h.run(`perform('view-saved-chapter',{dataset:{id:${JSON.stringify(rid)}}})`);
    assert.equal(h.run('G.editorKind'),'revision');assert.ok(h.node('chapter-publication').innerHTML.includes('正文 · 已保存'));assert.ok(!h.requests.some(x=>x.path==='/api/drafts'));
    results.push('Viewing saved prose is read-only and creates no editing draft or new review reminder');
  }
  {
    const h=await harness(root,sourcePath),did=Object.keys(h.fixture.drafts)[0];h.fixture.drafts[did].origin_revision_id='saved-revision';await h.run(`loadEditor(${JSON.stringify(did)},'draft')`);
    h.run(`G.editor.has_unpublished_changes=false;G.snap.drafts.find(d=>d.id===${JSON.stringify(did)}).has_unpublished_changes=false;updatePublicationUI()`);assert.ok(h.node('chapter-publication').innerHTML.includes('正文已保存'));
    h.routes.set('POST /api/draft/save',({body})=>({...h.fixture.drafts[did],...body,version:body.version+1,has_unpublished_changes:true}));
    h.run(`G.editor.text+='新修改';markDirty()`);assert.ok(h.node('chapter-publication').innerHTML.includes('草稿已修改'));assert.ok(h.node('save-status').textContent.includes('草稿正在编辑'));
    await h.run('saveEditor()');assert.ok(h.node('save-status').textContent.includes('尚未更新正文'));
    results.push('Editing a saved copy immediately shows an unpublished change; autosave explicitly means draft storage rather than formal publication');
  }
  {
    const h=await harness(root,sourcePath),s=h.fixture.snapshot,volumes=s.state.volumes;
    const chapters=Array.from({length:1200},(_,i)=>({...s.state.chapters[0],id:'chapter-'+(i+1),revision_id:'revision-'+(i+1),seq:i+1,title:'山路记事 '+(i+1),volume_id:volumes[i%2].id}));
    h.fixture.snapshot.state.chapters=chapters;h.fixture.snapshot.drafts=[];
    h.run(`G.snap.state.chapters=${JSON.stringify(chapters)};G.snap.drafts=[];G.page='review';G.reviewState='saved';renderShell()`);
    assert.equal((h.node('review-chapter-list').innerHTML.match(/review-chapter-choice/g)||[]).length,20);assert.ok(h.node('review-chapter-pager').innerHTML.includes('1 / 60'));
    h.listeners.input({target:{id:'review-chapter-search',value:'第837章'}});assert.equal(h.node('review-chapter-count').textContent,'共 1 项');assert.ok(h.node('review-chapter-list').innerHTML.includes('第 837 章'));
    await h.listeners.change({target:{id:'review-volume',value:volumes[1].id}});assert.equal(h.node('review-chapter-count').textContent,'共 0 项');
    h.listeners.input({target:{id:'review-chapter-search',value:''}});await h.listeners.change({target:{id:'review-volume',value:''}});await h.run(`perform('review-page',{dataset:{direction:'1'}})`);assert.ok(h.node('review-chapter-list').innerHTML.includes('第 21 章'));
    results.push('A 1200-chapter review catalog paginates, finds an exact chapter number and filters by volume without a giant selector');
  }
  {
    const h=await harness(root,sourcePath),base=structuredClone(h.fixture.snapshot.drafts[0]),formal=h.fixture.snapshot.state.chapters[0];
    const pending={...base,id:'needs-review',has_unpublished_changes:true},unchanged={...base,id:'unchanged',chapter_id:formal.id,formal_chapter_id:formal.id,has_unpublished_changes:false},alternate={...base,id:'old-alternate',formal_chapter_id:formal.id,has_unpublished_changes:true};
    h.fixture.snapshot.drafts=[pending,unchanged,alternate];h.fixture.drafts['needs-review']=pending;h.fixture.drafts.unchanged=unchanged;h.fixture.drafts['old-alternate']=alternate;
    h.run(`G.snap.drafts=${JSON.stringify([pending,unchanged,alternate])};G.reviewDraft=null;G.page='review';renderShell()`);
    assert.equal(h.node('review-chapter-count').textContent,'共 1 项');assert.ok(h.node('review-chapter-list').innerHTML.includes('needs-review'));assert.ok(!h.node('review-chapter-list').innerHTML.includes('old-alternate'));assert.ok(!h.node('review-chapter-list').innerHTML.includes('unchanged'));
    assert.equal(h.run(`continuationDrafts(${JSON.stringify(base.volume_id)}).length`),1);
    await h.listeners.change({target:{id:'review-state',value:'all'}});assert.ok(h.node('review-chapter-list').innerHTML.includes('old-alternate'));
    results.push('Default review tasks omit unchanged editing copies and backup candidates of already saved chapters while keeping them available in All');
  }
  {
    const h=await harness(root,sourcePath),formal=h.fixture.snapshot.state.chapters[0],d={...structuredClone(h.fixture.snapshot.drafts[0]),status:'accepted',chapter_id:formal.id,review:{issues:[{severity:'must_fix',explanation:'不该作为新待办显示的旧意见'}]}};
    h.run(`G.reviewDraft=${JSON.stringify(d)};G.reviewKind='draft';G.page='review';renderShell()`);
    const html=h.node('review-content').innerHTML;assert.ok(html.includes('正文 · 已保存'));assert.ok(!html.includes('不该作为新待办'));assert.ok(!html.includes('issue-card'));assert.ok(!html.includes('data-action="publish-reviewed"'));
    h.fixture.snapshot.drafts=[];await h.run('G.reviewSyncPromise');h.run(`G.reviewDraft=null;G.reviewState='pending'`);await h.run('updateReviewCenter()');assert.ok(h.node('review-content').innerHTML.includes('当前没有待处理稿件'));
    results.push('A passed and published chapter shows no old review warnings or save-again prompt');
  }
  {
    const h=await harness(root,sourcePath),d=structuredClone(h.fixture.snapshot.drafts[0]);Object.assign(d,{target_chars:100,chars:300,has_unpublished_changes:true});d.review={base_commit:h.fixture.snapshot.branch.head,plan_version:h.fixture.snapshot.state.plan_version,style_version:h.fixture.snapshot.state.style_version,model_checked:true,model_passed:true,issues:[{issue_id:'optional-advice',category:'language',severity:'optional',resolution:'open',rule_ids:[],explanation:'可以自行决定是否采纳的建议'}]};
    h.run(`G.snap.drafts=[${JSON.stringify(d)}];G.reviewDraft=${JSON.stringify(d)};G.reviewKind='draft';G.page='review';renderShell()`);
    assert.ok(h.node('review-content').innerHTML.includes('审核通过 · 待存正文'));assert.ok(h.node('review-content').innerHTML.includes('保存正文'));assert.ok(h.node('review-content').innerHTML.includes('可以自行决定是否采纳的建议'));
    results.push('A passed but unpublished draft permits optional edits and keeps its independent save action');
  }
  {
    const h=await harness(root,sourcePath),did=Object.keys(h.fixture.drafts)[0],held=deferred();h.run(`G.page='review';renderShell()`);h.routes.set('GET /api/draft',()=>held.promise);
    const old=h.run(`chooseReviewChapter(${JSON.stringify(did)},'draft')`);await new Promise(r=>setImmediate(r));
    h.routes.set('GET /api/draft',()=>({...h.fixture.drafts[did],id:'new-choice',title:'新的选择'}));await h.run(`chooseReviewChapter('new-choice','draft')`);
    held.resolve(h.fixture.drafts[did]);await old;assert.equal(h.run('G.reviewDraft.id'),'new-choice');assert.ok(h.node('review-content').innerHTML.includes('新的选择'));
    results.push('A late review selection response cannot replace a more recently selected chapter');
  }
  {
    const h=await harness(root,sourcePath),did=Object.keys(h.fixture.drafts)[0];await h.run(`loadEditor(${JSON.stringify(did)},'draft')`);
    h.run(`G.reviewKind='saved';G.reviewSelection={id:'previous-saved-revision',kind:'saved'};G.reviewState='saved'`);
    await h.run(`perform('review-current-report',{dataset:{}})`);assert.equal(h.run('G.reviewKind'),'draft');assert.equal(h.run('G.reviewState'),'pending');assert.ok(!h.node('review-content').innerHTML.includes('正文已保存，当前没有待处理'));
    results.push('Opening a new draft report resets an old Saved filter and never hides unpublished work as already saved');
  }
  {
    const h=await harness(root,sourcePath);h.run('modelSettings()');const html=h.node('modal').innerHTML;
    const input=html.match(/<input[^>]*name="review_retry_limit"[^>]*>/)?.[0];assert.ok(input);assert.ok(input.includes('min="0"'));assert.ok(!/\smax=/.test(input));assert.ok(html.includes('重审调用计入原批次预算'));
    h.setForm({review_retry_limit:4,review_max_output_tokens:87000});h.routes.set('POST /api/provider',({body})=>({...body,configured:true}));await h.run(`modalSubmit(new FormData(document.querySelector('#modal-form')))`);
    const sent=h.requests.find(x=>x.path==='/api/provider'&&x.method==='POST');assert.equal(sent.body.review_retry_limit,'4');assert.equal(sent.body.review_max_output_tokens,'87000');
    results.push('Review retry count is editable, can be zero, has no application ceiling and leaves token settings independent');
  }
  {
    const h=await harness(root,sourcePath);await h.run('modelSettings()');const html=h.node('modal').innerHTML;
    for(const name of ['network_retry_limit','network_retry_delay']){
      const input=html.match(new RegExp('<input[^>]*name="'+name+'"[^>]*>'))?.[0];assert.ok(input);assert.ok(!/\smax=/.test(input));
    }
    assert.equal(h.values().network_retry_limit,'2');assert.equal(h.values().network_retry_delay,'3');assert.ok(html.includes('估算费用'));
    h.setForm({network_retry_limit:5,network_retry_delay:.5});h.routes.set('POST /api/provider',({body})=>({...body,configured:true}));
    await h.run(`modalSubmit(new FormData(document.querySelector('#modal-form')))`);
    const sent=h.requests.find(x=>x.path==='/api/provider'&&x.method==='POST');assert.equal(sent.body.network_retry_limit,'5');assert.equal(sent.body.network_retry_delay,'0.5');
    results.push('Network reconnect settings default to two retries and three seconds, remain editable, and explain estimated unknown usage');
  }
  {
    const h=await harness(root,sourcePath),data=activityFixture(h,'rewriting');
    data.runs[0].current_job.network_retry={count:1,limit:2,status:'reconnecting',stage:'rewriting',delay_seconds:3};
    data.runs[0].current_job.active_call_stage=null;h.routes.set('GET /api/runs/activity',()=>data);
    h.run(`G.page='writer';renderShell()`);await h.run('updateWriterActivity()');
    const n=data.runs[0].current_job.chapter.seq,html=h.node('writer-activity').innerHTML;
    assert.ok(html.includes(`正在重试第 ${n} 章的修改 · 1 / 2`));assert.ok(html.includes('3 秒后自动重连'));assert.ok(!html.includes('需要处理，已暂停'));
    data.runs[0].current_job.network_retry.status='requesting';await h.run('updateWriterActivity()');
    assert.ok(h.node('writer-activity').innerHTML.includes('已重新请求当前步骤'));
    results.push('The workbench shows reconnect count and current chapter stage while preserving normal pause and cancel controls');
  }
  {
    const h=await harness(root,sourcePath),data=activityFixture(h,'reviewing');data.runs[0].current_job.review_retry={count:1,limit:2,status:'retrying'};
    h.routes.set('GET /api/runs/activity',()=>data);h.run(`G.page='writer';renderShell()`);await h.run('updateWriterActivity()');
    assert.ok(h.node('writer-activity').innerHTML.includes('正在重新审核'));assert.ok(h.node('writer-activity').innerHTML.includes('第 1 / 2 次'));assert.ok(h.node('writer-activity').innerHTML.includes('已写正文保留'));
    data.runs[0].current_job.review_retry.reason_kind='review_schema';await h.run('updateWriterActivity()');
    assert.ok(h.node('writer-activity').innerHTML.includes('审核报告字段格式有误'));assert.ok(h.node('writer-activity').innerHTML.includes('本次仅重试审核'));assert.ok(!h.node('writer-activity').innerHTML.includes('原句未匹配'));
    data.runs[0].current_job.review_retry.status='succeeded';await h.run('updateWriterActivity()');assert.ok(!h.node('writer-activity').innerHTML.includes('正在重新审核'));
    results.push('The workbench shows automatic review retries and their count without claiming the chapter is being rewritten');
  }
  {
    const h=await harness(root,sourcePath);h.run(`G.page='settings';renderShell()`);
    assert.equal(h.node('prose-prompt').value,h.fixture.snapshot.prose_policy.default_prompt);assert.equal(h.node('prose-enabled').checked,true);
    for(const kind of ['prose','language','planning','emotion','review','memory','revision']){
      const count=Array.from(h.fixture.snapshot[kind+'_policy'].prompt).length.toLocaleString('zh-CN');
      assert.ok(h.node('main').innerHTML.includes(`id="${kind}-prompt-count">${count} 字符`));
    }
    assert.ok(h.node('main').innerHTML.indexOf('去 AI 味提示词')<h.node('main').innerHTML.indexOf('模型分工'));
    assert.ok(!h.node('main').innerHTML.includes('始终生效'));assert.equal(h.requests.filter(x=>x.method==='POST').length,0);
    results.push('Settings shows the full editable default prose prompt first and makes no model call or save merely by opening it');
  }
  {
    const h=await harness(root,sourcePath),owner=h.run('scope()'),base=h.run('head()');h.run(`G.page='settings';renderShell()`);
    const prompt='按人物动作叙述，少作解释。📖\n保留原样 </textarea><script>bad()</script>';
    h.node('prose-prompt').value=prompt;h.listeners.input({target:h.node('prose-prompt')});
    assert.ok(h.node('prose-prompt-count').textContent.startsWith(Array.from(prompt).length.toLocaleString('zh-CN')+' 字符'));
    h.routes.set('POST /api/mutate',({body})=>{applyProseFixture(h,body.data);return {head:h.fixture.snapshot.branch.head};});
    await h.listeners.submit({preventDefault(){},target:h.node('prose-policy-form')});
    const sent=h.requests.find(x=>x.path==='/api/mutate');assert.equal(sent.body.op,'prose_policy');assert.equal(sent.body.data.prompt,prompt);assert.equal(sent.body.data.enabled,true);assert.equal(sent.body.expected_head,base);assert.equal(sent.body.project_id,owner.project_id);assert.equal(sent.body.branch_id,owner.branch_id);
    assert.ok(h.node('prose-policy-status').textContent.includes('已保存'));h.run('renderShell()');assert.ok(h.node('main').innerHTML.includes('&lt;script&gt;'));assert.ok(!h.node('main').innerHTML.includes('<script>bad()'));
    assert.ok(!h.requests.some(x=>x.path==='/api/provider'&&x.method==='POST'));
    results.push('Prose form saves exact multiline author text to the correct work with escaped rendering and leaves model connection settings alone');
  }
  {
    const h=await harness(root,sourcePath);h.run(`G.page='settings';renderShell()`);h.routes.set('POST /api/mutate',({body})=>{applyProseFixture(h,body.data);return {head:h.fixture.snapshot.branch.head};});
    h.node('prose-prompt').value='使用朴素口语';h.node('prose-enabled').checked=false;await h.listeners.change({target:h.node('prose-enabled')});await h.listeners.submit({preventDefault(){},target:h.node('prose-policy-form')});
    assert.equal(h.requests.find(x=>x.path==='/api/mutate').body.data.enabled,false);assert.ok(h.node('prose-policy-status').textContent.includes('已关闭'));
    const before=h.requests.filter(x=>x.method==='POST').length;await h.run(`perform('reset-prose-prompt',{dataset:{}})`);assert.equal(h.node('prose-prompt').value,h.fixture.snapshot.prose_policy.default_prompt);assert.equal(h.node('prose-enabled').checked,true);assert.equal(h.requests.filter(x=>x.method==='POST').length,before);assert.equal(h.run('G.snap.prose_policy.enabled'),false);
    assert.ok(h.node('prose-prompt-count').textContent.startsWith(Array.from(h.fixture.snapshot.prose_policy.default_prompt).length.toLocaleString('zh-CN')+' 字符'));
    h.node('prose-prompt').value='';h.listeners.input({target:h.node('prose-prompt')});await h.listeners.submit({preventDefault(){},target:h.node('prose-policy-form')});
    assert.ok(h.node('prose-prompt-count').textContent.startsWith('0 字符'));
    assert.equal(h.requests.filter(x=>x.path==='/api/mutate').at(-1).body.data.prompt,'');assert.ok(h.node('prose-policy-status').textContent.includes('当前为空白'));
    results.push('The prose policy can be disabled or cleared; Restore Default only fills the form until an explicit save');
  }
  {
    const h=await harness(root,sourcePath),held=deferred();h.run(`G.page='settings';renderShell()`);h.node('prose-prompt').value='第一次提交';h.listeners.input({target:h.node('prose-prompt')});h.routes.set('POST /api/mutate',()=>held.promise);
    const pending=h.listeners.submit({preventDefault(){},target:h.node('prose-policy-form')});await new Promise(r=>setImmediate(r));h.node('prose-prompt').value='保存期间继续写的新要求';h.listeners.input({target:h.node('prose-prompt')});h.node('f-model').value='尚未保存的模型名称';applyProseFixture(h,{prompt:'第一次提交',enabled:true});held.resolve({head:h.fixture.snapshot.branch.head});await pending;
    assert.equal(h.node('prose-prompt').value,'保存期间继续写的新要求');assert.equal(h.node('f-model').value,'尚未保存的模型名称');assert.ok(h.node('prose-policy-status').textContent.includes('当前还有未保存'));h.run('renderShell()');assert.equal(h.node('prose-prompt').value,'保存期间继续写的新要求');
    results.push('Saving prose preserves newer typing, unsaved model fields and the current prompt buffer across rerenders');
  }
  {
    const h=await harness(root,sourcePath),held=deferred();h.run(`G.page='settings';renderShell()`);h.node('prose-prompt').value='旧作品的新提示词';h.listeners.input({target:h.node('prose-prompt')});h.routes.set('POST /api/mutate',()=>held.promise);
    const pending=h.listeners.submit({preventDefault(){},target:h.node('prose-policy-form')});await new Promise(r=>setImmediate(r));h.run(`G.project='different-project';G.branch='different-branch';G.snap.prose_policy={prompt:'另一作品的提示词',enabled:true,default_prompt:'默认',configured:true};renderShell()`);held.resolve({head:'old-work-head'});await pending;
    assert.equal(h.node('prose-prompt').value,'另一作品的提示词');assert.equal(h.run('G.snap.prose_policy.prompt'),'另一作品的提示词');
    results.push('A late prose save cannot overwrite the settings form or state of another work');
  }
  {
    const h=await harness(root,sourcePath),draft=reviewFailureFixture(h);h.run(`G.snap.drafts=[];G.reviewDraft=null;G.reviewSelection=null;G.page='tasks'`);
    const before=h.requests.length;await h.run(`navigate('review')`);
    assert.ok(h.requests.slice(before).some(r=>r.path==='/api/state'),'Entering review must refresh draft records even if the formal head has not changed');
    assert.equal(h.run('G.reviewDraft.id'),draft.id);assert.ok(h.node('review-content').innerHTML.includes('剂量前后需要核对'));assert.equal(h.run('G.snap.branch.head'),h.fixture.snapshot.branch.head);
    assert.ok(!h.requests.slice(before).some(r=>r.method==='POST'));
    results.push('Entering review refreshes same-head background drafts, selects the pending report and shows stored issues without a model call');
  }
  {
    const h=await harness(root,sourcePath),draft=reviewFailureFixture(h),old={...structuredClone(draft),version:draft.version-1,review:null,model_review:null};
    h.run(`G.page='review';G.reviewDraft=${JSON.stringify(old)};G.reviewSelection={id:${JSON.stringify(draft.id)},kind:'draft'};G.reviewFilter='must_fix';renderShell()`);await h.run('G.reviewSyncPromise');
    assert.equal(h.run('G.reviewDraft.version'),draft.version);assert.equal(h.run('G.reviewFilter'),'must_fix');assert.ok(h.node('review-content').innerHTML.includes('剂量前后需要核对'));
    draft.version++;draft.review.issues[0].explanation='后台重审后的最新意见';draft.review.created_at='2026-11-09T08:12:00Z';h.fixture.drafts[draft.id]=draft;h.fixture.snapshot.drafts=[structuredClone(draft)];
    await h.run('updateReviewCenter()');assert.ok(h.node('review-content').innerHTML.includes('后台重审后的最新意见'));
    results.push('Review polling reloads a newer draft report without a head change while preserving the selected severity filter');
  }
  {
    const h=await harness(root,sourcePath),draft=reviewFailureFixture(h),data=activityFixture(h,'reviewing');data.runs[0].current_job.chapter.draft_id=draft.id;
    h.run(`G.writerActivity=${JSON.stringify(data)};G.reviewDraft=${JSON.stringify(draft)};G.reviewSelection={id:${JSON.stringify(draft.id)},kind:'draft'};G.page='review';renderShell()`);await h.run('G.reviewSyncPromise');
    assert.ok(h.node('review-content').innerHTML.includes('剂量前后需要核对'));assert.ok(!h.node('review-content').innerHTML.includes('模型正在处理这份草稿'));
    results.push('A stale Running state cached by the workbench cannot hide the stored review of an actually stopped task');
  }
  {
    const h=await harness(root,sourcePath),draft=reviewFailureFixture(h);h.run(`G.reviewQuery='另一个标题';G.reviewVolume='old-volume';G.reviewState='saved';G.reviewFilter='optional';G.page='tasks'`);
    const run={id:'paused-with-review',status:'paused',engine:'api',mode:'automatic',operation:'generate',payload:{max_chapters:1},jobs:[{seq:1,status:'blocked',phase:'reviewing',chapter:{seq:1},payload:{draft_id:draft.id},error:{code:'MODEL_REVIEW_FAILED',message:'审核意见已保存'}}]};
    assert.ok(h.run(`runJobHTML(${JSON.stringify(run.jobs[0])},${JSON.stringify(run)})`).includes('查看审核意见'));
    await h.run(`perform('open-review-report',{dataset:{id:${JSON.stringify(draft.id)}}})`);
    assert.equal(h.run('G.page'),'review');assert.equal(h.run('G.reviewDraft.id'),draft.id);assert.equal(h.run('G.reviewQuery'),'');assert.equal(h.run('G.reviewVolume'),'');assert.equal(h.run('G.reviewState'),'pending');assert.ok(h.node('review-content').innerHTML.includes('剂量前后需要核对'));
    assert.ok(!h.requests.some(r=>r.method==='POST'));
    results.push('A paused task links directly to its exact saved review and clears unrelated book, status, search and severity filters without rerunning it');
  }
  {
    const h=await harness(root,sourcePath),draft=reviewFailureFixture(h),held=deferred();h.run(`G.page='review';renderShell()`);await h.run('G.reviewSyncPromise');
    h.routes.set('GET /api/state',()=>held.promise);const pending=h.run('updateReviewCenter()');await new Promise(r=>setImmediate(r));
    h.run(`G.project='another-project';G.branch='another-branch';G.page='settings'`);h.node('main').innerHTML='另一作品的设置';held.resolve(h.fixture.snapshot);await pending;
    assert.equal(h.node('main').innerHTML,'另一作品的设置');assert.equal(h.run('G.page'),'settings');
    results.push('A late review synchronization cannot replace another project, branch or page');
  }
  {
    const h=await harness(root,sourcePath);h.run(`G.snap.drafts=[];G.reviewDraft=null;G.page='review'`);h.routes.set('GET /api/state',()=>{throw new Error('审核记录连接暂时中断');});h.run('renderShell()');await h.run('G.reviewSyncPromise');
    assert.ok(h.node('review-sync-status').textContent.includes('暂未同步'));assert.ok(!h.node('review-content').innerHTML.includes('当前没有待处理稿件'));
    const draft=reviewFailureFixture(h);h.routes.delete('GET /api/state');await h.run(`perform('refresh-review',{dataset:{}})`);assert.equal(h.run('G.reviewDraft.id'),draft.id);assert.ok(h.node('review-content').innerHTML.includes('剂量前后需要核对'));
    results.push('A failed review synchronization shows an unavailable state rather than an empty clean slate and an explicit refresh recovers the report');
  }
  {
    const h=await harness(root,sourcePath),draft=reviewFailureFixture(h);h.run(`G.page='review';G.reviewState='saved';G.reviewQuery='旧标题';G.reviewVolume='old-volume';renderShell()`);await h.run('G.reviewSyncPromise');
    assert.ok(h.node('review-sync-status').textContent.includes('1 份已有审核意见'));
    await h.run(`perform('review-show-pending',{dataset:{}})`);assert.equal(h.run('G.reviewState'),'pending');assert.equal(h.run('G.reviewQuery'),'');assert.equal(h.run('G.reviewVolume'),'');assert.equal(h.run('G.reviewDraft.id'),draft.id);assert.ok(h.node('review-content').innerHTML.includes('最近审核结果'));assert.ok(h.node('review-content').innerHTML.includes('1 条意见'));
    results.push('A Saved or stale search filter still reports the pending review count and can return directly to stored issues with one action');
  }
  {
    const h=await harness(root,sourcePath);h.run(`G.page='settings';renderShell()`);const html=h.node('main').innerHTML;
    assert.ok(html.includes('贯穿构思、规划、写作与修改'));assert.ok(html.includes('审核对照同一套当前要求'));assert.ok(html.includes('成稿语言规则'));assert.ok(html.includes('精确词项由本地检查'));
    h.run('editStyle()');assert.ok(h.node('modal').innerHTML.includes('每行一个'));assert.ok(h.node('modal').innerHTML.includes('留空时由模型按规则描述'));assert.ok(h.node('modal').innerHTML.includes('规则用于写完后的第一层语言审核'));
    results.push('Settings distinguishes creation guidance from post-writing language rules and explains semantic checks and multiple exact terms');
  }
  {
    const h=await harness(root,sourcePath),draft=layeredReportFixture(h);h.run(`G.page='review';G.reviewLayerFilter='all';renderShell()`);await h.run('G.reviewSyncPromise');const html=h.node('review-content').innerHTML;
    assert.ok(html.indexOf('1. 语言表达')<html.indexOf('2. 人物与场景'));assert.ok(html.includes('第一优先'));assert.ok(html.indexOf('语言句法问题')<html.indexOf('人物动机问题'));assert.ok(html.indexOf('人物动机问题')<html.indexOf('事实衔接问题'));assert.ok(!html.includes('此为旧版综合审核'));
    await h.run(`perform('review-layer-filter',{dataset:{id:'language'}})`);const filtered=h.node('review-content').innerHTML;assert.ok(filtered.includes('语言句法问题'));assert.ok(!filtered.includes('人物动机问题'));assert.ok(!filtered.includes('事实衔接问题'));
    results.push('New reports show language as the first layer, group language issues first, and let the author focus on language alone');
  }
  {
    const h=await harness(root,sourcePath),draft=layeredReportFixture(h);h.run(`G.page='review';renderShell()`);await h.run('G.reviewSyncPromise');await h.run(`perform('review-layer-filter',{dataset:{id:'continuity'}})`);await h.run(`perform('review-filter',{dataset:{id:'must_fix'}})`);await h.run('G.reviewSyncPromise');
    assert.ok(h.node('review-content').innerHTML.includes('事实衔接问题'));assert.ok(!h.node('review-content').innerHTML.includes('语言句法问题'));draft.version++;draft.review.issues[0].explanation='新的事实衔接问题';h.fixture.snapshot.drafts=[structuredClone(draft)];h.fixture.drafts[draft.id]=draft;await h.run('updateReviewCenter()');assert.equal(h.run('G.reviewLayerFilter'),'continuity');assert.ok(h.node('review-content').innerHTML.includes('新的事实衔接问题'));
    results.push('Layer and severity filters work together and remain selected when a newer stored report arrives');
  }
  {
    const h=await harness(root,sourcePath);reviewFailureFixture(h);h.run(`G.page='review';G.reviewLayerFilter='all';renderShell()`);await h.run('G.reviewSyncPromise');const html=h.node('review-content').innerHTML;assert.ok(html.includes('此为旧版综合审核'));assert.ok(html.includes('未单列结论'));assert.ok(html.includes('剂量前后需要核对'));assert.ok(!h.requests.some(r=>r.method==='POST'));
    results.push('Legacy saved reports keep their original issues and are labelled as combined reviews without inventing separate model passes or making a call');
  }
  {
    const h=await harness(root,sourcePath),draft=layeredReportFixture(h);draft.review.layers[0].summary='<img src=x onerror=alert(1)>';h.fixture.snapshot.drafts=[structuredClone(draft)];h.fixture.drafts[draft.id]=draft;h.run(`G.page='review';G.reviewLayerFilter='all';renderShell()`);await h.run('G.reviewSyncPromise');const html=h.node('review-content').innerHTML;assert.ok(html.includes('&lt;img'));assert.ok(!html.includes('<img'));
    results.push('Model layer summaries are escaped before rendering');
  }
  {
    const h=await harness(root,sourcePath);reviewFailureFixture(h);h.run(`G.page='review';renderShell()`);await h.run('G.reviewSyncPromise');
    const status=h.node('review-sync-status'),list=h.node('review-chapter-list'),content=h.node('review-content'),text=status.textContent,writes=status.textWrites.length,listWrites=list.htmlWrites,contentWrites=content.htmlWrites,held=deferred();
    h.routes.set('GET /api/state',()=>held.promise);const pending=h.run('updateReviewCenter()');await new Promise(r=>setImmediate(r));assert.equal(status.textContent,text,'Automatic refresh must keep the last synced status visible');held.resolve(h.fixture.snapshot);await pending;
    assert.equal(status.textWrites.length,writes,'Identical automatic results must not rewrite an aria-live status');assert.equal(list.htmlWrites,listWrites);assert.equal(content.htmlWrites,contentWrites);assert.ok(h.timers.some(t=>t.ms===2000));
    results.push('Unchanged background review polling keeps synced text stable and preserves the existing catalog and report DOM while continuing updates');
  }
  {
    const h=await harness(root,sourcePath);reviewFailureFixture(h);h.run(`G.page='review';renderShell()`);await h.run('G.reviewSyncPromise');const held=deferred();h.routes.set('GET /api/state',()=>held.promise);
    const pending=h.run(`perform('refresh-review',{dataset:{}})`);await new Promise(r=>setImmediate(r));assert.ok(h.node('review-sync-status').textContent.includes('正在同步'));held.resolve(h.fixture.snapshot);await pending;assert.ok(h.node('review-sync-status').textContent.startsWith('已同步'));
    results.push('An explicit refresh still shows its progress and returns to the current synchronized counts');
  }
  {
    const h=await harness(root,sourcePath),draft=reviewFailureFixture(h);h.run(`G.page='review';renderShell()`);await h.run('G.reviewSyncPromise');h.routes.set('GET /api/state',()=>{throw new Error('本地连接断开');});await h.run('updateReviewCenter()');
    const status=h.node('review-sync-status'),errorText=status.textContent,held=deferred();h.routes.set('GET /api/state',()=>held.promise);const retry=h.run('updateReviewCenter()');await new Promise(r=>setImmediate(r));assert.equal(status.textContent,errorText);assert.ok(h.node('review-content').innerHTML.includes('剂量前后需要核对'));
    h.fixture.snapshot.drafts=[];held.resolve(h.fixture.snapshot);await retry;assert.ok(status.textContent.startsWith('已同步'));assert.ok(status.textContent.includes('0 份待处理稿件'));assert.ok(h.node('review-content').innerHTML.includes('当前没有待处理稿件'));
    results.push('A connection error stays visible during quiet retries, then updated counts and content appear when synchronization recovers');
  }
  {
    const h=await harness(root,sourcePath),base=structuredClone(h.fixture.snapshot.drafts[0]);
    const first={...base,id:'restored-first',chapter_id:'chapter-first',seq:1,title:'第一章 骨里有剑',plan_id:'first-plan',formal_chapter_id:null,has_unpublished_changes:true,is_processing:false,review:null,model_review:null,recovery_info:{kind:'restored_original'}};
    const second={...base,id:'preserved-second',chapter_id:'chapter-second',seq:2,title:'第二章 黑风涧',plan_id:null,formal_chapter_id:null,has_unpublished_changes:true,is_processing:false,review:null,model_review:null,recovery_info:{kind:'preserved_unexpected_continuation'}};
    h.fixture.snapshot.state.chapters=[];h.fixture.snapshot.drafts=[first,second];h.fixture.drafts[first.id]=first;h.fixture.drafts[second.id]=second;
    h.run(`G.snap.state.chapters=[];G.snap.drafts=${JSON.stringify([first,second])};G.page='review';renderShell()`);await h.run('G.reviewSyncPromise');
    const html=h.node('review-chapter-list').innerHTML;assert.ok(html.includes('第 1 章'));assert.ok(html.includes('第 2 章'));assert.ok(html.includes('骨里有剑'));assert.ok(html.includes('黑风涧'));assert.ok(html.includes('原稿已恢复'));assert.ok(html.includes('保留的续写稿'));
    await h.run(`chooseReviewChapter('preserved-second','draft')`);assert.ok(h.node('review-content').innerHTML.includes('原章已恢复'));assert.ok(!h.requests.some(r=>r.method==='POST'));
    results.push('A recovered original and its preserved unexpected continuation stay distinct as chapter 1 and 2 with clear status and no automatic publication');
  }
  {
    const h=await harness(root,sourcePath),data=proposalFixture(h);
    await h.run(`perform('view-rewrite-proposal',{dataset:{id:'proposal-test'}})`);
    const html=h.node('modal').innerHTML;
    assert.ok(html.includes('当前原稿'));assert.ok(html.includes('候选修订'));assert.ok(html.includes('采用此修订'));assert.ok(html.includes('保留原稿，收起此修订'));
    assert.ok(html.includes('&lt;script&gt;'));assert.ok(!html.includes('<script>'));assert.ok(html.includes('class="changed"'));assert.ok(!h.requests.some(r=>r.method==='POST'));
    assert.equal(h.run('G.editor.text'),data.source.text);
    results.push('Revision comparison displays escaped original and candidate prose with changed paragraphs and never adopts just by opening');
  }
  {
    const h=await harness(root,sourcePath),data=proposalFixture(h);
    h.routes.set('POST /api/rewrite-proposal/apply',({body})=>{
      assert.equal(body.source_version,data.source.version);assert.equal(body.proposal_version,data.proposal.version);assert.equal(body.expected_head,h.fixture.snapshot.branch.head);
      const updated={...data.source,text:data.proposal.text,version:data.source.version+1,rewrite_proposals:[]};h.fixture.drafts[updated.id]=updated;h.fixture.snapshot.drafts=[updated];return updated;
    });
    await h.run(`viewRewriteProposal('proposal-test')`);await h.run('modalSubmit(new FormData())');
    assert.equal(h.requests.filter(r=>r.method==='POST').length,1);assert.equal(h.run('G.editor.text'),data.proposal.text);assert.ok(!h.requests.some(r=>r.path==='/api/draft/accept'||r.path==='/api/runs'&&r.method==='POST'));
    results.push('Explicit adoption sends both reviewed versions, updates only the editing manuscript and starts no model or publication task');
  }
  {
    const h=await harness(root,sourcePath),data=proposalFixture(h),original=data.source.text;
    h.routes.set('POST /api/rewrite-proposal/discard',()=>{const d={...data.source,rewrite_proposals:[]};h.fixture.drafts[d.id]=d;h.fixture.snapshot.drafts=[d];return d;});
    await h.run(`viewRewriteProposal('proposal-test')`);await h.run(`perform('discard-rewrite-proposal',{dataset:{id:'proposal-test',version:'4'}})`);
    assert.equal(h.run('G.editor.text'),original);assert.equal(h.requests.filter(r=>r.method==='POST').length,1);assert.equal(h.requests.filter(r=>r.method==='POST')[0].path,'/api/rewrite-proposal/discard');
    results.push('Keeping the original only discards the selected proposal and leaves the source text unchanged');
  }
  {
    const h=await harness(root,sourcePath),data=proposalFixture(h);data.can_apply=false;data.reason='原稿已更新，请对照最新稿件。';
    await h.run(`viewRewriteProposal('proposal-test')`);assert.ok(h.node('modal').innerHTML.includes('原稿已更新'));assert.ok(!h.node('modal').innerHTML.includes('采用此修订'));assert.equal(h.run('modalSubmit'),null);
    const held=deferred();h.routes.set('GET /api/rewrite-proposal',()=>held.promise);const late=h.run(`viewRewriteProposal('proposal-test')`);await new Promise(r=>setImmediate(r));h.run(`G.project='different-project';document.querySelector('#modal').innerHTML='other project';`);held.resolve(data);await late;
    assert.equal(h.node('modal').innerHTML,'other project');assert.ok(!h.requests.some(r=>r.method==='POST'));
    results.push('A stale proposal cannot be adopted and a late comparison cannot open in a different project');
  }
  {
    const h=await harness(root,sourcePath),data=proposalFixture(h);h.run(`G.page='review';renderShell()`);await h.run('G.reviewSyncPromise');
    assert.ok(h.node('review-content').innerHTML.includes('本章候选修订'));assert.ok(h.node('review-content').innerHTML.includes('对照两稿'));assert.equal(h.run('reviewEntries().filter(d=>d.reviewKind===\'draft\').length'),1);
    const key=h.run('reviewRecordKey(G.reviewDraft)');h.run('G.reviewDraft.rewrite_proposals=[]');assert.notEqual(h.run('reviewRecordKey(G.reviewDraft)'),key);
    results.push('Proposals appear under their original chapter and synchronize independently without creating a duplicate chapter');
  }
  {
    const h=await harness(root,sourcePath),data=proposalFixture(h);data.source.has_unpublished_changes=false;h.fixture.snapshot.drafts=[data.source];h.fixture.drafts[data.source.id]=data.source;
    h.run(`G.snap.drafts=${JSON.stringify([data.source])};G.reviewDraft=${JSON.stringify(data.source)};G.reviewKind='draft';G.page='review';renderReviewContent()`);
    assert.equal(h.run('reviewPendingDraft(G.reviewDraft)'),true);assert.ok(h.node('review-content').innerHTML.includes('候选修订待你确认'));assert.ok(h.node('review-content').innerHTML.includes('对照两稿'));h.run('G.reviewDraft.rewrite_proposals=[]');assert.equal(h.run('reviewPendingDraft(G.reviewDraft)'),false);
    results.push('An unchanged saved manuscript exposes its explicitly requested proposal, then leaves pending work once that proposal is resolved');
  }
  {
    const h=await harness(root,sourcePath);proposalFixture(h);await h.run(`startQuality('review',false)`);assert.ok(h.node('modal').innerHTML.includes('只检查当前正文并保存意见'));assert.ok(!h.node('modal').innerHTML.includes('会重写'));
    await h.run(`startQuality('rewrite',false)`);assert.ok(h.node('modal').innerHTML.includes('AI 修改当前编辑稿'));assert.equal(h.requests.filter(r=>r.method==='POST'&&r.path==='/api/runs').length,0);
    const data=activityFixture(h,'awaiting_accept');Object.assign(data.runs[0],{operation:'rewrite'});Object.assign(data.runs[0].current_job,{proposal_id:'proposal-test',active_call_stage:null});
    const html=h.run(`writerActivityHTML(${JSON.stringify(data)})`);assert.ok(html.includes('候选修订待确认'));assert.ok(html.includes('对照候选修订'));assert.ok(!html.includes('保存并继续'));
    results.push('Review and rewrite dialogs explain distinct effects and a finished proposal offers comparison instead of save-and-continue');
  }
  {
    const h=await harness(root,sourcePath),source=publishFixture(h);h.run(`G.page='writer';renderShell()`);
    const html=h.node('main').innerHTML;assert.ok(html.includes('>审核</button>'));assert.ok(html.includes('AI 修改'));assert.ok(html.includes('>保存正文</button>'));assert.ok(!html.includes('审核并保存'));
    await h.run(`perform('accept-draft',{dataset:{}})`);
    const posts=h.requests.filter(r=>r.method==='POST');assert.equal(posts.length,1);assert.equal(posts[0].path,'/api/draft/publish');assert.equal(posts[0].body.id,source.id);
    assert.equal(h.run('G.editorKind'),'revision');assert.equal(h.run('G.editor.text'),source.text);assert.ok(h.node('main').innerHTML.includes('保存时审核状态：未审核'));
    results.push('Writer exposes review, candidate and save separately; saving without a configured model publishes exact prose with no review or task request');
  }
  {
    const h=await harness(root,sourcePath),source=publishFixture(h);h.run(`G.page='writer';G.editor.text='尚未自动保存的新内容。';G.dirty=true;G.editEpoch++;`);
    await h.run('acceptDialog()');const posts=h.requests.filter(r=>r.method==='POST');assert.deepEqual(posts.map(r=>r.path),['/api/draft/save','/api/draft/publish']);
    assert.equal(posts[1].body.version,source.version+1);assert.equal(h.run('G.editor.text'),'尚未自动保存的新内容。');
    results.push('Save manuscript flushes current typing first and publishes the returned draft version without re-auditing');
  }
  {
    const h=await harness(root,sourcePath),source=publishFixture(h);h.run(`G.page='review';G.reviewDraft=${JSON.stringify(source)};G.reviewKind='draft';renderShell()`);await h.run('G.reviewSyncPromise');
    const html=h.node('review-content').innerHTML;assert.ok(html.includes('>审核</button>'));assert.ok(html.includes('>AI 修改</button>'));assert.ok(html.includes('>保存正文</button>'));
    await h.run(`perform('publish-reviewed',{dataset:{}})`);assert.equal(h.requests.filter(r=>r.method==='POST').length,1);assert.equal(h.requests.find(r=>r.method==='POST').path,'/api/draft/publish');
    assert.equal(h.run('G.page'),'review');assert.equal(h.run('G.reviewKind'),'saved');assert.ok(h.node('review-content').innerHTML.includes('保存时审核状态：未审核'));
    results.push('Review center saves the selected prose directly, stays on the page and displays saved and reviewed as separate states');
  }
  {
    const h=await harness(root,sourcePath),source=publishFixture(h),held=deferred();h.routes.set('POST /api/draft/publish',()=>held.promise);h.run(`G.page='writer';renderShell()`);
    const saving=h.run('acceptDialog()');await new Promise(r=>setImmediate(r));assert.equal(h.node('chapter-body').readOnly,true);
    await h.run('acceptDialog()');assert.equal(h.requests.filter(r=>r.path==='/api/draft/publish').length,1);
    h.run(`G.project='another-project';G.editor={id:'other',text:'另一本书的稿子'};G.editorKind='draft';`);held.resolve({head:'saved',revision_id:'saved-revision'});await saving;
    assert.equal(h.run('G.editor.text'),'另一本书的稿子');assert.equal(h.run('G.publishing'),null);
    results.push('Publication prevents double submission and typing during save, and a late response cannot replace another project editor');
  }
  {
    const h=await harness(root,sourcePath),source=publishFixture(h);h.run(`G.provider.configured=true;G.page='writer'`);h.routes.set('POST /api/runs',()=>({run_id:'review-only',status:'running'}));
    await h.run(`startQuality('review')`);await h.run(`modalSubmit(new FormData(document.querySelector('#modal-form')))`);
    const call=h.requests.find(r=>r.path==='/api/runs'&&r.method==='POST');assert.equal(call.body.operation,'review');assert.equal(call.body.mode,'collaborative');assert.ok(!h.requests.some(r=>r.path==='/api/draft/publish'));
    const activity=activityFixture(h,'completed');Object.assign(activity.runs[0],{operation:'review',mode:'automatic'});activity.runs[0].current_job.active_call_stage=null;
    const phase=h.run(`writingActivityPhase(${JSON.stringify(activity.runs[0])})`);assert.ok(phase.detail.includes('正文由你单独保存'));assert.ok(!phase.detail.includes('已保存。'));
    results.push('The review action requests findings only and legacy automatic review progress never claims manuscript publication');
  }
  {
    const h=await harness(root,sourcePath),d=reviewFailureFixture(h);d.rewrite_proposals=[];h.fixture.drafts[d.id]=d;h.fixture.snapshot.drafts=[d];
    h.run(`G.editor=${JSON.stringify(d)};G.editorKind='draft';G.dirty=false;G.page='writer'`);
    h.routes.set('POST /api/runs',()=>({run_id:'targeted',status:'running'}));
    await h.run(`startQuality('rewrite',{repair:true})`);assert.ok(h.node('modal').innerHTML.includes('选择本次要修改的问题'));assert.ok(h.node('modal').innerHTML.includes('修改一次'));
    await h.run(`modalSubmit(new FormData(document.querySelector('#modal-form')))`);
    const call=h.requests.find(r=>r.path==='/api/runs'&&r.method==='POST');assert.equal(call.body.rewrite_mode,'issues');assert.ok(call.body.issue_ids.length);assert.equal(call.body.draft_id,d.id);
    assert.ok(!h.requests.some(r=>r.path==='/api/draft/publish'));
    results.push('Fix review issues submits explicit issue IDs and leaves publication independent');
  }
  {
    const h=await harness(root,sourcePath),data=proposalFixture(h);data.proposal.review={issues:[{issue_id:'remain',category:'language',severity:'review',explanation:'仍有空泛概括',source_spans:[{quote:'她站在门边。'}],resolution:'open'}]};
    data.proposal.repair_targets=data.proposal.review.issues;data.proposal.model_review={repair_checks:[{issue_id:'remain',resolved:false,explanation:'还需调整',quote:'她站在门边。'}]};
    data.proposal.repair_history=[{edits:[{before:'原句<script>',after:'新句',explanation:'去掉概括'}]}];
    await h.run(`viewRewriteProposal('proposal-test')`);assert.ok(h.node('modal').innerHTML.includes('已解决 0 / 1'));assert.ok(h.node('modal').innerHTML.includes('继续修改未解决问题'));assert.ok(h.node('modal').innerHTML.includes('&lt;script&gt;'));
    await h.run(`perform('repair-proposal',{dataset:{id:'proposal-test'}})`);h.routes.set('POST /api/runs',()=>({run_id:'continue-fix',status:'running'}));await h.run(`modalSubmit(new FormData(document.querySelector('#modal-form')))`);
    const call=h.requests.find(r=>r.path==='/api/runs'&&r.method==='POST');assert.equal(call.body.proposal_id,data.proposal.id);assert.equal(call.body.proposal_version,data.proposal.version);
    results.push('Candidate comparison shows original issue resolution and continues the same candidate with its exact version');
  }
  {
    const h=await harness(root,sourcePath);h.fixture.snapshot.memory_status={chapters:8,passages:55,facts:13,settings:{recent_chapters:3,passage_limit:12,fact_limit:60,context_chars:18000}};
    h.fixture.snapshot.automatic_memories=[{id:'auto1',kind:'passage',automatic:true,text:'旧井藏着玉佩',chapter_seq:1,chapter_title:'旧井',source:{revision_id:'old',quote:'旧井藏着玉佩'}}];
    await h.run(`refresh();`);h.run(`G.page='memory';renderShell()`);assert.ok(h.node('main').innerHTML.includes('自动记忆已开启'));assert.ok(h.node('main').innerHTML.includes('旧井藏着玉佩'));assert.ok(!h.node('main').innerHTML.includes('确认为记忆'));
    await h.run(`perform('memory-settings',{dataset:{}})`);assert.ok(!/max="/.test(h.node('modal').innerHTML));h.setForm({context_chars:240000});
    h.routes.set('POST /api/mutate',({body})=>{assert.equal(body.op,'memory_settings');assert.equal(body.data.context_chars,240000);return {head:'same'};});await h.run(`modalSubmit(new FormData(document.querySelector('#modal-form')))`);
    results.push('Memory records display automatically and recall budgets are editable without an application ceiling');
  }
  {
    const h=await harness(root,sourcePath),s=h.fixture.snapshot.state,v=s.volumes[2];
    Object.assign(v,{summary:'追查灵脉',opening:'承接前卷盟书',turning_point:'发现内鬼',ending:'渡口对质',handoff:'进入白塔'});s.contract.story_outline='由旧案追到山门';s.contract.ending='解开盟约';s.plans[0].bridge_from='接过证词';s.plans[0].result='确定十二日路程';s.plans[0].next_hook='次日北行';
    const planned=h.fixture.snapshot.chapter_planning?.find(e=>e.plan_id===s.plans[0].id);if(planned)Object.assign(planned.plan,s.plans[0]);
    h.run(`G.snap=${JSON.stringify(h.fixture.snapshot)};G.volume=${JSON.stringify(v.id)};G.plannerChapterKey=${JSON.stringify('chapter:'+(planned?.chapter_id||''))};G.page='planner';renderShell()`);
    const html=h.node('main').innerHTML;for(const text of ['全书走向','卷与卷的承接','章节如何一步步推进','剧情单元','接过证词','确定十二日路程','进入白塔'])assert.ok(html.includes(text),text);
    await h.run(`editVolume(${JSON.stringify(v.id)})`);assert.equal(h.values().handoff,'进入白塔');assert.equal(h.values().turning_point,'发现内鬼');
    await h.run(`editPlan(${JSON.stringify(s.plans[0].id)})`);assert.equal(h.values().next_hook,'次日北行');assert.equal(h.values().bridge_from,'接过证词');
    results.push('Planning workspace renders and edits whole-book, volume, unit and chapter transitions');
  }
  {
    const h=await harness(root,sourcePath);h.routes.set('GET /api/context',()=>({story_planning:{plan_version:9,book:{story_outline:'明确传入的全书安排'},volume_sequence:[],current_volume:{title:'北境卷'},current_chapter_plan:{title:'夜话',goal:'本章传入目标'},chapter_sequence:[]},manifest:[],memory_retrieval:{selected_facts:0,selected_passages:0,chars:0}}));
    await h.run(`previewPlanningContext('plan_next')`);assert.ok(h.node('modal').innerHTML.includes('明确传入的全书安排'));assert.ok(h.node('modal').innerHTML.includes('本章传入目标'));assert.equal(h.requests.filter(r=>r.method==='POST').length,0);
    const held=deferred();h.routes.set('GET /api/context',()=>held.promise);const pending=h.run(`previewPlanningContext('plan_next')`);await new Promise(r=>setImmediate(r));h.run(`G.project='other';closeModal()`);held.resolve({story_planning:{book:{story_outline:'迟到的旧书'}}});await pending;assert.ok(!h.node('modal').innerHTML.includes('迟到的旧书'));
    results.push('Planning previews use the backend context without a model call and discard cross-project late responses');
  }
  {
    const h=await harness(root,sourcePath),data=proposalFixture(h);h.run(`G.editor.planning_context={plan_version:2,book:{story_outline:'生成时的旧规划'},volume_sequence:[],current_chapter_plan:{},chapter_sequence:[]};G.snap.state.contract.story_outline='后来改的新规划'`);
    await h.run('contextEvidence()');assert.ok(h.node('modal').innerHTML.includes('生成时的旧规划'));assert.ok(!h.node('modal').innerHTML.includes('后来改的新规划'));
    results.push('Manuscript context shows the frozen planning receipt rather than later edits');
  }
  {
    const h=await harness(root,sourcePath),d=reviewFailureFixture(h);h.run(`G.editor=${JSON.stringify(d)};G.editorKind='draft';G.page='writer';G.dirty=false`);
    h.routes.set('POST /api/runs',()=>({run_id:'edit-once',status:'running'}));
    await h.run(`startQuality('rewrite')`);h.setForm({rewrite_note:'增加拆信动作'});await h.run(`modalSubmit(new FormData(document.querySelector('#modal-form')))`);
    const call=h.requests.find(r=>r.method==='POST'&&r.path==='/api/runs');assert.equal(call.body.delivery,'editor');assert.equal(call.body.rewrite_note,'增加拆信动作');assert.deepEqual(call.body.issue_ids,['medicine-dose']);
    assert.ok(!h.requests.some(r=>r.path==='/api/draft/publish'||r.path==='/api/rewrite-proposal/apply'));
    results.push('Direct edit sends selected issues plus author additions without candidate adoption or publication');
  }
  {
    const h=await harness(root,sourcePath),d=publishFixture(h);h.run(`G.page='writer';G.provider.configured=true;G.editor.review=null`);h.routes.set('POST /api/runs',()=>({run_id:'custom',status:'running'}));
    await h.run(`startQuality('rewrite')`);h.setForm({rewrite_note:'删掉最后一句总结'});await h.run(`modalSubmit(new FormData(document.querySelector('#modal-form')))`);
    const call=h.requests.find(r=>r.method==='POST'&&r.path==='/api/runs');assert.equal(call.body.delivery,'editor');assert.equal(call.body.rewrite_mode,undefined);
    const activity=activityFixture(h,'completed');Object.assign(activity.runs[0],{operation:'rewrite',delivery:'editor'});const text=h.run(`writingActivityPhase(${JSON.stringify(activity.runs[0])})`);assert.ok(text.text.includes('编辑稿已修改'));assert.ok(!text.detail.includes('下一章'));
    results.push('Custom changes need no prior review and completion never claims auto publication or a next chapter');
  }
  {
    const h=await harness(root,sourcePath),d=publishFixture(h);d.rewrite_history=[{title:d.title,text:'修改前原文'}];h.run(`G.editor=${JSON.stringify(d)};G.page='writer'`);
    h.routes.set('POST /api/draft/undo-ai',({body})=>{assert.equal(body.version,d.version);assert.equal(body.expected_head,d.base_commit);return {...d,text:'修改前原文',version:d.version+1,rewrite_history:[]};});
    await h.run('showEditHistory()');assert.ok(h.node('modal').innerHTML.includes('修改前原文'));assert.ok(!h.requests.some(r=>r.method==='POST'));
    await h.run(`modalSubmit(new FormData(document.querySelector('#modal-form')))`);assert.equal(h.run('G.editor.text'),'修改前原文');assert.equal(h.requests.filter(r=>r.method==='POST').length,1);
    results.push('Undo shows the prior text first and restores only the exact scoped draft version');
  }
  {
    const h=await harness(root,sourcePath);h.run(`G.page='planner';renderShell();editVolume()`);
    for(const field of ['title','summary','opening','turning_point','character_arc','ending','handoff'])assert.ok(h.node('modal').innerHTML.includes(`data-field="${field}"`));
    assert.ok(h.node('modal').innerHTML.includes('添加新卷'));h.setForm({title:'新的第三卷',summary:'未保存方向'});
    h.routes.set('POST /api/mutate',({body})=>{assert.equal(body.op,'volume');assert.equal(body.data.title,'新的第三卷');assert.equal(body.data.id,undefined);assert.equal(body.data.ai_budget,undefined);return {};});
    await h.run(`modalSubmit(new FormData(document.querySelector('#modal-form')))`);
    h.run('editBookPlan()');for(const field of ['story_outline','ending'])assert.ok(h.node('modal').innerHTML.includes(`data-field="${field}"`));
    h.run('editUnit()');assert.ok(h.node('modal').innerHTML.includes('data-field="causal_reason"'));
    h.run('editPlan()');for(const field of ['title','goal','bridge_from','turning_point','result','next_hook','scene_lines'])assert.ok(h.node('modal').innerHTML.includes(`data-field="${field}"`));
    results.push('New volumes and all book, volume, unit and chapter text fields expose individual AI actions');
  }
  {
    const h=await harness(root,sourcePath);h.run(`G.page='planner';editPlan()`);h.setForm({title:'第五章 白塔',goal:'作者新填的调查方向'});
    h.routes.set('POST /api/planning/preview',({body})=>{assert.equal(body.form.goal,'作者新填的调查方向');return {context:{planning_memory_status:{chapters:4,facts:9,text_chars:12000}}};});
    h.routes.set('POST /api/planning/completions',({body})=>{assert.equal(body.field,'next_hook');assert.equal(body.auto_apply,false);assert.equal(body.scope,'chapter');return {id:'field-job'};});
    h.routes.set('GET /api/planning/completions',()=>({status:'completed',output:{fills:[{value:'掌门认出了铜钥匙',reason:'承接白塔调查'}]}}));
    await h.run(`generatePlanningField('next_hook')`);assert.equal(h.values().next_hook,'掌门认出了铜钥匙');assert.equal(h.values().goal,'作者新填的调查方向');assert.equal(h.values().title,'第五章 白塔');
    assert.ok(!h.requests.some(r=>r.path==='/api/mutate'));results.push('Single field generation reads unsaved planning and fills only that field without committing the form');
  }
  {
    const h=await harness(root,sourcePath);h.run(`G.page='planner';editVolume()`);h.setForm({title:'新的卷',summary:'原方向'});
    h.routes.set('POST /api/planning/preview',()=>({context:{planning_memory_status:{chapters:0,facts:0,text_chars:0}}}));h.routes.set('POST /api/planning/completions',()=>({id:'held-field'}));
    const held=deferred();h.routes.set('GET /api/planning/completions',()=>held.promise);const pending=h.run(`generatePlanningField('ending')`);await new Promise(r=>setImmediate(r));h.setForm({summary:'作者改了方向',ending:'自己写的结局'});
    held.resolve({status:'completed',output:{fills:[{value:'旧方向的结局<script>',reason:'旧资料'}]}});await pending;assert.equal(h.values().ending,'自己写的结局');assert.ok(h.node('planning-field-status').innerHTML.includes('&lt;script&gt;'));
    await h.run(`perform('use-planning-field',{dataset:{}})`);assert.equal(h.values().ending,'旧方向的结局<script>');results.push('Typing during generation preserves edits and requires an explicit action to use a late field result');
  }
  {
    const h=await harness(root,sourcePath);h.run(`G.page='planner';editPlan()`);h.routes.set('POST /api/planning/preview',()=>({context:{planning_memory_status:{chapters:0,facts:0,text_chars:0}}}));
    h.routes.set('POST /api/planning/completions',()=>({id:'late'}));const held=deferred();h.routes.set('GET /api/planning/completions',()=>held.promise);
    const pending=h.run(`generatePlanningField('goal')`);await new Promise(r=>setImmediate(r));h.run(`closeModal();editPlan()`);h.setForm({goal:'另一个计划'});held.resolve({status:'completed',output:{fills:[{value:'迟到的旧计划'}]}});await pending;assert.equal(h.values().goal,'另一个计划');results.push('Closed or replaced planning forms discard late responses without altering the new form');
  }
  {
    const h=await harness(root,sourcePath),head=h.fixture.snapshot.branch.head;h.run(`G.page='planner';editBookPlan()`);h.run(`G.snap.branch.head='newer-head'`);h.routes.set('POST /api/mutate',({body})=>{assert.equal(body.expected_head,head);return {};});
    await h.run(`modalSubmit(new FormData(document.querySelector('#modal-form')))`);results.push('A planning form submits its original version so background AI fills cannot be overwritten by stale typing');
  }
  {
    const h=await harness(root,sourcePath);h.run(`G.page='planner'`);const v=h.fixture.snapshot.state.volumes[0];
    h.routes.set('GET /api/planning/preview',()=>({targets:[{owner_title:v.title,label:'结局'}],scope_label:'本卷',target_title:v.title,volume_id:v.id,base_head:h.fixture.snapshot.branch.head,output_tokens_limit:30000,context:{}}));
    h.routes.set('POST /api/planning/completions',({body})=>{assert.equal(body.auto_apply,true);assert.equal(body.target_id,v.id);return {id:'fill'};});
    await h.run(`startPlanningCompletion('volume',${JSON.stringify(v.id)})`);assert.ok(!h.requests.some(r=>r.method==='POST'));await h.run(`modalSubmit(new FormData(document.querySelector('#modal-form')))`);
    assert.equal(h.requests.filter(r=>r.path==='/api/planning/completions'&&r.method==='POST').length,1);results.push('Blank completion previews scope and starts once with explicit auto-fill preference');
  }
  {
    const h=await harness(root,sourcePath);h.run(`G.page='planner';renderShell()`);await new Promise(r=>setImmediate(r));
    const panel=h.node('planning-jobs'),writes=panel.htmlWrites;await h.run('pollPlanningJobs()');assert.equal(panel.htmlWrites,writes);
    h.routes.set('GET /api/planning/preview',()=>({targets:[]}));await h.run(`startPlanningCompletion('book')`);assert.ok(!h.requests.some(r=>r.method==='POST'));results.push('Unchanged planning polling does not flash and a full plan makes no paid request');
  }
  {
    const h=await harness(root,sourcePath),p=h.fixture.snapshot.state.plans[0];
    Object.assign(p,{pacing:'先紧后缓，消化救人的代价',tension_curve:'2→4→2',release:'包扎与分药',payoff:'救回受伤者',next_rhythm:'下一章转入追查',preparation:{chapter_seq:4,reference_status:{chapters:3,facts:12,text_chars:9000}}});
    const planned=h.fixture.snapshot.chapter_planning?.find(e=>e.plan_id===p.id);if(planned)Object.assign(planned.plan,p);
    h.run(`G.snap=${JSON.stringify(h.fixture.snapshot)};G.page='planner';G.volume=${JSON.stringify(p.volume_id)};renderPlanner(document.querySelector('#main'))`);
    assert.ok(h.node('main').innerHTML.includes('本章张弛安排'));assert.ok(h.node('main').innerHTML.includes('包扎与分药'));
    h.run(`editPlan(${JSON.stringify(p.id)})`);assert.equal(h.values().pacing,p.pacing);assert.equal(h.values().tension_curve,p.tension_curve);
    assert.ok(h.node('modal').innerHTML.includes('data-field="next_rhythm"'));
    results.push('Prepared chapter plans show editable rhythm, release, payoff and full-reference receipts with individual AI fields');
  }
  {
    const h=await harness(root,sourcePath);h.run(`G.page='planner';G.volume=S().plans[0].volume_id;G.planningPollTicket=77`);
    const latest=structuredClone(h.fixture.snapshot);latest.branch.head='published-plan-head';latest.state.plans[0].title='刚保存的第四章规划';const planned=latest.chapter_planning?.find(e=>e.plan_id===latest.state.plans[0].id);if(planned){planned.title=latest.state.plans[0].title;planned.plan.title=latest.state.plans[0].title;}
    h.routes.set('GET /api/state',()=>latest);await h.run(`pollPlanningJobs(scope(),77)`);
    assert.equal(h.run('head()'),'published-plan-head');assert.ok(h.node('main').innerHTML.includes('刚保存的第四章规划'));
    results.push('Planning page refreshes a newly published writing plan when the branch changes');
  }
  {
    const h=await harness(root,sourcePath);h.run(`G.page='planner';G.planningPollTicket=78;editPlan(S().plans[0].id)`);
    h.node('f-goal').value='作者还在填写的目标';const before=h.run('head()');
    const latest=structuredClone(h.fixture.snapshot);latest.branch.head='another-new-head';
    h.routes.set('GET /api/state',()=>latest);await h.run(`pollPlanningJobs(scope(),78)`);
    assert.equal(h.run('head()'),before);assert.equal(h.node('f-goal').value,'作者还在填写的目标');
    results.push('Background plan refresh preserves an open unsaved planning form');
  }
  {
    const h=await harness(root,sourcePath),v=h.fixture.snapshot.state.volumes[0];
    const entries=Array.from({length:4},(_,i)=>({key:'chapter:actual-'+(i+1),chapter_id:'actual-'+(i+1),seq:i+1,title:'第'+(i+1)+'章 章节'+(i+1),volume_id:v.id,status:i===3?'draft':'saved',revision_id:i<3?'revision-'+i:null,draft_id:i===3?'draft-four':null,stored:i===0||i===3,source:i===2?'history':'chapter',plan_id:'plan-actual-'+i,plan:{id:'plan-actual-'+i,chapter_id:'actual-'+(i+1),volume_id:v.id,title:'章节'+(i+1),goal:'本章目标'+(i+1),scenes:[],world_start:i,world_end:i+1}}));
    h.fixture.snapshot.chapter_planning=entries;h.run(`G.snap=${JSON.stringify(h.fixture.snapshot)};G.volume=${JSON.stringify(v.id)};G.page='planner';renderPlanner(document.querySelector('#main'))`);
    const html=h.node('main').innerHTML;for(let i=1;i<=4;i++)assert.ok(html.includes('第 '+i+' 章'),i);
    assert.equal(h.run('G.plannerChapterKey'),'chapter:actual-4');assert.equal((html.match(/id="selected-chapter-plan"/g)||[]).length,1);
    await h.run(`perform('select-planning-chapter',{dataset:{id:'chapter:actual-3'}})`);assert.ok(h.node('main').innerHTML.includes('已找回本章留存的细纲'));assert.ok(h.node('main').innerHTML.includes('本章目标3'));
    results.push('Chapter selector contains saved chapters, legacy plans and drafts by real chapter number and shows one selected plan');
    await h.run(`perform('edit-selected-plan',{dataset:{id:'chapter:actual-3'}})`);assert.equal(h.values().goal,'本章目标3');assert.equal(h.values().chapter_id,'actual-3');assert.equal(h.run('G.planningForm.id'),'');
    h.setForm({goal:'作者补充的第三章目标'});h.routes.set('POST /api/mutate',({body})=>{assert.equal(body.data.chapter_id,'actual-3');assert.equal(body.data.id,'plan-actual-2');assert.equal(body.data.goal,'作者补充的第三章目标');return {head:'new-plan-head'};});
    await h.run(`modalSubmit(new FormData(document.querySelector('#modal-form')))`);assert.ok(!h.requests.some(r=>r.path==='/api/draft/save'||r.path==='/api/draft/publish'));
    results.push('Editing a recovered chapter plan preserves its chapter binding and only saves planning fields');
  }
  {
    const h=await harness(root,sourcePath),v=h.fixture.snapshot.state.volumes[0];
    h.fixture.snapshot.chapter_planning=Array.from({length:1200},(_,i)=>({key:'chapter:large-'+i,seq:i+1,title:'长篇第'+(i+1)+'章',volume_id:v.id,status:'saved',stored:false,source:'chapter',plan:{id:'p'+i,title:'长篇第'+(i+1)+'章',goal:'推进'+i,scenes:[]}}));
    h.run(`G.snap=${JSON.stringify(h.fixture.snapshot)};G.volume=${JSON.stringify(v.id)};G.page='planner';G.planQuery='第 1177 章';renderPlanner(document.querySelector('#main'))`);
    assert.equal(h.run('G.plannerChapterKey'),'chapter:large-1176');assert.ok(h.node('main').innerHTML.includes('推进1176'));
    h.run(`G.planQuery='不存在的章节';renderPlanner(document.querySelector('#main'))`);assert.ok(h.node('main').innerHTML.includes('没有匹配的章节或计划'));assert.equal(h.run('G.plannerChapterKey'),null);
    results.push('A 1200 chapter selector searches exact chapter numbers and handles an empty match');
  }
  {
    const h=await harness(root,sourcePath),v=h.fixture.snapshot.state.volumes[0];
    const e={key:'chapter:follow',seq:4,title:'第四章',volume_id:v.id,status:'draft',source:'history',stored:false,draft_id:'d',draft_version:1,plan:{id:'p',title:'第四章',goal:'刚生成的计划',scenes:[]}};
    h.fixture.snapshot.chapter_planning=[e];h.run(`G.snap=${JSON.stringify(h.fixture.snapshot)};G.volume=${JSON.stringify(v.id)};G.page='planner';G.plannerChapterKey='chapter:follow';G.planningPollTicket=81`);
    const latest=structuredClone(h.fixture.snapshot);latest.chapter_planning[0].draft_version=2;latest.chapter_planning[0].plan.goal='任务刚保存的场景安排';h.routes.set('GET /api/state',()=>latest);
    await h.run(`pollPlanningJobs(scope(),81)`);assert.equal(h.run('G.plannerChapterKey'),'chapter:follow');assert.ok(h.node('main').innerHTML.includes('任务刚保存的场景安排'));
    results.push('A draft-only update refreshes chapter planning without changing the selected chapter or requiring a new formal commit');
  }
  {
    const h=await harness(root,sourcePath);delete h.fixture.snapshot.chapter_planning;
    h.run(`G.page='planner';G.volume=S().volumes[0].id;G.planQuery='旧搜索条件';editPlan()`);
    assert.ok(h.node('modal').innerHTML.includes('新建未写章节规划'));assert.equal(h.run('G.planningForm.id'),'');
    h.setForm({title:'雪洞来客',goal:'先铺垫来客的身份，再让主角决定是否开门'});
    let newId;
    h.routes.set('POST /api/mutate',({body})=>{assert.equal(body.op,'plan');newId=body.data.id;assert.match(newId,/^plan_[a-z0-9]+$/i);assert.equal(body.data.chapter_id,undefined);h.fixture.snapshot.state.plans.push(body.data);return {head:'created-plan'};});
    await h.run(`modalSubmit(new FormData(document.querySelector('#modal-form')))`);
    assert.equal(h.run('G.plannerChapterKey'),'plan:'+newId);assert.equal(h.run('G.planQuery'),'');assert.ok(h.node('main').innerHTML.includes('雪洞来客'));
    assert.ok(!h.requests.some(r=>r.method==='POST'&&['/api/runs','/api/drafts','/api/draft/save','/api/draft/publish'].includes(r.path)));
    results.push('Create an unwritten chapter plan beside the selector and select it after saving without starting prose');
  }
  {
    const h=await harness(root,sourcePath);delete h.fixture.snapshot.chapter_planning;
    h.run(`G.page='planner';G.volume=S().volumes[0].id;addChapterPlans()`);h.setForm({count:7});
    h.routes.set('POST /api/mutate',({body})=>{assert.equal(body.op,'plan_batch');assert.equal(body.data.count,7);for(let i=0;i<7;i++)h.fixture.snapshot.state.plans.push({id:'future-'+i,title:'未命名章节',volume_id:body.data.volume_id,goal:'',world_start:0,world_end:0,order:100+i,scenes:[]});return {head:'batch-plan-head'};});
    await h.run(`modalSubmit(new FormData(document.querySelector('#modal-form')))`);assert.equal(h.run('G.plannerChapterKey'),'plan:future-0');
    assert.equal(h.fixture.snapshot.state.plans.filter(p=>p.id.startsWith('future-')).length,7);assert.ok(!h.requests.some(r=>r.path==='/api/runs'&&r.method==='POST'));
    results.push('Bulk create unwritten plans and immediately select the first new plan without starting writing');
  }
  {
    const h=await harness(root,sourcePath);await h.run(`generateDialog(null,'chapters')`);
    for (const name of ['quality_expansions','quality_repairs']) {
      const input=h.node('modal').innerHTML.match(new RegExp('<input[^>]*name="'+name+'"[^>]*>'))?.[0];
      assert.ok(input);assert.ok(!/\smax=/.test(input));assert.ok(input.includes('min="0"'));
    }
    h.setForm({quality_expansions:3,quality_repairs:1234});
    await h.run(`modalSubmit(new FormData(document.querySelector('#modal-form')))`);
    const sent=h.requests.find(x=>x.path==='/api/runs'&&x.method==='POST');
    assert.deepEqual(sent.body.quality_limits,{expansions:3,repairs:1234});
    results.push('Batch creation exposes independent expansion and correction counts without a fixed ceiling');
  }
  {
    const h=await harness(root,sourcePath);h.run(`G.page='tasks';G.runs=[{id:'quality-stop',status:'paused',payload:{operation:'generate',budget:2,quality_limits:{expansions:1,repairs:3}},jobs:[{status:'blocked'}]}]`);
    await h.run(`controlRun('quality-stop','resume')`);assert.equal(h.values().quality_repairs,'3');
    h.setForm({quality_expansions:0,quality_repairs:4});h.routes.set('POST /api/runs/control',()=>({status:'running'}));
    await h.run(`modalSubmit(new FormData(document.querySelector('#modal-form')))`);
    assert.deepEqual(h.requests.find(x=>x.path==='/api/runs/control').body.quality_limits,{expansions:0,repairs:4});
    results.push('Resume keeps the configured counts and submits explicit new correction allowances');
  }
  {
    const h=await harness(root,sourcePath),d=reviewFailureFixture(h);
    d.paused_task={run_id:'quality-stop',error:{code:'MODEL_REVIEW_FAILED',message:'本轮已按问题修改 2 / 2 次，仍有 1 项必改问题。'}};
    h.run(`G.reviewDraft=${JSON.stringify(d)};G.reviewKind='draft';renderReviewContent()`);
    assert.ok(h.node('review-content').innerHTML.includes('2 / 2 次'));
    assert.ok(h.node('review-content').innerHTML.includes('data-id="quality-stop"'));
    const key=h.run('reviewRecordKey(G.reviewDraft)');h.run(`G.reviewDraft.paused_task.error.message='新的暂停原因'`);
    assert.notEqual(h.run('reviewRecordKey(G.reviewDraft)'),key);
    results.push('Review center shows the owning batch pause reason and notices changes without a text edit');
  }
  {
    const h=await harness(root,sourcePath),d=publishFixture(h);
    const first={issue_id:'position',category:'language',severity:'must_fix',explanation:'交代放在哪里',source_spans:[{quote:'他藏好药包。'}]};
    const second={...structuredClone(first),issue_id:'viewpoint',explanation:'遵守视角人物所知'};
    d.repair_targets=[first];d.review={issues:[first,second]};d.model_review=null;
    const ids=Array.from(h.run(`repairIssues(${JSON.stringify(d)}).map(i=>i.issue_id)`));assert.deepEqual(ids,['position','viewpoint']);
    results.push('Different requirements on the same sentence remain individually selectable');
  }
  for(const operation of ['review','rewrite']){
    const h=await harness(root,sourcePath),d=publishFixture(h),held=deferred();
    h.run(`G.provider.configured=true;G.page='writer'`);h.routes.set('GET /api/state',()=>held.promise);
    const pending=h.run(`startQuality('${operation}')`);await new Promise(r=>setImmediate(r));
    const other={...d,id:'other-editor',chapter_id:'other-chapter',title:'另一章'};
    h.run(`G.editor=${JSON.stringify(other)};document.querySelector('#modal').innerHTML='new editor';`);
    held.resolve(h.fixture.snapshot);await pending;
    assert.equal(h.run('G.editor.id'),'other-editor');assert.equal(h.node('modal').innerHTML,'new editor');
    assert.ok(!h.requests.some(r=>r.path==='/api/runs'&&r.method==='POST'));
    results.push('Switching chapters during '+operation+' preparation cannot retarget the action');
  }
  {
    const h=await harness(root,sourcePath),d=publishFixture(h),held=deferred();d.base_commit='old-base';
    h.run(`G.provider.configured=true;G.editor=${JSON.stringify(d)};G.page='writer'`);
    h.routes.set('POST /api/draft/rebase',()=>held.promise);
    const pending=h.run(`startQuality('review')`);await new Promise(r=>setImmediate(r));
    assert.ok(h.requests.some(r=>r.path==='/api/draft/rebase'));
    h.run(`G.editor=${JSON.stringify({...d,id:'other-editor',chapter_id:'other-chapter'})};document.querySelector('#modal').innerHTML='new editor';`);
    held.resolve({...d,version:d.version+1,base_commit:h.fixture.snapshot.branch.head});await pending;
    assert.equal(h.run('G.editor.id'),'other-editor');assert.equal(h.node('modal').innerHTML,'new editor');
    results.push('A late draft rebase cannot restore the previous chapter over the current editor');
  }
  {
    const h=await harness(root,sourcePath),d=publishFixture(h),held=deferred();h.run(`G.provider.configured=true;G.page='writer'`);
    await h.run(`startQuality('review')`);h.setForm({target_chars:d.target_chars+1});
    h.routes.set('POST /api/draft/save',()=>held.promise);h.routes.set('POST /api/runs',()=>({run_id:'unexpected',status:'running'}));
    const pending=h.run(`modalSubmit(new FormData(document.querySelector('#modal-form')))`);await new Promise(r=>setImmediate(r));
    h.run(`G.editor=${JSON.stringify({...d,id:'other-editor',chapter_id:'other-chapter'})};`);
    held.resolve({...d,version:d.version+1,target_chars:d.target_chars+1});await pending;
    assert.equal(h.run('G.editor.id'),'other-editor');assert.ok(!h.requests.some(r=>r.path==='/api/runs'&&r.method==='POST'));
    results.push('Changing chapters during target saving cannot trigger a late paid review');
  }
  {
    const h=await harness(root,sourcePath);publishFixture(h);h.run(`G.provider.configured=true;G.page='writer'`);
    let calls=0;h.routes.set('POST /api/runs',()=>{if(++calls===1)throw new Error('response lost');return {run_id:'same-action',status:'running'};});
    await h.run(`startQuality('review')`);
    await assert.rejects(()=>h.run(`modalSubmit(new FormData(document.querySelector('#modal-form')))`),/response lost/);
    await h.run(`modalSubmit(new FormData(document.querySelector('#modal-form')))`);
    const sent=h.requests.filter(r=>r.path==='/api/runs'&&r.method==='POST');assert.equal(sent.length,2);
    assert.equal(sent[0].body.idempotency_key,sent[1].body.idempotency_key);
    results.push('Retrying a review dialog after a lost response uses the same request identity');
  }
  for(const operation of ['review','rewrite']){
    const h=await harness(root,sourcePath),d=publishFixture(h),held=deferred();d.base_commit='old-base';
    h.run(`G.provider.configured=true;G.editor=${JSON.stringify(d)};G.page='writer'`);
    h.routes.set('POST /api/draft/rebase',()=>held.promise);
    const pending=h.run(`startQuality('${operation}')`);await new Promise(r=>setImmediate(r));
    const typed=d.text+'作者刚写下的新句子。';h.run(`G.editor.text=${JSON.stringify(typed)};G.dirty=true;G.editEpoch=(G.editEpoch||0)+1;document.querySelector('#modal').innerHTML='typing';`);
    held.resolve({...d,version:d.version+1,base_commit:h.fixture.snapshot.branch.head});await pending;
    assert.equal(h.run('G.editor.text'),typed);assert.equal(h.run('G.editor.version'),d.version+1);assert.equal(h.node('modal').innerHTML,'typing');
    h.routes.set('POST /api/draft/save',({body})=>{assert.equal(body.version,d.version+1);assert.equal(body.text,typed);return {...d,...body,version:d.version+2};});
    await h.run('saveEditor()');assert.ok(!h.requests.some(r=>r.path==='/api/runs'&&r.method==='POST'));
    results.push('Typing during '+operation+' rebase preserves new prose and its next save version');
  }
  {
    const h=await harness(root,sourcePath),held=deferred();h.context.sampleRead=held.promise;
    h.routes.set('POST /api/samples/upload',()=>({id:'uploaded',status:'processing'}));
    h.run(`G.page='styles';fileBase64=()=>sampleRead;uploadSample()`);
    const pending=h.run(`modalSubmit({getAll:()=>[{name:'小说.txt',size:100}],get:k=>({category:'language',budget:1}[k]),has:k=>k==='analyze'||k==='apply'})`);
    await new Promise(r=>setImmediate(r));h.run(`closeModal();G.project='another-book';G.branch='another-branch';G.page='writer'`);
    held.resolve('eA==');await pending;
    assert.equal(h.requests.filter(r=>r.path==='/api/samples/upload').length,0);
    assert.equal(h.run('G.page'),'writer');
    results.push('Switching books while reading a sample stops upload before it can target the new book');
  }
  {
    const h=await harness(root,sourcePath),held=deferred(),owner=h.run('scope()');
    h.routes.set('POST /api/samples/upload',()=>held.promise);
    h.run(`G.page='styles';fileBase64=async()=>'eA==';uploadSample()`);
    const pending=h.run(`modalSubmit({getAll:()=>[{name:'一.txt',size:100},{name:'二.txt',size:100}],get:k=>({category:'narrative',budget:1}[k]),has:()=>false})`);
    await new Promise(r=>setImmediate(r));h.run(`closeModal();openModal('新的窗口','正在编辑');G.page='writer'`);
    held.resolve({id:'first',status:'processing'});await pending;
    const uploads=h.requests.filter(r=>r.path==='/api/samples/upload');assert.equal(uploads.length,1);
    assert.equal(uploads[0].body.project_id,owner.project_id);assert.equal(h.run('G.page'),'writer');
    assert.ok(h.node('modal').innerHTML.includes('新的窗口'));
    results.push('Closing a batch upload stops unsent files and its late response leaves the newer view intact');
  }
  {
    const h=await harness(root,sourcePath),owner=h.run('scope()');
    h.routes.set('POST /api/samples/upload',({body})=>({id:body.name,status:'processing'}));
    h.run(`G.page='styles';fileBase64=async()=>'eA==';uploadSample()`);
    await h.run(`modalSubmit({getAll:()=>[{name:'一.txt',size:100},{name:'二.txt',size:100}],get:k=>({category:'character',budget:2}[k]),has:k=>k==='analyze'||k==='apply'})`);
    const uploads=h.requests.filter(r=>r.path==='/api/samples/upload');assert.equal(uploads.length,2);
    assert.ok(uploads.every(r=>r.body.project_id===owner.project_id&&r.body.branch_id===owner.branch_id&&r.body.category==='character'));
    assert.equal(h.run('G.page'),'styles');assert.equal(h.run('G.sampleCategory'),'character');
    results.push('An uninterrupted multi-file upload keeps all files and analysis options in the selected book');
  }
  {
    const h=await harness(root,sourcePath),old=deferred(),fresh=deferred();let call=0;
    h.routes.set('GET /api/samples',()=>++call===1?old.promise:fresh.promise);h.run(`G.page='styles'`);
    const first=h.run('updateSamples()'),second=h.run('updateSamples()');
    const sample={id:'s',name:'新样本.txt',category:'language',status:'uploaded',active:false,chars:10};
    fresh.resolve({samples:[sample]});await second;
    old.resolve({samples:[]});await first;
    assert.equal(h.run('G.samples.length'),1);assert.equal(h.run('G.samples[0].id'),'s');
    results.push('An older sample poll cannot erase a newer list when responses return out of order');
  }
  {
    const h=await harness(root,sourcePath);modelFixture(h);
    h.run(`G.project=null;G.branch=null;G.snap=null;G.page='models';renderShell()`);
    assert.ok(h.node('main').innerHTML.includes('工作分工'));assert.ok(h.node('main').innerHTML.includes('审稿专用'));
    assert.equal((h.node('main').innerHTML.match(/class="model-route"/g)||[]).length,7);
    assert.equal(h.run("taskConfigured('writing')"),true);assert.equal(h.run("G.provider.configured"),false);
    await h.run(`perform('model-add',{dataset:{}})`);assert.ok(h.node('modal').innerHTML.includes('添加 API 连接'));
    results.push('Model management works without a book; seven roles can be configured independently of an empty default API');
  }
  {
    const h=await harness(root,sourcePath),p=modelFixture(h);let sent;
    const native={...p.profiles[0],id:'native',name:'本机 Codex',model:'codex-model',transport:'codex_cli',configured:true,base_url:'codex://local'};
    h.routes.set('POST /api/models',({body})=>{sent=body;return {...p,profiles:[native],default_profile_id:'native'};});
    h.run(`G.project=null;G.branch=null;G.snap=null;G.page='models';renderShell()`);
    await h.run(`perform('model-connect-codex',{dataset:{}})`);
    assert.equal(sent.action,'connect_codex');assert.ok(h.node('main').innerHTML.includes('使用 Codex 账户用量'));
    await h.run(`editModelProfile('native')`);
    assert.ok(h.node('modal').innerHTML.includes('输出额度由 Codex 管理'));
    assert.ok(!h.node('modal').innerHTML.includes('name="api_key"'));
    assert.ok(!h.node('modal').innerHTML.includes('name="max_output_tokens"'));
    results.push('Native Codex connects without a book and displays account usage without editable API prices or a fictitious output cap');
  }
  {
    const h=await harness(root,sourcePath),p=modelFixture(h);let sent;
    h.routes.set('POST /api/models',({body})=>{sent=body;return {...p,revision:9};});
    await h.run(`perform('model-add',{dataset:{}})`);h.setForm({name:'新正文',base_url:'https://new.example/v1',model:'new-model',api_key:'test-new-key',input_price:1,output_price:2,max_output_tokens:300000});
    await h.run('modalSubmit(new FormData(document.querySelector("#modal-form")))');
    assert.equal(sent.action,'save_profile');assert.equal(sent.id,null);assert.equal(sent.expected_revision,8);
    assert.equal(sent.profile.api_key,'test-new-key');assert.equal(sent.profile.max_output_tokens,'300000');
    assert.ok(h.node('toasts').innerHTML.includes('API 连接已保存')||h.run('G.provider.revision')===9);
    results.push('Adding an API sends its own credentials and uncapped token allowance with a revision guard');
  }
  {
    const h=await harness(root,sourcePath),p=modelFixture(h);let sent;
    h.routes.set('POST /api/models',({body})=>{sent=body;return {...p,revision:9};});
    await h.run(`perform('model-copy',{dataset:{id:'writer'}})`);
    assert.equal(h.values().api_key,'');assert.ok(h.node('modal').innerHTML.includes('填写服务商密钥'));
    await h.run('modalSubmit(new FormData(document.querySelector("#modal-form")))');
    assert.equal(sent.id,null);assert.equal(sent.profile.name,'正文专用 · 副本');assert.equal(sent.profile.model,'writer-model');assert.equal(sent.profile.api_key,'');
    results.push('Copying a connection copies settings into a new profile while leaving the key empty');
  }
  {
    const h=await harness(root,sourcePath),p=modelFixture(h);let sent;
    h.routes.set('POST /api/models',({body})=>{sent=body;return {...p,revision:9};});
    await h.run(`perform('model-edit',{dataset:{id:'reviewer'}})`);h.setChecked('clear_key',true);
    await h.run('modalSubmit(new FormData(document.querySelector("#modal-form")))');
    assert.equal(sent.id,'reviewer');assert.equal(sent.profile.clear_key,true);assert.equal(sent.profile.api_key,'');
    assert.equal(h.requests.filter(r=>r.method==='POST').length,1);
    results.push('Clearing a saved key targets exactly the edited API');
  }
  {
    const h=await harness(root,sourcePath),p=modelFixture(h);let sent;
    h.routes.set('POST /api/models',({body})=>{sent=body;return {...p,revision:9,default_profile_id:body.default_profile_id,routes:body.routes};});
    h.run(`G.page='models';renderModels(document.querySelector('#main'))`);
    h.node('f-default_profile_id').value='writer';h.node('f-route_model_review').value='reviewer';h.node('f-route_planning').value='';
    await h.run(`saveModelRoutes(document.querySelector('#model-routing-form'))`);
    assert.equal(sent.action,'set_routes');assert.equal(sent.default_profile_id,'writer');assert.equal(sent.routes.model_review,'reviewer');assert.equal(sent.routes.planning,null);assert.equal(sent.expected_revision,8);
    assert.ok(!JSON.stringify(sent).includes('api_key'));
    results.push('Saving role assignments sends all seven roles and explicit default inheritance without credentials');
  }
  {
    const h=await harness(root,sourcePath),p=modelFixture(h);let sent;
    h.routes.set('POST /api/models',({body})=>{sent=body;return {...p,revision:9};});
    await h.run(`perform('model-default',{dataset:{id:'writer'}})`);
    assert.equal(sent.default_profile_id,'writer');assert.deepEqual(sent.routes,p.routes);
    await h.run(`perform('model-delete',{dataset:{id:'reviewer'}})`);
    h.node('f-replacement_id').value='writer';await h.run('modalSubmit(new FormData(document.querySelector("#modal-form")))');
    assert.equal(sent.action,'delete_profile');assert.equal(sent.id,'reviewer');assert.equal(sent.replacement_id,'writer');
    results.push('Default switching preserves explicit assignments, and deletion names the replacement API');
  }
  {
    const h=await harness(root,sourcePath),p=modelFixture(h),held=deferred();
    h.routes.set('GET /api/models',()=>held.promise);
    const pending=h.run('openModelManager()');await new Promise(r=>setImmediate(r));
    h.run(`acceptModelConfig({...G.provider,revision:10,name:'最新默认'})`);
    held.resolve({...p,revision:8,name:'过时默认'});await pending;
    assert.equal(h.run('G.provider.revision'),10);assert.equal(h.run('G.provider.name'),'最新默认');
    results.push('A late model-settings fetch cannot replace a more recently saved registry');
  }
  {
    const h=await harness(root,sourcePath),p=modelFixture(h),held=deferred();
    h.routes.set('POST /api/models',()=>held.promise);h.run(`editModelProfile('writer')`);
    const pending=h.listeners.submit({target:h.node('modal-form'),preventDefault(){}});await new Promise(r=>setImmediate(r));
    h.run(`closeModal();openModal('之后打开的窗口','保留当前输入')`);
    held.resolve({...p,revision:9});await pending;
    assert.equal(h.node('modal').open,true);assert.ok(h.node('modal').innerHTML.includes('之后打开的窗口'));
    results.push('A completed connection save cannot close a newer modal opened while it was pending');
  }
  {
    const h=await harness(root,sourcePath);modelFixture(h);
    h.run(`G.runs=[{id:'paused-model-run',status:'paused',payload:{operation:'review',engine:'api',budget:2},jobs:[]}];controlRun('paused-model-run','resume')`);
    assert.equal(h.values().use_current_models,undefined);h.setChecked('use_current_models',true);
    h.routes.set('POST /api/runs/control',()=>({status:'running'}));
    await h.run('modalSubmit(new FormData(document.querySelector("#modal-form")))');
    const sent=h.requests.find(r=>r.path==='/api/runs/control');assert.equal(sent.body.use_current_models,true);assert.equal(sent.body.run_id,'paused-model-run');
    results.push('Resuming keeps saved models by default and sends an explicit flag only when the author chooses current assignments');
  }
  {
    const h=await harness(root,sourcePath);modelFixture(h);h.run('newProject()');
    h.setForm({title:'保留的书名',audience:'修仙小说读者',theme:'已经想好的主题'});
    h.run(`modelSettings('new-project')`);await h.run('openModelManager()');
    assert.ok(h.node('main').innerHTML.includes('返回新建作品'));
    await h.run(`perform('model-return-book',{dataset:{}})`);
    assert.equal(h.values().title,'保留的书名');assert.equal(h.values().audience,'修仙小说读者');assert.equal(h.values().theme,'已经想好的主题');
    results.push('Visiting the multi-API manager from new-book setup preserves typed story requirements when returning');
  }
  {
    const h=await harness(root,sourcePath),p=modelFixture(h);let sent;
    h.routes.set('POST /api/models',({body})=>{sent=body;return {...p,revision:9};});
    h.run(`editModelProfile('reviewer')`);
    assert.equal(h.values().output_token_parameter,'auto');
    h.setForm({output_token_parameter:'max_completion_tokens'});
    await h.run('modalSubmit(new FormData(document.querySelector("#modal-form")))');
    assert.equal(sent.profile.output_token_parameter,'max_completion_tokens');
    results.push('The API editor preserves an explicit output-parameter override and defaults old connections to automatic detection');
  }
  {
    const h=await harness(root,sourcePath);h.run('newProject()');h.setForm({title:'保留书名',theme:'原有主题'});
    h.routes.set('GET /api/ideas',()=>({status:'failed',error:{message:'服务商说明：max_completion_tokens must be <= 128000. <script>bad()</script>'}}));
    await h.click('title');
    assert.ok(h.node('idea-status').innerHTML.includes('128000'));assert.ok(h.node('idea-status').innerHTML.includes('&lt;script&gt;'));
    assert.ok(!h.node('idea-status').innerHTML.includes('<script>'));assert.equal(h.values().title,'保留书名');assert.equal(h.values().theme,'原有主题');
    results.push('Provider error details appear as escaped text and a rejected request preserves all new-book inputs');
  }
  {
    const h=await harness(root,sourcePath),p=modelFixture(h);let sent;
    h.routes.set('POST /api/models',({body})=>{sent=body;return {...p,revision:9};});
    h.run(`G.provider.profiles.find(p=>p.id==='reviewer').request_timeout_seconds=900;editModelProfile('writer')`);
    assert.equal(h.values().request_timeout_seconds,'600');
    h.run(`editModelProfile('reviewer')`);assert.equal(h.values().request_timeout_seconds,'900');
    h.setForm({request_timeout_seconds:'1800.5',network_retry_limit:0,max_output_tokens:128000});
    await h.run('modalSubmit(new FormData(document.querySelector("#modal-form")))');
    assert.equal(sent.id,'reviewer');assert.equal(Number(sent.profile.request_timeout_seconds),1800.5);
    assert.equal(Number(sent.profile.network_retry_limit),0);assert.equal(Number(sent.profile.max_output_tokens),128000);
    results.push('Each API exposes its own response wait; saving a longer wait preserves disabled retries and the chosen output cap');
  }
  {
    const h=await harness(root,sourcePath);h.run('newProject()');h.setForm({title:'原书名',audience:'修仙小说读者'});let polls=0;
    const active={status:'running',request_timeout_seconds:600,output_tokens_limit:128000,active_request:{started_at:new Date(Date.now()-3000).toISOString()},active_connection:{profile_name:'<script>连接</script>',model:'test-model'},network_retry:{count:0,limit:2,status:'requesting'}};
    h.routes.set('GET /api/ideas',()=>++polls===1?active:polls===2?{...active,network_retry:{count:1,limit:2,status:'reconnecting'}}:{status:'completed',output:{title:'重连后的书名'},usage:{input_tokens:null,output_tokens:null,cost:.125,cost_is_estimate:true,attempt_count:2}});
    const pending=h.click('title');await new Promise(r=>setImmediate(r));
    let html=h.node('idea-status').innerHTML;assert.ok(html.includes('600'));assert.ok(html.includes('本次调用已等待'));assert.ok(html.includes('128,000'));
    assert.ok(html.includes('&lt;script&gt;'));assert.ok(!html.includes('<script>'));
    h.timers.filter(t=>t.ms===1500).at(-1).fn();await new Promise(r=>setImmediate(r));
    html=h.node('idea-status').innerHTML;assert.ok(html.includes('等待重连'));assert.ok(html.includes('1 / 2'));
    h.timers.filter(t=>t.ms===1500).at(-1).fn();await pending;
    assert.equal(h.values().title,'重连后的书名');assert.equal(h.values().audience,'修仙小说读者');
    html=h.node('idea-status').innerHTML;assert.ok(html.includes('估算费用 0.12500'));assert.ok(html.includes('用量待核对'));assert.ok(html.includes('累计 2 次调用'));
    assert.equal(h.requests.filter(x=>x.method==='POST'&&x.path==='/api/ideas').length,1);
    results.push('Ideation polling shows the current wait and reconnection, escapes connection names, and reports cumulative estimated cost without resubmitting the task');
  }
  {
    const h=await harness(root,sourcePath);h.run('newProject()');h.setForm({title:'自己的书名',theme:'保留主题'});let polls=0;
    h.routes.set('GET /api/ideas',()=>++polls===1?{status:'running',request_timeout_seconds:900,network_retry:{count:0,limit:0,status:'requesting'}}:{status:'result_unknown',error:{message:'响应等待超时，尚未收到完整结果。'},usage:{input_tokens:null,output_tokens:null,cost:null}});
    const pending=h.click('theme');await new Promise(r=>setImmediate(r));assert.ok(h.node('idea-status').innerHTML.includes('自动重试已关闭'));
    h.timers.filter(t=>t.ms===1500).at(-1).fn();await pending;
    assert.equal(h.values().title,'自己的书名');assert.equal(h.values().theme,'保留主题');
    assert.ok(h.node('idea-status').innerHTML.includes('用量待核对'));assert.ok(!h.node('idea-status').innerHTML.includes('费用 0.00000'));
    assert.equal(h.run('G.ideaRequest'),null);assert.ok(h.node('modal').elements.filter(e=>e.dataset.action==='ai-idea').every(e=>!e.disabled));
    results.push('A timeout with retries disabled keeps the inputs, restores generation controls, and leaves unknown usage unknown');
  }
  {
    const h=await harness(root,sourcePath);h.run('newProject()');const held=deferred();h.routes.set('GET /api/ideas',()=>held.promise);
    const pending=h.click('title');await new Promise(r=>setImmediate(r));h.run('closeModal();newProject()');h.setForm({title:'新表单'});
    const before=h.node('idea-status').innerHTML;
    held.resolve({status:'running',request_timeout_seconds:600,network_retry:{count:1,limit:2,status:'reconnecting'}});await pending;
    assert.equal(h.node('idea-status').innerHTML,before);assert.equal(h.values().title,'新表单');
    assert.ok(!h.timers.some(t=>t.ms===1500));
    results.push('A late progress response cannot overwrite or keep polling into a newly opened book form');
  }
  {
    const h=await harness(root,sourcePath),data=activityFixture(h,'reviewing'),run=data.runs[0];
    run.status='paused';Object.assign(run.current_job,{status:'result_unknown',active_call_stage:null,model_connection:{profile_name:'GPT 审核',model:'review-model'},network_retry:{limit:0,count:0,status:'requesting'},error:{code:'UPSTREAM_RESULT_UNKNOWN',message:'模型连接中断，当前进度已保留。',details:{transport:{kind:'connection_interrupted'}}}});
    h.run(`G.page='writer';renderShell()`);h.routes.set('GET /api/runs/activity',()=>data);await h.run('updateWriterActivity()');
    let html=h.node('writer-activity').innerHTML;assert.ok(html.includes('审核连接中断'));assert.ok(html.includes('GPT 审核'));assert.ok(html.includes('设为 0 次'));
    const stored={id:'old-stopped-job',seq:2,status:'result_unknown',phase:'reviewing',error:run.current_job.error,payload:{network_retry:run.current_job.network_retry},events:[]};
    html=h.run(`runJobHTML(${JSON.stringify(stored)},{id:'stopped-run',status:'paused',payload:{operation:'generate'}})`);
    assert.ok(html.includes('设为 0 次'));assert.ok(html.includes('模型管理'));
    results.push('Existing interrupted review records explain that retries were disabled in both the workspace and task details');
  }
  {
    const h=await harness(root,sourcePath),data=activityFixture(h,'reviewing'),run=data.runs[0];
    run.status='paused';Object.assign(run.current_job,{status:'result_unknown',active_call_stage:null,network_retry:{limit:3,count:1,status:'exhausted'},error:{code:'UPSTREAM_RESULT_UNKNOWN',message:'连接原因：<script>private</script>',details:{transport:{kind:'connection_interrupted'}}}});
    h.run(`G.page='writer';renderShell()`);h.routes.set('GET /api/runs/activity',()=>data);await h.run('updateWriterActivity()');
    const html=h.node('writer-activity').innerHTML;assert.ok(html.includes('&lt;script&gt;'));assert.ok(!html.includes('<script>'));assert.ok(!html.includes('设为 0 次'));
    results.push('Connection diagnostics are escaped and an enabled retry policy is never mislabeled as disabled');
  }
  {
    const h=await harness(root,sourcePath),{formal}=savedReviewFixture(h);
    h.run(`G.page='review';G.reviewState='saved';renderShell()`);await h.run('G.reviewSyncPromise');
    assert.ok(h.node('review-content').innerHTML.includes('data-action="review-saved-chapter"'));
    assert.ok(h.node('review-content').innerHTML.includes('data-action="modify-saved-chapter"'));
    assert.ok(!h.requests.some(r=>r.method==='POST'));
    await h.run(`viewSavedChapter(${JSON.stringify(formal.id)})`);
    assert.ok(h.node('main').innerHTML.includes('data-action="review-saved-chapter"'));
    assert.ok(h.node('main').innerHTML.includes('data-action="modify-saved-chapter"'));
    results.push('Saved chapters expose re-review and AI editing in both the review center and workspace without creating drafts on viewing');
  }
  {
    const h=await harness(root,sourcePath),{formal,draft}=savedReviewFixture(h);
    h.run(`G.page='review';G.reviewState='saved';renderShell()`);await h.run('G.reviewSyncPromise');
    await h.run(`perform('review-saved-chapter',{dataset:{id:${JSON.stringify(formal.revision_id)}}})`);
    assert.equal(h.run('G.page'),'review');assert.equal(h.run('G.reviewDraft.id'),draft.id);
    assert.ok(h.node('modal').innerHTML.includes('开始审核'));assert.ok(!h.requests.some(r=>r.path==='/api/runs'&&r.method==='POST'));
    const created=h.requests.find(r=>r.path==='/api/drafts');assert.equal(created.body.expected_revision_id,formal.revision_id);assert.equal(created.body.review_session,true);assert.equal(created.body.reuse,true);
    h.setForm({rewrite_note:'重点检查对话语气'});await h.run('modalSubmit(new FormData())');
    const sent=h.requests.find(r=>r.path==='/api/runs'&&r.method==='POST');assert.equal(sent.body.operation,'review');assert.equal(sent.body.draft_id,draft.id);assert.equal(sent.body.rewrite_note,'重点检查对话语气');assert.equal(sent.body.max_chapters,1);
    assert.ok(!h.requests.some(r=>r.path==='/api/draft/publish'));
    results.push('Re-review explicitly opens the current saved revision in the review center and starts only one review after form submission');
  }
  {
    const h=await harness(root,sourcePath),{formal,draft}=savedReviewFixture(h,true);
    await h.run(`prepareSavedReview(${JSON.stringify(formal.revision_id)},'rewrite')`);
    assert.ok(h.node('modal').innerHTML.includes('选择本次要修改的问题'));
    h.setChecked('issue_ids',false);h.setForm({rewrite_note:'保留对话，只补充结尾动作。'});await h.run('modalSubmit(new FormData())');
    const sent=h.requests.find(r=>r.path==='/api/runs'&&r.method==='POST');assert.equal(sent.body.operation,'rewrite');assert.equal(sent.body.delivery,'editor');assert.deepEqual(sent.body.issue_ids,['saved-optional-2']);assert.equal(sent.body.rewrite_note,'保留对话，只补充结尾动作。');
    assert.equal(sent.body.draft_id,draft.id);assert.ok(!h.requests.some(r=>r.path==='/api/draft/publish'));
    results.push('AI editing a saved chapter honors checked findings and custom instructions while leaving formal publication to the author');
  }
  {
    const h=await harness(root,sourcePath),{formal,draft}=savedReviewFixture(h,true);
    await h.run(`prepareSavedReview(${JSON.stringify(formal.revision_id)})`);h.run('closeModal()');await h.run('G.reviewSyncPromise');await h.run('updateReviewCenter()');
    assert.equal(h.run('G.reviewDraft.id'),draft.id);assert.ok(h.node('review-chapter-list').innerHTML.includes(draft.id));
    assert.ok(h.node('review-content').innerHTML.includes('复核通过 · 正文未修改'));assert.ok(h.node('review-content').innerHTML.includes('开头动作可以更具体'));assert.ok(h.node('review-content').innerHTML.includes('data-action="rewrite-reviewed"'));
    h.run(`G.reviewDraft.status='accepted';renderReviewContent()`);
    assert.ok(!h.node('review-content').innerHTML.includes('issue-card'));assert.ok(!h.node('review-content').innerHTML.includes('开头动作可以更具体'));
    results.push('An unchanged re-reviewed chapter and optional findings survive polling; accepted prose returns to a quiet saved card');
  }
  {
    const h=await harness(root,sourcePath),{formal,draft}=savedReviewFixture(h),held=deferred();
    h.routes.set('POST /api/drafts',()=>held.promise);
    const old=h.run(`prepareSavedReview(${JSON.stringify(formal.revision_id)})`);await new Promise(r=>setImmediate(r));
    await h.run(`prepareSavedReview(${JSON.stringify(formal.revision_id)})`);assert.equal(h.requests.filter(r=>r.path==='/api/drafts').length,1);
    h.run(`G.reviewRequest=(G.reviewRequest||0)+1;G.reviewSelection={id:'new-selection',kind:'draft'};G.reviewDraft={id:'new-selection'}`);
    held.resolve(draft);await old;
    assert.equal(h.run('G.reviewDraft.id'),'new-selection');assert.equal(h.run('G.preparingSavedReview'),null);assert.ok(!h.node('modal').open);
    results.push('Duplicate saved-review clicks make one draft request and a late response cannot replace a newer review selection');
  }
  {
    const h=await harness(root,sourcePath),{formal,draft}=savedReviewFixture(h),held=deferred();
    h.routes.set('POST /api/drafts',()=>held.promise);
    const old=h.run(`prepareSavedReview(${JSON.stringify(formal.revision_id)},'rewrite')`);await new Promise(r=>setImmediate(r));
    h.run(`G.project='another-project';G.branch='another-branch';G.editor=null`);held.resolve(draft);await old;
    assert.equal(h.run('G.editor'),null);assert.ok(!h.node('modal').open);
    results.push('Changing projects during saved-review preparation discards the late UI response');
  }
  {
    const h=await harness(root,sourcePath),{formal,draft}=savedReviewFixture(h),held=deferred();
    await h.run(`prepareSavedReview(${JSON.stringify(formal.revision_id)})`);h.run('closeModal()');await h.run('G.reviewSyncPromise');
    h.routes.set('GET /api/draft',()=>held.promise);const old=h.run('selectReviewedDraft()');await new Promise(r=>setImmediate(r));
    h.run(`G.reviewRequest=(G.reviewRequest||0)+1;G.reviewDraft={id:'other'};G.reviewSelection={id:'other',kind:'draft'}`);held.resolve({...draft,title:'旧选择的晚到结果'});
    assert.equal(await old,false);assert.equal(h.run('G.reviewDraft.id'),'other');assert.notEqual(h.run('G.editor.title'),'旧选择的晚到结果');
    results.push('Selecting issues never restores a chapter whose review selection changed while the draft was loading');
  }
  {
    const h=await harness(root,sourcePath),{formal,draft}=savedReviewFixture(h,true);
    await h.run(`prepareSavedReview(${JSON.stringify(formal.revision_id)})`);h.run('closeModal()');await h.run('G.reviewSyncPromise');
    h.run(`G.reviewDraft={id:'other-selection'};G.reviewKind='draft';G.reviewSelection={id:'other-selection',kind:'draft'};G.qualityRun={id:'new-task',draftId:'another-draft'}`);
    h.routes.set('GET /api/runs',()=>({runs:[{id:'old-task',jobs:[{status:'completed'}],payload:{operation:'review'}}]}));
    await h.run(`watchQuality('old-task',${JSON.stringify(draft.id)},false)`);
    assert.equal(h.run('G.reviewDraft.id'),'other-selection');assert.equal(h.run('G.qualityRun.id'),'new-task');
    results.push('A completed review cannot hijack another chapter selection or clear a newer running task');
  }
  {
    const h=await harness(root,sourcePath),{formal,draft}=savedReviewFixture(h);
    const modified={...draft,id:'existing-unpublished-revision',text:'作者尚未保存的改动',has_unpublished_changes:true};
    h.fixture.snapshot.drafts=[modified];h.fixture.drafts[modified.id]=modified;
    h.run(`G.page='review';G.reviewState='saved';renderShell()`);await h.run('G.reviewSyncPromise');
    assert.ok(h.node('review-content').innerHTML.includes('继续审校修订稿'));assert.ok(h.node('review-content').innerHTML.includes(modified.id));
    await h.run(`prepareSavedReview(${JSON.stringify(formal.revision_id)})`);
    assert.notEqual(h.run('G.reviewDraft.id'),modified.id);assert.equal(h.fixture.drafts[modified.id].text,'作者尚未保存的改动');
    results.push('Saved prose links to existing edits, and a new saved-text review keeps the unfinished edit intact');
  }
  {
    const h=await harness(root,sourcePath),p=modelFixture(h);h.run(`editModelProfile('writer')`);
    const input=h.node('modal').innerHTML.match(/<input[^>]*name="repair_retry_limit"[^>]*>/)?.[0];
    assert.ok(input);assert.ok(input.includes('min="0"'));assert.ok(!/\smax=/.test(input));assert.equal(h.values().repair_retry_limit,'3');
    h.setForm({repair_retry_limit:7});h.routes.set('POST /api/models',()=>p);await h.run('modalSubmit(new FormData())');
    const sent=h.requests.find(r=>r.path==='/api/models'&&r.method==='POST');assert.equal(Number(sent.body.profile.repair_retry_limit),7);
    results.push('Each model connection can set patch validation retries independently, including zero or a large count');
  }
  {
    const h=await harness(root,sourcePath),data=activityFixture(h,'rewriting'),run=data.runs[0];
    run.current_job.repair_retry={count:1,limit:3,status:'retrying'};run.current_job.review_retry={count:1,limit:3,status:'succeeded'};
    h.run(`G.page='writer';renderShell()`);h.routes.set('GET /api/runs/activity',()=>data);await h.run('updateWriterActivity()');
    assert.ok(h.node('writer-activity').innerHTML.includes('正在重试'));assert.ok(h.node('writer-activity').innerHTML.includes('的修改'));assert.ok(!h.node('writer-activity').innerHTML.includes('正在重新审核'));
    results.push('The workspace distinguishes active edit retry from a previously successful review retry');
  }
  {
    const h=await harness(root,sourcePath),run=structuredClone(h.fixture.runs.runs[0]);
    const job=run.jobs[0];job.payload.review_retry={count:1,limit:3,status:'succeeded'};job.payload.repair_retry={count:2,limit:3,status:'retrying'};
    const html=h.run(`runJobHTML(${JSON.stringify(job)},${JSON.stringify(run)})`);
    assert.ok(html.includes('已完成的审核重试 1 / 3'));assert.ok(html.includes('修改自动重试 2 / 3'));
    results.push('Task details label past review retries separately from the current edit recovery');
  }
  {
    const h=await harness(root,sourcePath),p=modelFixture(h);h.run(`editModelProfile('writer')`);
    const input=h.node('modal').innerHTML.match(/<input[^>]*name="output_retry_limit"[^>]*>/)?.[0];
    assert.ok(input);assert.ok(input.includes('min="0"'));assert.ok(!/\smax=/.test(input));assert.equal(h.values().output_retry_limit,'3');
    h.setForm({output_retry_limit:8});h.routes.set('POST /api/models',()=>p);await h.run('modalSubmit(new FormData())');
    const sent=h.requests.find(r=>r.path==='/api/models'&&r.method==='POST');assert.equal(Number(sent.body.profile.output_retry_limit),8);
    results.push('Each connection exposes generation format retry count with no fixed ceiling and persists the chosen value');
  }
  {
    const h=await harness(root,sourcePath),data=activityFixture(h,'writing'),run=data.runs[0];
    run.current_job.output_retry={stage:'writing',count:1,limit:3,status:'retrying'};
    h.run(`G.page='writer';renderShell()`);h.routes.set('GET /api/runs/activity',()=>data);await h.run('updateWriterActivity()');
    assert.ok(h.node('writer-activity').innerHTML.includes('正在重试'));assert.ok(h.node('writer-activity').innerHTML.includes('正文生成'));
    run.current_job.phase='reviewing';run.current_job.status='reviewing';run.current_job.output_retry.status='succeeded';await h.run('updateWriterActivity()');
    assert.ok(!h.node('writer-activity').innerHTML.includes('正在重试'));
    results.push('The workspace shows generation-format retries and clears that active label when review begins');
  }
  {
    const h=await harness(root,sourcePath),run=structuredClone(h.fixture.runs.runs[0]);
    run.status='paused';run.payload={...run.payload,engine:'api',operation:'generate',mode:'collaborative'};
    h.run(`G.runs=${JSON.stringify([run])}`);await h.run(`controlRun(${JSON.stringify(run.id)},'resume')`);
    assert.equal(h.values().automatic,undefined,'Resume must keep manual chapter confirmation by default');
    h.routes.set('POST /api/runs/control',()=>({status:'running'}));await h.run('modalSubmit(new FormData())');
    const sent=h.requests.find(r=>r.path==='/api/runs/control');assert.equal(sent.body.mode,'collaborative');
    results.push('Resuming a collaborative batch preserves chapter-by-chapter confirmation instead of silently enabling automatic writing');
  }
  {
    const h=await harness(root,sourcePath),run=structuredClone(h.fixture.runs.runs[0]);
    run.status='paused';run.payload={...run.payload,engine:'api',operation:'generate',mode:'automatic'};
    run.jobs[0].status='failed';run.jobs[0].error={code:'UPSTREAM_CONNECTION_FAILED',message:'域名无法解析，本次请求未发出。',details:{transport:{kind:'dns_resolution',request_sent:false}}};
    h.run(`G.runs=${JSON.stringify([run])}`);await h.run(`controlRun(${JSON.stringify(run.id)},'resume')`);
    assert.notEqual(h.values().automatic,undefined);assert.ok(!h.node('modal').innerHTML.includes('name="confirm_unknown"'));
    const html=h.run(`runJobHTML(${JSON.stringify(run.jobs[0])},${JSON.stringify(run)})`);assert.ok(html.includes('域名无法解析'));
    results.push('Automatic batches stay automatic, and an unsent DNS failure resumes without an unknown-billing confirmation');
  }
  await fs.mkdir(root+'/.cache/qa',{recursive:true});await fs.writeFile(root+'/.cache/qa/frontend-actions-report.json',JSON.stringify({kind:'pure-js-handler-and-async-flow-tests',browser_tested:false,real_provider_called:false,tests:results.length,results},null,2));
  return results;
}

function savedReviewFixture(h,withReport=false){
  const snap=h.fixture.snapshot,formal=snap.state.chapters[0],revision=h.fixture.revisions[formal.revision_id];
  const draft={...structuredClone(revision),id:'saved-review-copy',chapter_id:formal.id,version:1,status:'draft',base_commit:snap.branch.head,origin_revision_id:formal.revision_id,review:null,model_review:null,has_unpublished_changes:false,has_review_session:true,is_processing:false,target_chars:100};
  delete draft.revision_id;
  if(withReport)draft.review={id:'saved-review-report',base_commit:snap.branch.head,plan_version:snap.state.plan_version,style_version:snap.state.style_version,model_checked:true,model_passed:true,issues:[1,2].map(i=>({issue_id:'saved-optional-'+i,severity:'optional',category:'language',resolution:'open',rule_ids:[],explanation:i===1?'开头动作可以更具体':'结尾可以补充动作',source_spans:[{quote:'本章原句'}]}))};
  snap.drafts=[];snap.state.chapters=[formal];h.run(`G.snap=${JSON.stringify(snap)};G.editor=null;G.editorKind=null;G.provider.configured=true`);
  h.routes.set('POST /api/drafts',()=>{h.fixture.drafts[draft.id]=draft;snap.drafts=[draft,...snap.drafts.filter(d=>d.id!==draft.id)];return draft;});
  h.routes.set('POST /api/runs',()=>({run_id:'saved-review-run'}));
  h.routes.set('GET /api/runs',()=>({runs:[{id:'saved-review-run',jobs:[{status:'reviewing'}],payload:{operation:'review'}}]}));
  return {formal,draft};
}

function modelFixture(h){
  const profile=(id,name,model)=>({id,name,model,base_url:'https://'+id+'.example/v1',configured:true,has_key:true,input_price:1,output_price:2,max_output_tokens:5000});
  const profiles=[{...profile('default','默认连接',''),configured:false,has_key:false},profile('writer','正文专用','writer-model'),profile('reviewer','审稿专用','review-model')];
  const p={...profiles[0],revision:8,profiles,default_profile_id:'default',routes:{writing:'writer',model_review:'reviewer'}};
  p.tasks=Object.fromEntries(h.run('Object.keys(MODEL_TASKS)').map(task=>{const chosen=profiles.find(x=>x.id===(p.routes[task]||'default'));return [task,{profile_id:chosen.id,profile_name:chosen.name,model:chosen.model,configured:chosen.configured}];}));
  h.run(`G.provider=${JSON.stringify(p)}`);h.routes.set('GET /api/models',()=>p);return p;
}

function activityFixture(h,phase='writing'){
  const snap=h.fixture.snapshot,volume=snap.state.volumes.find(v=>v.id===snap.state.chapters.at(-1).volume_id);
  return {project_id:h.run('G.project'),branch_id:h.run('G.branch'),head:snap.branch.head,pending_count:1,runs:[{id:'workspace-run',status:'running',created_at:'2026-11-09T03:00:00Z',operation:'generate',engine:'api',mode:'automatic',writing_scope:'chapters',progress:{completed_new_chapters:1,requested_new_chapters:8,volume:{volume_id:volume.id,chars:2600,target_chars:20800}},current_job:{id:'background-job',seq:2,status:phase,phase,quality_round:0,active_call_stage:phase,updated_at:'2026-11-09T03:00:05Z',error:null,chapter:{seq:snap.state.chapters.at(-1).seq+2,title:'山门夜话',volume_id:volume.id,volume_seq:volume.seq,volume_title:volume.title,target_chars:2600,chars:null,draft_id:null}}}]};
}

function proposalFixture(h){
  const source=reviewFailureFixture(h);source.review=null;source.text='她把门推开。\n风从门外吹进来。';
  const proposal={...source,id:'proposal-test',status:'rewrite_proposal',version:4,text:'她把门推开。\n<script>她站在门边。</script>',review:null};
  source.rewrite_proposals=[{id:proposal.id,version:proposal.version,title:source.title,chars:30,created_at:'2026-11-09T12:00:00Z',processing:false,reviewed:true,passed:true}];
  h.fixture.drafts[source.id]=source;h.fixture.snapshot.drafts=[source];
  const data={source,proposal,can_apply:true,processing:false,reason:''};
  h.routes.set('GET /api/rewrite-proposal',()=>data);h.run(`G.editor=${JSON.stringify(source)};G.editorKind='draft';G.dirty=false;G.snap.drafts=${JSON.stringify([source])}`);
  return data;
}

function publishFixture(h){
  const d=reviewFailureFixture(h);d.text='需要保存的当前原文。';d.review=null;d.model_review=null;
  h.fixture.snapshot.state.contract.demo=false;h.fixture.drafts[d.id]=d;h.fixture.snapshot.drafts=[d];
  h.run(`G.editor=${JSON.stringify(d)};G.editorKind='draft';G.dirty=false;G.provider.configured=false;G.snap.drafts=${JSON.stringify([d])}`);
  h.routes.set('POST /api/draft/publish',({body})=>{
    const current=h.fixture.drafts[body.id];assert.equal(body.version,current.version);
    const revision={...current,revision_id:'manual-save-revision',status:'accepted',save_info:{method:'author',review_status:'not_reviewed'}};
    h.fixture.revisions[revision.revision_id]=revision;h.fixture.drafts[d.id]={...current,status:'accepted',save_info:revision.save_info};h.fixture.snapshot.drafts=[];
    h.fixture.snapshot.state.chapters=[{...revision,id:d.chapter_id}];h.fixture.snapshot.branch.head='manual-save-head';
    return {head:'manual-save-head',revision_id:revision.revision_id,save_info:revision.save_info};
  });
  return d;
}

function applyProseFixture(h,data){
  const s=h.fixture.snapshot;s.branch.head='prose-save-'+s.state.style_version;s.state.style_version++;
  s.state.contract.anti_ai_prompt=data.prompt;s.state.contract.anti_ai_enabled=data.enabled;
  s.prose_policy={...s.prose_policy,prompt:data.prompt,enabled:data.enabled,configured:true,using_default:data.prompt===s.prose_policy.default_prompt};
}

function applyEmotionFixture(h,data){
  const s=h.fixture.snapshot;s.branch.head='emotion-policy-save-'+s.state.style_version;s.state.style_version++;s.state.plan_version++;
  s.state.contract.emotion_prompt=data.prompt;s.state.contract.emotion_prompt_enabled=data.enabled;
  s.emotion_policy={...s.emotion_policy,prompt:data.prompt,enabled:data.enabled,configured:true,using_default:data.prompt===s.emotion_policy.default_prompt};
}
function applyPlanningFixture(h,data){
  const s=h.fixture.snapshot;s.branch.head='planning-policy-save-'+s.state.plan_version;s.state.plan_version++;
  s.state.contract.planning_prompt=data.prompt;s.state.contract.planning_prompt_enabled=data.enabled;
  s.planning_policy={...s.planning_policy,prompt:data.prompt,enabled:data.enabled,configured:true,using_default:data.prompt===s.planning_policy.default_prompt};
}

function reviewFailureFixture(h){
  const draft=structuredClone(Object.values(h.fixture.drafts)[0]),snap=h.fixture.snapshot;
  Object.assign(draft,{status:'draft',version:20,is_processing:false,processing_phase:null,processing_run_id:null,formal_chapter_id:null,has_unpublished_changes:true,base_commit:snap.branch.head});
  draft.review={id:'stored-failed-report',created_at:'2026-11-09T08:11:16Z',base_commit:snap.branch.head,plan_version:snap.state.plan_version,style_version:snap.state.style_version,model_checked:true,model_passed:false,issues:[{issue_id:'medicine-dose',severity:'must_fix',category:'logic',resolution:'open',explanation:'剂量前后需要核对',source_spans:[{quote:'一天一包'}],rule_ids:[],extensions:{}}]};
  h.fixture.drafts[draft.id]=draft;h.fixture.snapshot.drafts=[structuredClone(draft)];return draft;
}

function layeredReportFixture(h){
  const d=reviewFailureFixture(h),r=d.review;
  r.issues=[['logic','must_fix','事实衔接问题'],['character','review','人物动机问题'],['language','must_fix','语言句法问题']].map(([category,severity,explanation],i)=>({issue_id:'layered-'+i,category,severity,explanation,resolution:'open',source_spans:[{quote:'本章原句'}],rule_ids:[],extensions:{}}));
  r.model_layers={language:{passed:false,summary:'先修正句法。'},narrative:{passed:true,summary:'场景成立，动机可以再看。'},continuity:{passed:false,summary:'存在明确矛盾。'}};
  r.layers=[{id:'language',checked:true,passed:false,summary:'先修正句法。'},{id:'narrative',checked:true,passed:true,summary:'场景成立，动机可以再看。'},{id:'continuity',checked:true,passed:false,summary:'存在明确矛盾。'}];r.review_format='layered';h.fixture.snapshot.drafts=[structuredClone(d)];h.fixture.drafts[d.id]=d;return d;
}
