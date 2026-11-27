// Pure JavaScript render smoke checks; no browser or computer automation.
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import vm from 'node:vm';

export async function runFrontendSmoke(root, sourcePath='web/app.js') {
  const modelModule=(await fs.readFile(`${root}/web/models.js`,'utf8')).replace('export function createModelUI','function createModelUI');
  const storyModule=(await fs.readFile(root+'/web/story-workspace.js','utf8')).replace('export function createStoryUI','function createStoryUI');
  const source=(await fs.readFile(`${root}/${sourcePath}`,'utf8')).replace("import { createModelUI } from './models.js';",'').replace("import { createStoryUI } from './story-workspace.js';",'');
  new vm.Script(source);
  const fixture=JSON.parse(await fs.readFile(`${root}/.cache/qa/frontend-fixture.json`,'utf8'));
  const nodes=new Map();
  class Node {
    constructor(){this.innerHTML='';this.textContent='';this.open=false;this.value='';this.dataset={};this.style={};this.isConnected=true;this.classList={toggle(){},add(){},remove(){}};}
    querySelector(s){return node(s);}
    querySelectorAll(){return [];}
    append(){}
    remove(){}
    focus(){}
    setSelectionRange(){}
    scrollIntoView(){}
    showModal(){this.open=true;}
    close(){this.open=false;}
  }
  function node(key){if(!nodes.has(key))nodes.set(key,new Node());return nodes.get(key);}
  const listeners={};
  const document={querySelector:node,querySelectorAll:()=>[],body:new Node(),createElement:()=>new Node(),addEventListener:(name,fn)=>{listeners[name]=fn;}};
  const location={href:'http://127.0.0.1:8765/',origin:'http://127.0.0.1:8765',hash:''};
  const sandbox={document,location,URL,console,crypto:globalThis.crypto,FormData:globalThis.FormData,setTimeout:()=>1,clearTimeout(){},history:{replaceState(_a,_b,url){location.href=String(url);location.hash=new URL(url).hash;}},window:{addEventListener(){},scrollTo(){}}};
  sandbox.fetch=async (input,options={})=>{
    const u=new URL(input);let value;
    switch(u.pathname){
      case '/api/projects':value=fixture.projects;break;
      case '/api/provider':value=fixture.provider;break;
      case '/api/state':value=fixture.snapshot;break;
      case '/api/history':value=fixture.history;break;
      case '/api/runs':value=fixture.runs;break;
      case '/api/tasks':value={tasks:[],totals:{}};break;
      case '/api/runs/activity':value={project_id:u.searchParams.get('project_id'),branch_id:u.searchParams.get('branch_id'),head:fixture.snapshot.branch.head,pending_count:0,runs:[]};break;
      case '/api/planning/completions':value={jobs:[]};break;
      case '/api/story-planning':value={jobs:[]};break;
      case '/api/samples':value={samples:[]};break;
      case '/api/trash':value={items:[]};break;
      case '/api/draft':value=fixture.drafts[u.searchParams.get('id')];break;
      case '/api/draft/save':{
        const body=JSON.parse(options.body);
        value={...fixture.drafts[body.id],...body,version:body.version+1,review:null,model_review:null};
        fixture.drafts[body.id]=value;
        break;
      }
      case '/api/revision':value=fixture.revisions[u.searchParams.get('id')];break;
      default:throw new Error('Unexpected fixture API: '+u.pathname);
    }
    return {ok:true,json:async()=>structuredClone(value)};
  };
  sandbox.createModelUI=vm.runInNewContext(modelModule+'\ncreateModelUI', {FormData:globalThis.FormData});
  const context=vm.createContext(sandbox);
  sandbox.createStoryUI=vm.runInNewContext(storyModule+'\ncreateStoryUI', {FormData:globalThis.FormData,crypto:sandbox.crypto,setTimeout:sandbox.setTimeout,clearTimeout:sandbox.clearTimeout});
  vm.runInContext(source.replace(/bootstrap\(\);\s*$/,'globalThis.bootPromise=bootstrap();'),context);
  await context.bootPromise;
  const run=code=>vm.runInContext(code,context);
  assert.equal(run('G.snap.counts.chapters'),3);
  const results=[];
  const pages=['overview','timeline','planner','writer','characters','memory','styles','review','versions','story_tasks','tasks','models','settings'];
  const output=`${root}/.cache/qa/frontend`;
  await fs.mkdir(output,{recursive:true});
  for(const page of pages){
    run(`G.page=${JSON.stringify(page)}; renderShell();`);
    await new Promise(resolve=>setImmediate(resolve));
    const html=node('#main').innerHTML;
    if(page==='story_tasks')assert.ok(html.includes('id="runs-content"')&&html.includes('任务与用量'),`${page}: legacy route must open the unified task center`);
    else assert.ok(html.length>500,`${page}: empty render`);
    assert.ok(!html.includes('undefined'),`${page}: undefined in UI`);
    assert.ok(!html.includes('[object Object]'),`${page}: invalid interpolation`);
    await fs.writeFile(`${output}/${page}.html`,html);
    results.push({page,status:'pass',html_length:html.length});
  }
  const did=Object.keys(fixture.drafts)[0];
  if(did){await run(`loadEditor(${JSON.stringify(did)},'draft')`);assert.ok(node('#main').innerHTML.includes('chapter-body'));results.push({flow:'draft render',status:'pass'});}
  const rid=Object.keys(fixture.revisions)[0];
  await run(`loadEditor(${JSON.stringify(rid)},'revision')`);
  assert.ok(node('#main').innerHTML.includes('readonly'));
  results.push({flow:'immutable manuscript render',status:'pass'});
  const modals=['newProject()','modelSettings()','uploadSample()','editContract()','editMilestone(G.snap.state.milestones[2].id)','validateTimeline()','editVolume(G.snap.state.volumes[2].id)','editUnit()','editPlan()','editCharacter()','viewCharacter(G.snap.state.characters[0].id)','editFact()','editPromise()','editStyle()','generateDialog()','forkDialog()','exportDialog()','importProject()','importText()'];
  for(const expression of modals){
    await run(expression);
    assert.ok(node('#modal').innerHTML.includes('modal-title'),expression+': modal missing title');
    assert.ok(!node('#modal').innerHTML.includes('undefined'),expression+': undefined in modal');
  }
  results.push({flow:`${modals.length} forms and dialogs render`,status:'pass'});
  run(`newProject()`);
  assert.ok(node('#modal').innerHTML.includes('AI 起名'));
  assert.ok(node('#modal').innerHTML.includes('AI 选题材'));
  assert.ok(node('#modal').innerHTML.includes('AI 生成主题'));
  assert.ok(node('#modal').innerHTML.includes('AI 生成冲突'));
  assert.ok(node('#modal').innerHTML.includes('AI 随机生成整套构思'));
  run(`G.provider.max_output_tokens=131072;modelSettings()`);
  const tokenForm=node('#modal').innerHTML;
  for(const name of ['max_output_tokens','planning_max_output_tokens','writing_max_output_tokens','rewriting_max_output_tokens','review_max_output_tokens','idea_max_output_tokens','field_max_output_tokens','analysis_max_output_tokens']){
    const input=tokenForm.match(new RegExp('<input[^>]*name="'+name+'"[^>]*>'))?.[0];
    assert.ok(input, name+': missing token setting');
    assert.ok(!/\smax=/.test(input),name+': unwanted token ceiling');
    assert.ok(input.includes('step="1"'),name+': requires integer input');
  }
  assert.ok(tokenForm.includes('value="131072"'));
  results.push({flow:'global and seven task token settings have no application ceiling',status:'pass'});
  run(`G.page='timeline';G.timelineMode='narrative';renderShell()`);
  assert.ok(node('#main').innerHTML.includes('data-action="open-chapter"'));
  assert.ok(node('#main').innerHTML.includes('data-action="chapter-options"'));
  run(`G.page='timeline';G.timelineMode='disclosure';renderShell()`);
  assert.ok(node('#main').innerHTML.includes('data-action="view-source"'));
  run(`chapterOptions(S().chapters[0].id)`);
  assert.ok(node('#modal').innerHTML.includes('移到回收站'));
  assert.ok(node('#modal').innerHTML.includes('上移一章'));
  await run(`showTrash()`);
  assert.ok(node('#modal').innerHTML.includes('回收站是空的'));
  if(did){await run(`loadEditor(${JSON.stringify(did)},'draft')`);assert.ok(node('#main').innerHTML.includes('id="chapter-target"'));assert.ok(node('#main').innerHTML.includes('data-action="review-current"'));assert.ok(node('#main').innerHTML.includes('>审核</button>'));assert.ok(node('#main').innerHTML.includes('>保存正文</button>'));}
  if(did){
    run(`G.editor.text='她把信折好，走向码头。';markDirty()`);
    await run(`saveEditor()`);
    assert.equal(run(`G.snap.drafts.find(d=>d.id===${JSON.stringify(did)}).chars`),11);
    assert.equal(run(`G.dirty`),false);
    results.push({flow:'autosave refreshes chapter word counts',status:'pass'});
  }
  run(`G.samples=[{id:'test-sample',name:'叙事样本.txt',category:'narrative',status:'ready',active:true,chars:100,analysis:{summary:'让行动推动情节。',techniques:[{name:'场景转折',description:'用行动改变局面',application:'让人物面临一次选择',quote:'她关上门。'}],writing_notes:'每场戏有一个转折',review_points:['人物是否作出选择']},passages:[{text:'她关上门。'}]}];sampleDetail('test-sample')`);
  assert.ok(node('#modal').innerHTML.includes('场景转折'));
  assert.ok(node('#modal').innerHTML.includes('审核要点'));
  results.push({flow:'chapter actions, word target, AI buttons, sample profile and timeline links',status:'pass'});
  run(`G.snap.state.contract.title='<img src=x onerror=alert(1)>'; G.page='overview'; renderShell();`);
  assert.ok(!node('#app').innerHTML.includes('<img src=x onerror='));
  assert.ok(!node('#main').innerHTML.includes('<img src=x onerror='));
  assert.ok(run(`h('<script>"&')`).includes('&lt;script&gt;'));
  results.push({flow:'user content escaping',status:'pass'});
  run(`G.snap=null;renderShell();`);
  assert.ok(node('#main').innerHTML.includes('新建作品'));
  results.push({flow:'empty workspace',status:'pass'});
  await fs.writeFile(`${root}/.cache/qa/frontend-report.json`,JSON.stringify({kind:'pure-js-render-smoke',browser_tested:false,results},null,2));
  return results;
}
