import { createModelUI } from './models.js';
import { createStoryUI } from './story-workspace.js';
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const h = value => String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const num = v => Number(v || 0).toLocaleString('zh-CN');
const chars = text => [...(text || '')].filter(c => !(/[\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]/u.test(c))).length;
const short = (v, n = 60) => String(v || '').length > n ? String(v).slice(0, n) + '…' : String(v || '');
const fmtTime = s => s ? new Date(s).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false, timeZone: 'Asia/Shanghai' }) : '—';
const pathIcons = {
    home: 'M3 10 12 3l9 7v10a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1z',
    timeline: 'M4 5h6m4 0h6M4 12h16M4 19h6m4 0h6M10 3v4m4 10v4M7 10v4m10-4v4',
    plan: 'M4 3h16v18H4zM8 7h8M8 12h8M8 17h5',
    pen: 'm16 3 5 5-12 12-6 1 1-6zM14 5l5 5M4 16l4 4',
    people: 'M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2m20 0v-2a4 4 0 0 0-3-3.87M16 3a4 4 0 0 1 0 8M13 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0',
    memory: 'M4 4h6a3 3 0 0 1 2 1 3 3 0 0 1 2-1h6v16h-6a3 3 0 0 0-2 1 3 3 0 0 0-2-1H4zM12 5v16M7 8h2m6 0h2M7 12h2m6 0h2',
    review: 'M12 3 3 7v6c0 5 9 8 9 8s9-3 9-8V7zM8 12l3 3 5-6',
    branch: 'M6 3v12m12-7v4a5 5 0 0 1-5 5H9M8 5a2 2 0 1 1-4 0 2 2 0 0 1 4 0m12 1a2 2 0 1 1-4 0 2 2 0 0 1 4 0M8 19a2 2 0 1 1-4 0 2 2 0 0 1 4 0',
    task: 'M9 3h6v4H9zM8 5H5v16h14V5h-3M8 12h8m-8 4h5',
    settings: 'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8M9 3l-1 3-3 1-2 4 2 2-1 3 3 3 3-1 2 3 4-1 1-3 3-1 1-4-2-2 1-3-3-3-3 1z',
    chevron: 'm9 5 7 7-7 7', down: 'm6 9 6 6 6-6', arrow: 'M4 12h16m-6-6 6 6-6 6', plus: 'M12 5v14M5 12h14',
    export: 'M12 3v12m-5-5 5 5 5-5M4 15v6h16v-6', clock: 'M12 8v5l3 2M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0',
    file: 'M14 2H5v20h14V7zM14 2v5h5M8 12h8m-8 4h6', lock: 'M6 11h12v10H6zM8 11V7a4 4 0 0 1 8 0v4', unlock: 'M6 11h12v10H6zM8 11V7a4 4 0 0 1 7-3',
    check: 'm5 12 4 4L19 6', close: 'm6 6 12 12M6 18 18 6', search: 'M21 21l-5-5M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0',
    spark: 'm12 2 2.7 7.3L22 12l-7.3 2.7L12 22l-2.7-7.3L2 12l7.3-2.7z', flag: 'M5 22V3h14l-3 5 3 5H5',
    info: 'M12 11v6m0-10v1M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0',
    coin: 'M12 3v18m4-13c-1-3-9-2-8 2 1 3 8 1 8 5 0 4-7 5-9 1',
    eye: 'M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0',
    menu: 'M4 6h16M4 12h16M4 18h16', save: 'M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h12l4 4v12a2 2 0 0 1-2 2M7 3v6h10V3M7 21v-8h10v8',
    focus: 'M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5', dice: 'M5 3h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2M7 7h.01M17 7h.01M12 12h.01M7 17h.01M17 17h.01',
    play: 'm8 4 12 8-12 8z', pause: 'M8 4v16M16 4v16', stop: 'M5 5h14v14H5z', upload: 'M12 16V3m-5 5 5-5 5 5M4 15v6h16v-6', link: 'm10 13 4-4M8 15l-2 2a3 3 0 0 1-4-4l5-5a3 3 0 0 1 4 0m2 1 2-2a3 3 0 0 1 4 4l-5 5a3 3 0 0 1-4 0',
    book: 'M4 3h16v18H4zM7 3v18M11 8h5m-5 4h5', leaf: 'M20 3C7 3 2 8 5 15s15 7 15-12M4 21l11-12',
    refresh: 'M20 7a9 9 0 1 0 1 8M20 2v6h-6', edit: 'm16 3 5 5-12 12-6 1 1-6zM14 5l5 5'
};
const icon = (name, size = 17) => `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.55" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${pathIcons[name] || pathIcons.file}"/></svg>`;
const btn = (label, action, cls = '', extra = '') => `<button type="button" class="btn ${cls}" data-action="${action}" ${extra}>${label}</button>`;
const tag = (label, cls = '') => `<span class="tag ${cls}">${label}</span>`;
const empty = (title, action = '', label = '') => `<div class="empty">${icon('leaf', 27)}${title}${action ? '<br>' + btn(label, action, 'small') : ''}</div>`;
const notice = (text, cls = '') => `<div class="notice ${cls}">${icon('info', 15)}<div>${text}</div></div>`;
const PAGES = { overview: ['作品总览', 'OVERVIEW', '一部好故事，值得被认真记住。', 'home'], timeline: ['总时间线', 'STORY TIMELINE', '先确定方向，再为每一步选择建立因果。', 'timeline'], planner: ['卷与剧情规划', 'ROLLING PLAN', '全书保持方向，眼前的几章逐步清晰。', 'plan'], writer: ['写作工作台', 'MANUSCRIPT', '把人物的选择，写进下一页。', 'pen'], characters: ['人物与世界', 'CHARACTERS & WORLD', '人物所经历的，都会留在故事里。', 'people'], memory: ['记忆与伏笔', 'STORY MEMORY', '回到原文，让每一次回响都有来处。', 'memory'], review: ['审校中心', 'EDITORIAL REVIEW', '明确错误、待复核判断与可选建议，分别处理。', 'review'], versions: ['分支与版本', 'BRANCHES & HISTORY', '每次选择都有记录，每段文字都可以找回。', 'branch'], tasks: ['任务与用量', 'TASKS & USAGE', '写作过程可暂停、可检查、可恢复。', 'task'], settings: ['模型与创作设置', 'WORKSPACE SETTINGS', '你的模型、规则与故事，由你掌控。', 'settings'] };
const G = { page: 'overview', project: null, branch: null, snap: null, projects: [], provider: {}, editor: null, editorKind: null, dirty: false, saving: null, saveTimer: null, volume: null, timelineMode: 'world', memoryTab: 'all', memoryQuery: '', memoryPOV: '', memoryResults: null, reviewDraft: null, reviewFilter: 'all', focus: false, requests: 0 };
let modalSubmit = null, pollTimer = null;
const S = () => G.snap?.state;
const storyTimeUnit = () => ({year:['年',365],month:['月',365/12],era:['纪元',3650000],hour:['小时',1/24],day:['日',1]}[S()?.contract.timeline_unit||'year']||['年',365]);
const storyTimeValue = value => value==null?'':Number(value)/storyTimeUnit()[1];
const storyTimeCoordinate = value => Math.round(Number(value)*storyTimeUnit()[1]*1e9)/1e9;
const storyTime = value => value==null?'时间待定':Number(value)===0?'开篇':(storyTimeUnit()[0]==='年'&&Number(value)<365?'开篇当年 · 第 '+(Math.floor(Number(value)/(365/12))+1)+' 月':'开篇后 '+Number(storyTimeValue(value).toFixed(4))+' '+storyTimeUnit()[0]);
const storyTimeRange = (a,b) => a===b?storyTime(a):storyTime(a)+' 至 '+storyTime(b);
const head = () => G.snap?.branch.head;
const byId = (arr, id) => (arr || []).find(x => x.id === id);
const characterName = id => (byId(S()?.characters, id) || byId(G.snap?.current_characters, id))?.name || '未指定视角';
const volumeName = id => { const v = byId(S()?.volumes, id); return v ? `第${v.seq}卷 · ${v.title}` : '未指定卷'; };
const shortHead = () => head()?.slice(-8) || '—';
const scope = () => ({ project_id: G.project, branch_id: G.branch });
PAGES.models = ['模型管理', 'MODEL CONNECTIONS', '保存多组 API，为每项工作选择模型。', 'settings'];
PAGES.settings = ['创作设置', 'WRITING SETTINGS', '设定故事方向、创作方法和语言规则。', 'settings'];
PAGES.story_tasks = ['一键规划任务', 'STORY PLANNING TASKS', '查看进度、找回结果，从暂停处继续。', 'plan'];
async function api(path, body = null, query = {}) {
    const url = new URL('/api/' + path, location.origin);
    if (body === null)
        Object.entries({ ...scope(), ...query }).forEach(([k, v]) => v != null && url.searchParams.set(k, v));
    const res = await fetch(url, { method: body === null ? 'GET' : 'POST', headers: body === null ? {} : { 'Content-Type': 'application/json' }, body: body === null ? undefined : JSON.stringify({ ...scope(), ...body }) });
    const data = await res.json();
    if (!res.ok) {
        const e = new Error(data.error?.message || '请求失败');
        e.code = data.error?.code;
        e.details = data.error?.details;
        throw e;
    }
    return data;
}
function toast(message, error = false) { const e = document.createElement('div'); e.className = 'toast' + (error ? ' error' : ''); e.textContent = message; $('#toasts').append(e); setTimeout(() => e.remove(), error ? 9000 : 5000); }
async function refresh() {
    const owner = scope(), id = G.refreshSequence = (G.refreshSequence || 0) + 1;
    const [data, projects] = await Promise.all([api('state', null, owner), api('projects')]);
    if (!sameScope(owner) || G.refreshSequence !== id)
        return false;
    G.snap = data;
    G.branch = data.branch.id;
    G.projects = projects.projects;
    if (G.editorKind === 'draft' && G.editor) {
        const c = data.state.chapters.find(c => c.id === G.editor.chapter_id);
        if (c)
            G.editor.seq = c.seq;
    }
    updateURL();
    return true;
}
function updateURL() {
    const u = new URL(location.href);
    for (const [key, value] of Object.entries({ project: G.project, branch: G.branch, volume: G.volume, chapter: G.page === 'writer' ? G.editor?.chapter_id : null, draft: G.page === 'writer' && G.editorKind === 'draft' ? G.editor?.id : null, event: G.page === 'timeline' ? G.timelineFocus : null })) {
        if (value)
            u.searchParams.set(key, value);
        else
            u.searchParams.delete(key);
    }
    u.hash = G.page;
    history.replaceState(null, '', u);
}
function pageHeading(actions = '') { const p = PAGES[G.page]; if(G.snap&&['overview','planner','characters'].includes(G.page))actions=btn('AI 一键规划','story-planner','primary')+btn('任务与用量','nav','','data-page="tasks"')+actions; if(G.page==='styles')actions=btn('按书名查找全文','book-find')+actions; return `<div class="page-heading"><div><div class="eyebrow">${p[1]}</div><h1>${p[0]}</h1><p>${p[2]}</p></div><div class="row wrap">${actions}</div></div>${G.snap&&['overview','planner','characters','writer'].includes(G.page)?storyUI.activityPlaceholder():''}`; }
function sidebar() {
    return `<aside class="sidebar">
      <div class="brand"><div class="brand-symbol">叙</div><div><div class="brand-word">叙事</div><div class="brand-english">NARRA STUDIO</div></div></div>
      <div class="project-switch"><div class="eyebrow">CURRENT NOVEL</div><select id="project-select" aria-label="切换作品">${G.projects.map(p => `<option value="${h(p.id)}" ${p.id === G.project ? 'selected' : ''}>${h(p.title)}${p.imported ? ' · 导入' : ''}</option>`).join('') || '<option>新建你的第一部作品</option>'}</select><div class="spread mt8"><small>${h(S()?.contract.genre || '从一个想法开始')}</small>${routeButton(icon('plus', 13), 'project-list', '', 'text-btn')}</div></div>
      <div class="nav-group-label">创作空间</div><nav aria-label="主要导航">${['overview', 'timeline', 'planner', 'writer', 'characters', 'memory', 'styles'].map(navItem).join('')}</nav>
      <div class="nav-group-label mt">回顾与管理</div><nav aria-label="作品管理">${['review', 'versions', 'tasks'].map(navItem).join('')}</nav>
      <div class="sidebar-bottom">${navItem('models')}${navItem('settings')}<div class="local-status"><span class="status-dot"></span><span>本地保存 · 随时继续</span></div></div>
    </aside><div class="mobile-overlay" data-action="menu"></div>`;
}
function navItem(key) { return `<button class="nav-item ${G.page === key ? 'active' : ''}" data-action="nav" data-page="${key}" ${G.page === key ? 'aria-current="page"' : ''}>${icon(PAGES[key][3], 16)}<span>${PAGES[key][0]}</span>${key === 'review' && G.snap?.drafts.some(reviewPendingDraft) ? `<span class="nav-count">${G.snap.drafts.filter(reviewPendingDraft).length}</span>` : ''}</button>`; }
function topbar() {
    return `<header class="topbar"><div class="row"><button class="btn ghost icon-only mobile-menu" data-action="menu" aria-label="打开导航">${icon('menu')}</button><div class="breadcrumb">${routeButton('我的作品', 'project-list')}${icon('chevron', 10)}${routeButton(h(S()?.contract.title || '新作品'), 'nav', 'data-page="overview"', 'breadcrumb-link')}<span class="page-crumb">${icon('chevron', 10)} ${PAGES[G.page][0]}</span></div></div><div class="row gap6">${G.snap ? `<select class="branch-select" id="branch-select" aria-label="切换故事分支">${G.snap.branches.map(b => `<option value="${h(b.id)}" ${b.id === G.branch ? 'selected' : ''}>⑂ ${h(b.name)}</option>`).join('')}</select><span class="top-divider"></span>` : ''}${btn(icon('export', 14) + '<span class="export-label">导出作品</span>', 'export')}${btn(icon('pen', 13) + '继续创作', 'continue', 'primary')}</div></header>`;
}
function renderShell() { document.body.classList.toggle('focus-mode', G.focus); $('#app').innerHTML = `<div class="app-shell">${sidebar()}<div class="workspace">${topbar()}<main class="main" id="main"></main></div></div>`; renderPage(); }
async function navigate(page) {
    const owner=scope(), ticket=G.navigationRequest=(G.navigationRequest||0)+1;
    await saveEditor();
    if(!sameScope(owner)||G.navigationRequest!==ticket)return;
    G.page = PAGES[page] ? page : 'overview';
    document.body.classList.remove('nav-open');
    if (G.page === 'writer' && !G.editor && G.snap) {
        const draft = G.snap.drafts.find(reviewPendingDraft);
        const chapter = [...S().chapters].sort((a, b) => b.seq - a.seq)[0];
        if (draft)
            return loadEditor(draft.id, 'draft');
        if (chapter)
            return loadEditor(chapter.revision_id, 'revision');
    }
    updateURL();
    renderShell();
    window.scrollTo(0, 0);
    if(G.page==='review')await G.reviewSyncPromise;
}
function renderPage() {
    if(G.page==='story_tasks'){G.page='tasks';updateURL();}
    clearTimeout(pollTimer);
    storyUI.stopActivity();
    const el = $('#main');
    if (G.page === 'models') return renderModels(el);
    if (!G.snap && G.page==='tasks') { renderTasks(el).catch(e=>toast(e.message,true)); return; }
    if (!G.snap) {
        el.innerHTML = `<div class="welcome"><div class="brand-symbol">叙</div><h1>故事，从这里开始。</h1><p>写下一个想法，或让 AI 帮你寻找开端。</p><div class="row wrap" style="justify-content:center">${btn('新建作品', 'new-project', 'primary')}${btn(icon('spark', 13) + 'AI 随机构思', 'new-project-ai')}${btn('导入作品', 'import-project')}${btn('任务与用量','nav','','data-page="tasks"')}</div><button class="text-btn mt" data-action="model-settings">${G.provider.configured ? '管理模型连接' : '连接写作模型'} ${icon('arrow', 12)}</button></div>`;
        return;
    }
    const renders = { overview: renderOverview, timeline: renderTimeline, planner: renderPlanner, writer: renderWriter, characters: storyUI.renderWorld, memory: renderMemory, styles: renderStyles, review: renderReview, versions: renderVersions, tasks: renderTasks, story_tasks: storyUI.renderTaskPage, settings: renderSettings };
    Promise.resolve(renders[G.page](el)).catch(e => toast(e.message, true));
    storyUI.startActivity();
}
function currentVolume() { return byId(S()?.volumes, G.volume) || byId(S()?.volumes, G.editor?.volume_id) || byId(S()?.volumes, S()?.plans[0]?.volume_id) || S()?.volumes[0]; }
function planIsWritten(p) { return S().chapters.some(c => c.plan_id === p.id || c.id === p.chapter_id || (!c.plan_id && c.volume_id === p.volume_id && c.title === p.title)); }
function nextPlan() { return S().plans.find(p => !planIsWritten(p)); }
function renderOverview(el) {
    const s = S(), c = G.snap.counts, vol = currentVolume(), plan = nextPlan(), draft = G.snap.drafts.find(reviewPendingDraft), progress = c.chars / s.contract.target_chars * 100;
    const recent = [...s.chapters].sort((a, b) => b.seq - a.seq).slice(0, 5);
    const milestones = s.milestones.filter(m => m.day == null || m.day >= s.world_day).sort((a, b) => (a.day ?? Infinity) - (b.day ?? Infinity)).slice(0, 3);
    const stats = [
        ['正文字数', num(c.chars), '字', '目标 ' + num(s.contract.target_chars) + ' 字', 'writer', 'pen'],
        ['章节', c.chapters, '章', G.snap.drafts.filter(reviewPendingDraft).length + ' 份草稿待处理', 'writer', 'file'],
        ['记忆与伏笔', c.confirmed_facts, '条', c.open_promises + ' 个承诺待回应', 'memory', 'memory'],
        ['故事时间', Number(storyTimeValue(s.world_day).toFixed(3)), storyTimeUnit()[0], G.snap.timeline.blocked ? G.snap.timeline.blocked + ' 处行程待调整' : '查看事件与行程', 'timeline', 'clock']
    ];
    el.innerHTML = pageHeading(btn(icon('settings', 13) + '作品设定', 'edit-contract') + btn(icon('plus', 13) + '新建作品', 'new-project', 'ghost')) +
        `<section class="hero"><div class="hero-text"><div class="eyebrow">${s.contract.demo ? 'DEMO · ' : ''}YOUR STORY, IN THE MAKING</div><h2>${h(s.contract.title)}</h2><p>${h(s.contract.theme || s.contract.conflict || '从人物当下的一个选择，开始下一章。')}</p>${btn('继续写作 ' + icon('arrow', 12), 'continue')}</div><div class="hero-art" aria-hidden="true"><svg viewBox="0 0 280 130" fill="none"><path d="M10 112Q40 96 67 103T119 77 168 83 214 42 267 16" stroke="#d9d9b7" stroke-width="1.2" stroke-dasharray="3 5"/><circle cx="67" cy="103" r="4" fill="#a4b394"/><circle cx="119" cy="77" r="4" fill="#a4b394"/><circle cx="168" cy="83" r="6" fill="#d6b18b"/><circle cx="168" cy="83" r="13" stroke="#d6b18b" opacity=".3"/><circle cx="214" cy="42" r="4" stroke="#c3ceb1"/><circle cx="267" cy="16" r="4" stroke="#c3ceb1"/></svg></div></section>
      <div class="stats-grid">${stats.map(([label, value, unit, note, page, ico], i) => `<button class="card stat clickable" data-action="nav" data-page="${page}"><div class="stat-label">${label}${icon(ico, 14)}</div><div class="stat-value">${value}<small>${unit}</small></div><div class="stat-bottom">${note} ${icon('arrow', 10)}</div>${i === 0 ? `<div class="progress"><span style="width:${Math.min(100, progress)}%"></span></div>` : ''}</button>`).join('')}</div>
      <div class="dashboard-grid"><div class="stack">
        <section class="card"><div class="card-head"><h2>接着写这一章</h2>${tag(draft ? '编辑中' : '近期计划', draft ? 'orange' : '')}</div><div class="continue-card"><div class="volume-label">${routeButton(icon('book', 13) + ' ' + h(volumeName(draft?.volume_id || plan?.volume_id || vol.id)), 'open-volume', `data-id="${h(draft?.volume_id || plan?.volume_id || vol.id)}"`)}</div><div class="spread">${routeButton(h(draft?.title || plan?.title || '故事的第一步'), 'continue', '', 'continue-title title-button')}<span class="chapter-number">${String(draft?.seq || Math.max(...s.chapters.map(c => c.seq), 0) + 1).padStart(3, '0')}</span></div><p class="continue-desc">${h(draft?.goal || plan?.goal || '安排一个场景，让人物有所行动。')}</p><div class="row wrap">${btn(icon('pen', 13) + '继续编辑', 'continue', 'primary')}${btn(icon('spark', 13) + 'AI 写作', 'generate')}${btn(icon('plus', 13) + '新建章节', 'new-draft')}</div><div class="mini-labels">${routeButton(icon('people', 11) + ' ' + h(characterName(draft?.pov || plan?.pov)), 'view-character', `data-id="${h(draft?.pov || plan?.pov || '')}"`)}<span>${icon('plan', 11)}${(draft?.scenes || plan?.scenes || []).length} 个场景</span>${draft ? wordLabel(draft, true) : `<span>目标 ${num(s.contract.chapter_target)} 字</span>`}</div></div></section>
        <section class="card"><div class="card-head"><h2>章节与字数</h2>${routeButton('全部章节 ' + icon('arrow', 12), 'nav', 'data-page="writer"')}</div><div class="chapter-list-body">${recent.map(ch => `<div class="recent-entry"><button class="recent-row" data-action="open-chapter" data-id="${h(ch.revision_id)}"><span class="recent-icon">${icon('file', 15)}</span><span class="grow"><span class="recent-title">第${ch.seq}章 · ${h(ch.title)}</span><span class="recent-meta" style="display:block">${h(volumeName(ch.volume_id))} · ${h(storyTime(ch.world_start))}</span></span>${wordLabel(ch, true)}${icon('chevron', 12)}</button>${btn(icon('menu', 13), 'chapter-options', 'ghost small', `data-id="${h(ch.id)}" aria-label="管理章节 ${h(ch.title)}"`)}</div>`).join('') || empty('从你的第一章开始。', 'new-draft', '新建章节')}</div></section>
      </div><div class="stack">
        <section class="card"><div class="card-head"><h2>接下来的事件</h2>${routeButton('时间线 ' + icon('arrow', 12), 'nav', 'data-page="timeline"')}</div><div class="timeline-mini">${milestones.map((m, i) => `<button class="timeline-mini-item timeline-link" data-action="open-milestone" data-id="${h(m.id)}"><span class="timeline-mini-dot ${i === 0 ? 'current' : ''}"></span><span class="grow"><span class="timeline-mini-label">${h(volumeName(m.volume_id).split(' · ')[0])} · ${m.day == null ? '日期待定' : storyTime(m.day)}</span><span class="timeline-mini-title" style="display:block">${h(m.title)}</span><span class="timeline-mini-label">${h(m.participation || '待安排主角介入')}</span></span>${icon('chevron', 12)}</button>`).join('')}</div></section>
        <section class="card card-pad"><h3>让文字更贴近你的偏好</h3><p class="subtle mt8">上传喜欢的小说或片段，提炼语言、叙事和人物描写方法。</p><div class="row wrap mt">${btn(icon('upload', 13) + '添加样本', 'nav', '', 'data-page="styles"')}</div></section>
        <section class="card"><div class="card-head"><h2>继续整理</h2></div><div class="health-list">${[['人物与关系', 'characters', 'people'], ['审核与修改意见', 'review', 'review'], ['任务进度与用量', 'tasks', 'task'], ['故事版本与恢复', 'versions', 'branch']].map(([label, page, ico]) => `<button class="health-line row-link" data-action="nav" data-page="${page}">${icon(ico, 13)}<span class="grow">${label}</span>${icon('chevron', 11)}</button>`).join('')}</div></section>
      </div></div>
      <div class="workflow-row">${[['01', '作品设定', '确定主题与表达', 'edit-contract', ''], ['02', '剧情规划', '安排事件与场景', 'nav', 'planner'], ['03', '写作', '写下人物的选择', 'nav', 'writer'], ['04', '审核', '逐章打磨语言与剧情', 'nav', 'review']].map(([n, title, desc, action, page]) => `<button class="workflow-step row-link" data-action="${action}" ${page ? `data-page="${page}"` : ''}><span class="step-num">${n}</span><span><strong>${title}</strong><span class="subtle" style="display:block;font-size:10px">${desc}</span></span></button>`).join('')}</div>`;
}
function volumeOptions(selected, all = false) { return `${all ? '<option value="">全部卷</option>' : ''}${S().volumes.map(v => `<option value="${h(v.id)}" ${v.id === selected ? 'selected' : ''}>第${v.seq}卷 · ${h(v.title)}</option>`).join('')}`; }
function characterOptions(selected, blank = true) { const people=[...S().characters,...(G.snap.current_characters||[]).filter(c=>!S().characters.some(p=>p.id===c.id))];return `${blank ? '<option value="">未指定</option>' : ''}${people.map(c => `<option value="${c.id}" ${c.id === selected ? 'selected' : ''}>${h(c.name)}</option>`).join('')}`; }
function renderTimeline(el) {
    const s = S(), items = s.milestones.filter(m => !G.volume || m.volume_id === G.volume), validation = G.snap.timeline;
    el.innerHTML = pageHeading(btn(icon('clock', 13) + '行程推演', 'validate-timeline') + btn(icon('plus', 13) + '添加事件', 'edit-milestone', 'primary')) +
        `<div class="tabs">${[['world', '世界时间'], ['narrative', '章节顺序'], ['disclosure', '信息与披露']].map(([id, label]) => `<button class="tab ${G.timelineMode === id ? 'active' : ''}" data-action="timeline-mode" data-id="${id}">${label}</button>`).join('')}<span class="grow"></span>${routeButton(storyTime(s.world_day), 'world-time')}</div>
       <div class="filter-bar"><select id="timeline-volume" class="input" style="max-width:260px">${volumeOptions(G.volume, true)}</select>${G.volume ? btn('进入本卷规划 ' + icon('arrow', 12), 'open-volume', 'small', `data-id="${h(G.volume)}"`) : ''}<span class="subtle">点击事件或章节，直接查看和编辑。</span></div>`;
    if (G.timelineMode === 'narrative') {
        el.innerHTML += `<section class="card"><table class="table interactive-table"><thead><tr><th>章节</th><th>世界时间</th><th>视角</th><th>字数</th><th></th></tr></thead><tbody>${[...s.chapters].sort((a, b) => a.seq - b.seq).map(c => `<tr><td>${routeButton('第' + c.seq + '章 · ' + h(c.title), 'open-chapter', `data-id="${h(c.revision_id)}"`)}</td><td>${h(storyTimeRange(c.world_start,c.world_end))}</td><td>${routeButton(h(characterName(c.pov)), 'view-character', `data-id="${h(c.pov || '')}"`)}</td><td>${wordLabel(c, true)}</td><td>${btn(icon('menu', 12), 'chapter-options', 'ghost small', `data-id="${h(c.id)}" aria-label="章节操作"`)}</td></tr>`).join('')}</tbody></table>${s.chapters.length ? '' : empty('写下第一章后，章节会出现在这里。', 'new-draft', '开始写作')}</section>`;
        return;
    }
    if (G.timelineMode === 'disclosure') {
        el.innerHTML += `<div class="stack">${s.facts.map(f => `<section class="card card-pad"><div class="spread">${factKindTag(f.kind)}${btn('编辑', 'edit-fact', 'small ghost', `data-id="${h(f.id)}"`)}</div><button class="fact-title title-button" data-action="edit-fact" data-id="${h(f.id)}">${h(f.text)}</button><div class="source-line mt8">${icon('people', 12)}${(f.known_by || []).map(id => routeButton(h(characterName(id)), 'view-character', `data-id="${h(id)}"`)).join('、') || '待安排获知人物'} · ${h(storyTime(f.acquired_day))}获知</div>${f.source?.revision_id ? routeButton('查看原文 ' + icon('arrow', 11), 'view-source', `data-id="${h(f.source.revision_id)}"`) : `<p class="source-line mt8">${h(sourceLabel(f.source))}</p>`}</section>`).join('') || empty('添加记忆后，在这里查看各个人物的获知过程。', 'edit-fact', '添加记忆')}</div>`;
        return;
    }
    el.innerHTML += `<div class="milestone-list mt">${items.map(m => { const v = byId(s.volumes, m.volume_id), r = validation.results.find(x => x.id === m.id); return `<div class="milestone-row ${m.id === G.timelineFocus ? 'is-focused' : ''}" id="event-${h(m.id)}"><div class="milestone-date">${m.day ?? '—'}<small>${m.day == null ? '日期待定' : '世界 / 天'}</small></div><div class="milestone-track"><span></span></div><section class="card milestone-card"><div class="spread"><div>${routeButton('第' + v.seq + '卷 · ' + h(v.title), 'open-volume', `data-id="${h(v.id)}"`)}<h3 class="mt8">${routeButton(h(m.title), 'edit-milestone', `data-id="${h(m.id)}"`, 'title-button')}</h3></div>${btn(icon('edit', 13), 'edit-milestone', 'ghost icon-only', `data-id="${h(m.id)}" aria-label="编辑事件"`)}</div><p class="milestone-body">${h(m.cause || '补充推动这件事发生的原因。')}<br>${h(m.participation || '安排主角的参与方式。')}</p><div class="lock-row">${[['time', '时间'], ['core_event', '核心'], ['participation', '介入'], ['outcome', '结果']].map(([key, label]) => `<span class="lock-pill ${m.locks[key] ? 'locked' : ''}">${icon(m.locks[key] ? 'lock' : 'unlock', 10)}${label}${m.locks[key] ? '锁定' : '开放'}</span>`).join('')}${tag(m.occurred_chapter_id ? '已发生' : '计划中', m.occurred_chapter_id ? '' : 'gray')}</div>${r ? `<p class="source-line mt8 ${r.status === 'blocked' ? 'error-text' : ''}">${icon('clock', 11)}${h(r.message)}</p>` : ''}<div class="row wrap mt">${btn('本卷规划', 'open-volume', 'small', `data-id="${h(v.id)}"`)}${btn('写相关章节', 'write-volume', 'small', `data-id="${h(v.id)}"`)}${m.occurred_chapter_id ? btn('查看发生章节', 'open-logical-chapter', 'small', `data-id="${h(m.occurred_chapter_id)}"`) : ''}</div></section></div>`; }).join('')}</div>`;
    if (G.timelineFocus)
        $('#event-' + G.timelineFocus)?.scrollIntoView?.({ block: 'center', behavior: 'smooth' });
}
function characterStatusLabel(c){return ({planned:'计划登场',referenced:'正文已提及',appeared:'正文已登场'})[c.introduction_status]||'人物档案';}
function renderCharacters(el) { const s = { ...S(), characters: G.snap.current_characters || S().characters }; el.innerHTML = pageHeading(btn(icon('plus', 13) + '添加人物', 'edit-character', 'primary')) + `<div class="three-col">${s.characters.map(c => `<article class="card person-card" tabindex="0" role="button" data-action="view-character" data-id="${c.id}" aria-label="查看${h(c.name)}"><div class="row"><div class="person-avatar">${h(c.name.slice(-1))}</div><div><h3>${h(c.name)}</h3><span class="subtle" style="font-size:10px">${h(c.role)}</span>${c.introduction_status?tag(characterStatusLabel(c),c.introduction_status==='planned'?'gray':''):''}</div></div><div class="goal"><span class="eyebrow" style="font-size:8px">${c.introduction_status==='planned'?'剧情需要':'当前驱动'}</span><p class="mt8">${h((c.introduction_status==='planned'?c.entrance_reason:c.goal) || '待定')}</p></div><footer><span>${icon('flag', 11)} ${h((c.introduction_status==='planned'?c.first_appearance:c.location) || '位置待定')}</span><span>${icon('memory', 11)} ${s.facts.filter(f => (f.known_by || []).includes(c.id)).length} 条已知</span></footer></article>`).join('') || `<div class="card">${empty('从一个真正有所渴望的人开始。', 'edit-character', '添加主角')}</div>`}</div><div class="two-col mt"><section class="card"><div class="card-head"><h2>关系具有方向</h2>${tag('事件与依据')}</div><div class="card-pad" style="padding-top:0">${s.characters.flatMap(c => (c.relations || []).map(r => `<div class="row" style="padding:13px 0;border-top:1px solid var(--line)"><span class="tag">${h(c.name)} ${icon('arrow', 10)} ${h(characterName(r.target))}</span><span class="subtle" style="font-size:11px">${h(r.text)}</span></div>`)).join('') || '<p class="subtle">在人物档案中记录关系的变化和原因。</p>'}</div></section><section class="note-card"><h3>人物怎样变得鲜活</h3><p>为人物补充独特的动作、口头习惯和相处方式。</p><button class="text-btn mt" data-action="nav" data-page="styles">学习人物描写方法 →</button></section></div>`; }
function factKindTag(kind) { return tag(({ author: '作者确认设定', world: '正文事实', belief: '人物信念', reader: '读者披露', passage: '原文证据' })[kind] || '待核实', ({ belief: 'orange', reader: 'blue', passage: 'gray' })[kind] || ''); }
function sourceLabel(source) {
    if (!source)
        return '来源待确认';
    return source.type === 'author' ? '作者确认 · ' + (source.note || '') : '正文版本 ' + source.revision_id?.slice(-8) + ' · 段落 ' + source.paragraph_id?.slice(-6);
}
function directoryHTML() {
    const s = S(), all = G.snap.drafts, groups = s.volumes.filter(v => s.chapters.some(c => c.volume_id === v.id) || all.some(d => d.volume_id === v.id));
    const row = (item, kind, revisionId = '') => {
        const active = kind === 'chapter' ? G.editorKind === 'revision' && G.editor?.revision_id === revisionId : G.editorKind === 'draft' && G.editor?.id === item.id;
        return `<div class="directory-row ${active ? 'active' : ''}" data-search="${h((item.seq + ' ' + item.title).toLowerCase())}"><button class="directory-item" data-action="${kind === 'chapter' ? 'view-saved-chapter' : 'open-draft'}" data-id="${h(kind === 'chapter' ? revisionId : item.id)}"><span class="directory-number">${item.seq}</span><span class="grow"><span class="directory-title">${h(chapterDisplayTitle(item))}</span><span class="directory-publication ${kind === 'chapter' ? 'saved' : 'pending'}">${kind === 'chapter' ? '正文 · 已保存' : h(chapterPublicationState(item).label)}</span><span class="directory-words">${num(item.chars || 0)} / ${num(wordTarget(item))} 字</span></span></button>${btn(icon('menu', 12), 'chapter-options', 'directory-more', `data-id="${h(kind === 'chapter' ? item.id : item.chapter_id)}" data-draft="${kind === 'chapter' ? '' : h(item.id)}" aria-label="章节操作"`)}</div>`;
    };
    const variants = (drafts, formal = false) => `<details class="directory-candidates" ${drafts.some(d => d.id === G.editor?.id) ? 'open' : ''}><summary>${formal ? '另有 ' + drafts.length + ' 份草稿' : '同一章节的 ' + drafts.length + ' 份候选稿'}</summary>${drafts.map((d, i) => `<div class="directory-candidate ${G.editor?.id === d.id ? 'active' : ''}"><button class="directory-item" data-action="open-draft" data-id="${h(d.id)}"><span class="grow"><span>${h(d.draft_variant_count > 1 ? candidateLabel(d) : d.origin_revision_id ? '修订草稿' : '候选稿 ' + (i + 1))} · ${num(d.chars)} 字</span><small>${h(chapterPublicationState(d).label)}</small></span></button>${btn(icon('menu', 11), 'chapter-options', 'directory-more', `data-id="${h(d.chapter_id)}" data-draft="${h(d.id)}" aria-label="草稿操作"`)}</div>`).join('')}</details>`;
    return `<div class="directory-head"><strong>章节目录</strong>${routeButton(icon('plus', 14), 'new-draft', '', 'text-btn')}</div><div class="chapter-search"><input class="field" id="chapter-search" aria-label="搜索章节" placeholder="搜索章号或标题…"></div><div class="directory-legend"><span>正文已保存</span><span>草稿未存正文</span></div><div class="directory-groups">${groups.map(v => {
        const chapters = s.chapters.filter(c => c.volume_id === v.id).sort((a, b) => a.seq - b.seq), fresh = new Map();
        all.filter(d => d.volume_id === v.id).forEach(d => {
            const key = chapterGroupKey(d);
            if (!key.startsWith('chapter:') || !chapters.some(c => 'chapter:' + c.id === key)) {
                if (!fresh.has(key))
                    fresh.set(key, []);
                fresh.get(key).push(d);
            }
        });
        return `<div class="directory-volume">${routeButton(icon('down', 10) + '第' + v.seq + '卷 · ' + h(v.title), 'open-volume', `data-id="${h(v.id)}"`)}</div>${chapters.map(c => { const drafts = all.filter(d => chapterGroupKey(d) === 'chapter:' + c.id); return `<div class="directory-chapter-group">${row(c, 'chapter', c.revision_id)}${drafts.length ? variants(drafts, true) : ''}</div>`; }).join('')}${[...fresh.values()].sort((a, b) => a[0].seq - b[0].seq).map(drafts => { const preferred = drafts.find(d => d.id === drafts[0].preferred_draft_id) || drafts.find(d => d.is_processing) || drafts[0]; return `<div class="directory-chapter-group">${row(preferred, 'draft')}${drafts.length > 1 ? variants(drafts) : ''}</div>`; }).join('')}`;
    }).join('') || '<p class="directory-empty">写下故事的第一章。</p>'}</div><div class="directory-footer">${routeButton(icon('trash', 12) + ' 回收站', 'show-trash')}${routeButton(icon('upload', 12) + ' 导入正文', 'import-text')}</div>`;
}
function renderWriter(el) {
    const d = G.editor, editable = G.editorKind === 'draft', w = wordStatus(d), character = byId(S().characters, d?.pov);
    el.innerHTML = pageHeading(btn(icon('trash', 12) + '回收站', 'show-trash') + btn(icon('plus', 12) + '新建章节', 'new-draft') + btn('连续 / 整卷写作', 'generate-batch') + btn(icon('spark', 12) + '续写下一章', 'generate', 'primary')) +
        `<section class="writer-activity-card" aria-label="写作任务进度"><div class="writing-connection" id="writer-activity-connection">正在连接…</div><div id="writer-activity" aria-live="polite"></div></section><section class="editor-shell"><aside class="editor-directory">${directoryHTML()}</aside><div class="editor-center">${d ? `
      <div class="editor-toolbar"><div class="row gap6">${tag(editable ? (d.origin_revision_id ? '修订草稿' : '章节草稿') : '已保存正文', editable ? '' : 'gray')}<span class="word-badge" id="word-count">${num(w.count)} 字</span></div><div class="row gap6">${editable ? `${btn('审核', 'review-current', 'small')}${btn(icon('spark', 11) + 'AI 修改', 'rewrite-current', 'small')}${editHistoryButton(d)}${btn('保存正文', 'accept-draft', 'small primary')}` : btn('重新审核', 'review-saved-chapter', 'small', `data-id="${h(d.revision_id)}"`) + btn('AI 修改', 'modify-saved-chapter', 'small', `data-id="${h(d.revision_id)}"`) + btn(icon('pen', 11) + '编辑当前章节', 'edit-current', 'small primary')}${btn(icon('focus', 12), 'focus', 'small icon-only', 'aria-label="专注写作"')}</div></div>
      <div id="chapter-publication">${publicationPanelHTML(d, G.editorKind, G.dirty)}</div><div class="chapter-wordbar"><span id="chapter-word-progress">${wordLabel(d)}</span><label class="target-input">目标 <input id="chapter-target" type="number" min="1" max="100000" step="1" value="${w.target}" aria-label="本章目标字数" ${editable ? '' : 'disabled'}> 字</label><div class="progress"><span id="chapter-progress-fill" style="width:${w.percent}%"></span></div></div>
      <div class="editor-scroll"><div class="editor-heading">第 ${d.seq} 章 · ${routeButton(h(volumeName(d.volume_id)), 'open-volume', `data-id="${h(d.volume_id)}"`)}</div><input class="chapter-title-input" id="chapter-title" aria-label="章节标题" value="${h(d.title)}" ${editable ? '' : 'readonly'}><textarea class="chapter-body" id="chapter-body" aria-label="章节正文" ${editable ? '' : 'readonly'} spellcheck="false" placeholder="从一个动作、一句对白，或一个问题开始。">${h(d.text)}</textarea></div>
      <div class="editor-status"><span id="save-status">${editable ? draftStorageLabel(d, G.dirty) : '已保存正文 · 版本 ' + d.revision_id.slice(-8)}</span><span>${editable ? routeButton('章节信息', 'draft-meta') : ''} ${d.engine === 'demo' ? '· 离线示例' : ''}</span></div>` : `<div class="editor-empty">${icon('pen', 34)}<h2 class="mt">下一页，写什么？</h2><p>打开左侧章节，或开始新的一章。</p><div class="row">${btn('新建章节', 'new-draft', 'primary')}${btn('AI 写作', 'generate')}</div></div>`}</div>
      <aside class="editor-context"><div class="context-tabs"><span class="tab active">本章任务</span><button class="tab" data-action="context-evidence">参考资料</button>${editable ? routeButton(icon('settings', 12), 'draft-meta', '', 'text-btn') : ''}</div>
      <div class="context-section"><h3>${icon('flag', 12)}本章目标</h3><p>${h(d?.goal || '在章节信息里写下本章要完成的事。')}</p>${editable ? routeButton('调整本章任务 ' + icon('arrow', 11), 'draft-meta') : ''}</div>
      <div class="context-section"><h3>${icon('clock', 12)}世界时间</h3><p>${h(storyTimeRange(d?.world_start??S().world_day,d?.world_end??S().world_day))}</p>${routeButton('查看时间线 ' + icon('arrow', 11), 'nav', 'data-page="timeline"')}</div>
      <div class="context-section"><h3>${icon('people', 12)}视角人物</h3>${routeButton(`<span class="context-avatar">${h(characterName(d?.pov).slice(-1))}</span><strong>${h(characterName(d?.pov))}</strong>`, 'view-character', `data-id="${h(d?.pov || '')}"`, 'row row-link')}<p class="mt8">${h(character?.voice || '添加人物的表达习惯。')}</p></div>
      <div class="context-section"><h3>${icon('plan', 12)}场景安排</h3>${(d?.scenes || []).map((scene, i) => `<button class="scene-line row-link" data-action="draft-meta"><span class="scene-number">${String(i + 1).padStart(2, '0')}</span><span><strong>${h(scene.title)}</strong><small>${h(scene.purpose)} · ${h(scene.setting)}</small></span></button>`).join('') || '<p>添加场景，安排本章的起落。</p>'}</div>
      <div class="context-section"><h3>${icon('review', 12)}本章审核</h3>${d?.model_review ? `<div>${tag(d.model_review.passed ? '模型审核通过' : '有修改意见', d.model_review.passed ? '' : 'orange')}</div><p class="mt8">${h(d.model_review.summary)}</p>${routeButton('查看具体意见 ' + icon('arrow', 11), 'review-current-report')}` : '<p>写作完成后，模型会复审语言、人物与剧情。</p>'}</div>
      <div class="context-section"><h3>${icon('book', 12)}语言与参考样本</h3><p>具体细节、自然对白、稳定视角与场景节奏。</p>${routeButton('管理风格样本 ' + icon('arrow', 11), 'nav', 'data-page="styles"')}</div>
      </aside></section>`;
    if (d && G.highlightQuote) {
        const body = $('#chapter-body'), i = d.text.indexOf(G.highlightQuote);
        if (i >= 0) {
            body.focus();
            body.setSelectionRange(i, i + G.highlightQuote.length);
        }
        G.highlightQuote = null;
    }
    updatePublicationUI();
    startWriterActivity();
}
async function loadEditor(id, kind) {
    const owner = scope(), ticket = G.editorRequest = (G.editorRequest || 0) + 1;
    await saveEditor();
    if (!sameScope(owner) || G.editorRequest !== ticket)
        return;
    const editor = await api(kind === 'draft' ? 'draft' : 'revision', null, { ...owner, id });
    if (!sameScope(owner) || G.editorRequest !== ticket)
        return;
    if (kind === 'draft' && editor.status === 'trashed')
        throw new Error('章节已移到回收站，请先恢复。');
    G.editor = editor;
    G.editorKind = kind;
    G.dirty = false;
    G.page = 'writer';
    if (kind === 'draft' && editor.status === 'accepted') {
        const chapter = S().chapters.find(c => c.id === editor.chapter_id);
        if (chapter)
            return loadEditor(chapter.revision_id, 'revision');
    }
    updateURL();
    renderShell();
}
async function saveEditor() {
    clearTimeout(G.saveTimer);
    if (G.saving) {
        await G.saving;
        if (G.dirty)
            return saveEditor();
        return;
    }
    if (!G.dirty || G.editorKind !== 'draft' || !G.editor)
        return;
    const d = G.editor, epoch = G.editEpoch;
    G.dirty = false;
    const data = { id: d.id, version: d.version, title: d.title, text: d.text };
    if (d.target_chars != null)
        data.target_chars = d.target_chars;
    if ($('#save-status'))
        $('#save-status').textContent = '正在自动保存草稿…';
    G.saving = api('draft/save', data).then(saved => {
        if (G.editor?.id === saved.id) {
            if (epoch === G.editEpoch)
                G.editor = saved;
            else
                G.editor.version = saved.version;
        }
        const summary = G.snap?.drafts.find(item => item.id === saved.id);
        if (summary) {
            Object.assign(summary, saved, { chars: chars(saved.text), text_preview: saved.text.slice(0, 100) });
            delete summary.text;
        }
        updatePublicationUI();
        if ($('#save-status'))
            $('#save-status').textContent = G.dirty ? '草稿有新修改，继续自动保存…' : draftStorageLabel(G.editor);
    }).catch(e => {
        G.dirty = true;
        if ($('#save-status'))
            $('#save-status').textContent = '请重试保存';
        throw e;
    }).finally(() => { G.saving = null; });
    await G.saving;
    if (G.dirty)
        return saveEditor();
}
function markDirty() {
    G.dirty = true;
    G.editor.review = null;
    G.editor.model_review = null;
    G.editEpoch = (G.editEpoch || 0) + 1;
    if ($('#save-status'))
        $('#save-status').textContent = draftStorageLabel(G.editor, true);
    if ($('#word-count'))
        $('#word-count').textContent = num(chars(G.editor.text)) + ' 字';
    if ($('#chapter-word-progress'))
        $('#chapter-word-progress').innerHTML = wordLabel(G.editor);
    if ($('#chapter-progress-fill'))
        $('#chapter-progress-fill').style.width = wordStatus(G.editor).percent + '%';
    clearTimeout(G.saveTimer);
    updatePublicationUI();
    G.saveTimer = setTimeout(() => saveEditor().catch(e => toast(e.message, true)), 800);
}
const CATEGORY = { structure: '正文结构', language: '语言规范', repetition: '重复表达', meaning: '含义保护', timeline: '时间与逻辑', evidence: '状态证据' };
const SEVERITY = { must_fix: '必须修复', review: '需要复核', optional: '可选建议' };
function issueQuote(i) { return i.current_quote || i.source_spans?.[0]?.quote || ''; }
function issueHTML(i) { const q = issueQuote(i), s = i.extensions?.suggested_text; return `<article class="card issue-card ${i.severity} ${i.resolution !== 'open' ? 'resolved' : ''}"><div class="spread"><span class="row gap6">${tag(SEVERITY[i.severity], i.severity === 'must_fix' ? 'red' : i.severity === 'review' ? 'orange' : '')}${tag(CATEGORY[i.category] || i.category, 'gray')}</span><span class="source-line">${i.evidence_status === 'supported' ? '有明确依据' : '结合场景复核'}</span></div><h3>${h(i.explanation)}</h3>${q ? `<div class="quote">${h(q)}</div>` : ''}${s ? `<p class="explanation">建议表达：${h(s)}</p>` : ''}${i.uncertainty ? `<p class="explanation">${h(i.uncertainty)}</p>` : ''}<footer>${repairIssueButton(i)}${s ? btn('查看局部修改', 'issue-patch', 'small', `data-id="${i.issue_id}"`) : ''}${i.severity !== 'must_fix' && i.resolution === 'open' ? `<button class="text-btn" data-action="resolve-issue" data-id="${i.issue_id}">保留本次表达并说明理由</button>` : ''}${i.resolution !== 'open' ? `<span class="subtle">作者保留：${h(i.resolution_reason || '已记录')}</span>` : ''}<span class="grow"></span><span class="mono muted">${h(i.rule_ids.join(' · '))}</span></footer></article>`; }
function renderReview(el) {
    if (G.reviewVolume && !byId(S().volumes, G.reviewVolume))
        G.reviewVolume = '';
    G.reviewSyncState='loading';
    el.innerHTML = pageHeading(btn('刷新审核记录', 'refresh-review')+btn('查看待处理稿件', 'review-show-pending')+btn('查看已保存正文', 'review-show-saved')) + `<p class="review-sync-status" id="review-sync-status" role="status" aria-live="polite">正在同步审核记录…</p><div class="review-browser"><aside class="card review-catalog"><div class="review-catalog-head"><h2>查找章节</h2><span id="review-chapter-count"></span></div><div class="review-search-controls"><label for="review-chapter-search" class="sr-only">搜索章节</label><input class="field" id="review-chapter-search" value="${h(G.reviewQuery || '')}" placeholder="输入章号、标题或关键词"><select class="input" id="review-volume" aria-label="按卷筛选">${volumeOptions(G.reviewVolume || '', true)}</select><select class="input" id="review-state" aria-label="按审核状态筛选">${options([['pending', '待处理稿件'], ['ready', '审核通过待保存'], ['saved', '已保存正文'], ['all', '全部正文与草稿']], G.reviewState || 'pending')}</select></div><div id="review-chapter-list"></div><div class="review-catalog-pager" id="review-chapter-pager"></div></aside><div id="review-content"></div></div>`;
    renderReviewList();
    renderReviewContent();
    const ticket=G.reviewSyncTicket=(G.reviewSyncTicket||0)+1;
    G.reviewSyncPromise=updateReviewCenter(ticket,scope());
}
async function renderVersions(el) {
    el.innerHTML = pageHeading(btn(icon('branch', 13) + '创建故事分支', 'fork', 'primary')) + notice('分支共享分叉前的不可变历史。恢复会创建新提交，当前正文、事实和计划一起恢复，原来的版本继续保留。') + '<section class="card mt" id="history-list">' + empty('正在读取版本…') + '</section>';
    try {
        const owner = scope();
        const r = await api('history', null, owner);
        if (G.page !== 'versions' || !sameScope(owner))
            return;
        $('#history-list').innerHTML = r.commits.map((c, i) => `<article class="version-row"><span class="version-icon">${icon(i === 0 ? 'check' : 'branch', 15)}</span><div><div class="row"><h3>${h(c.message)}</h3>${i === 0 ? tag('当前 HEAD') : ''}</div><p class="source-line">${fmtTime(c.created_at)} · ${c.chapters} 章 · ${num(c.chars)} 字 · ${c.facts} 条记忆</p><span class="mono">${c.id.slice(-12)}${c.parent_id ? ' ← ' + c.parent_id.slice(-8) : ' · ROOT'}</span></div><div class="row gap6">${btn('查看对照', 'compare-commit', 'small', `data-id="${c.id}"`)}${i ? btn('恢复此版本', 'restore-commit', 'small', `data-id="${c.id}"`) : ''}</div></article>`).join('');
    }
    catch (e) {
        toast(e.message, true);
    }
}
const STATUS_NAMES = { queued: '排队中', preparing: '准备中', planning: '规划中', writing: '写作中', rewriting: '重写中', reviewing: '审校中', awaiting_accept: '等待采纳', committing: '提交中', completed: '已完成', paused: '已暂停', cancelled: '已取消', failed: '失败', blocked: '需要处理', running: '执行中', result_unknown: '调用结果未知' };
async function renderTasks(el) {
    el.innerHTML = pageHeading((G.snap ? btn('续写下一章', 'generate') + btn('连续写指定章数', 'generate-batch') + btn('AI 一键规划', 'story-planner') : '') + btn('新作品构思', 'new-project-ai')) + `<p class="source-line">集中查看当前分支的任务进度、结果和预算；新作品构思记录在各作品间共享。</p><div class="task-filters row wrap mt">${selectField('任务类型','task_kind',options([['all','全部类型'],['run','写作 / 审核 / 修改'],['story','一键规划'],['planning','规划补全 / 单项生成'],['sample','下载 / 风格学习'],['idea','新作品构思']],G.taskKind||'all'))}${selectField('任务状态','task_state',options([['all','全部状态'],['active','进行中'],['pending','需要处理'],['done','已完成']],G.taskState||'all'))}${field('查找任务','task_query',G.taskQuery||'',{placeholder:'名称或任务编号'})}${btn('刷新','task-refresh')}</div><div id="runs-content">${empty('正在读取任务…')}</div>`;
    G.taskSyncPromise=updateTasks();
    await G.taskSyncPromise;
}
async function updateTasks() {
    if (G.page !== 'tasks') return;
    clearTimeout(pollTimer);
    const owner=scope(), ticket=G.taskRequest=(G.taskRequest||0)+1;
    const current=()=>G.page==='tasks'&&sameScope(owner)&&G.taskRequest===ticket;
    try {
        const [data,center]=await Promise.all([G.snap?api('runs',null,owner):Promise.resolve({runs:[]}),api('tasks',null,owner)]);
        if (!current()) return;
        const serverHead = data.runs.find(r => r.progress?.head)?.progress.head;
        if (serverHead && serverHead !== head()) {
            await refresh();
            if (!current()) return;
        }
        G.runs = data.runs;
        G.taskData=center;G.taskOwner=owner;
        renderTaskContent();
    }
    catch (error) {
        if(current()&&$('#runs-content'))$('#runs-content').innerHTML=notice(h(error.message),'red');
    }
    if(current())pollTimer=setTimeout(updateTasks,2500);
}
const TASK_NAMES={run:'写作与审校',story:'一键规划',planning:'规划补全',sample:'下载与风格学习',idea:'新作品构思'};
const taskMoney=n=>n==null?'待核对':Number(n).toLocaleString('zh-CN',{maximumFractionDigits:8});
function taskStatus(t){return ({applied:'已保存',ready:'学习完成',uploaded:'待学习',processing:'下载 / 读取中',analyzing:'学习中',needs_review:'待保存结果',result_unknown:'调用待核对'})[t.status]||STATUS_NAMES[t.status]||t.status;}
function taskGroup(t){return ['running','queued','processing','analyzing'].includes(t.status)?'active':['completed','applied','ready','cancelled'].includes(t.status)?'done':'pending';}
function taskBudgetHTML(task, {compact=false, action=true}={}) {
    if(!task?.budget)return '';
    const b=task.budget;
    const notes=(b.account_usage?'Codex 调用计入账户用量，金额预算仅用于 API 调用。 ':'')+(b.unknown_calls?`${b.unknown_calls} 次调用费用待核对，已用金额仅含可计量部分。 `:'')+(b.estimated?'含保守估算。 ':'');
    return `<div class="task-budget${compact?' task-budget-compact':''}"><div class="row wrap"><span>已用 <strong>${taskMoney(b.spent)}</strong></span><span>预算 <strong>${b.limit==null?'未设置':taskMoney(b.limit)}</strong></span>${b.reserved?`<span>调用预留 <strong>${taskMoney(b.reserved)}</strong></span>`:''}<span>可用 <strong>${b.limit==null?'—':taskMoney(b.remaining)}</strong></span>${action?btn('追加预算','task-budget','small',`data-kind="${h(task.kind)}" data-id="${h(task.id)}"`):''}</div>${!compact||notes?`<p class="source-line">${notes}${compact?'':`${num(b.input_tokens)} 输入 / ${num(b.output_tokens)} 输出 token${b.unknown_tokens?'（部分用量待核对）':''}`}</p>`:''}</div>`;
}
function taskCanDelete(t) {
    if(!t||taskGroup(t)==='active'||t.can_delete===false)return false;
    const run=t.kind==='run'&&G.runs?.find(r=>r.id===t.id);
    return !run?.jobs?.some(j=>['preparing','planning','writing','rewriting','reviewing','committing'].includes(j.status));
}
function taskDeleteButton(t) {
    return taskCanDelete(t)?btn(icon('trash',11)+'删除记录','task-delete','small danger',`data-kind="${h(t.kind)}" data-id="${h(t.id)}"`):'';
}
function runControlsHTML(run, {compact=false}={}) {
    const waiting=run.jobs.some(j=>j.status==='awaiting_accept'),attr=`data-id="${h(run.id)}"`;
    return (run.status==='running'&&!waiting?btn(icon('pause',11)+'暂停','control-run','small',`${attr} data-control="pause"`):'')
        +(run.status==='paused'||(waiting&&run.payload.operation!=='rewrite')?btn(icon('play',11)+(run.payload.operation==='rewrite'?'继续修改':run.payload.operation==='review'?'恢复审核':'恢复并续写'),'control-run','small primary',`${attr} data-control="resume"`):'')
        +(!compact&&!['completed','cancelled'].includes(run.status)?btn('取消任务','control-run','small ghost',`${attr} data-control="cancel"`):'');
}
function taskRecordHTML(t) {
    const attr=`data-kind="${h(t.kind)}" data-id="${h(t.id)}"`;
    const run=t.kind==='run'&&G.runs?.find(r=>r.id===t.id);
    const resume=(t.kind==='story'&&t.status==='paused')||(['idea','planning'].includes(t.kind)&&t.status==='failed')||(t.kind==='sample'&&['uploaded','failed'].includes(t.status));
    let progress=t.progress,error=t.error;
    if(run){
        const job=run.jobs.find(j=>!['completed','cancelled'].includes(j.status))||run.jobs.at(-1),p=run.progress||{};
        const phase=job?`${job.chapter?.seq?'第 '+job.chapter.seq+' 章':'当前章'} · ${STATUS_NAMES[job.status]||job.status}`:'';
        const goal=run.payload.operation&&run.payload.operation!=='generate'?'':run.payload.writing_scope==='book'?bookProgressLabel(p.volume?.book):run.payload.writing_scope==='volume'?`${p.volume?.title||'本卷'} · ${num(p.volume?.chars)} / ${num(p.volume?.target_chars)} 字`:`已完成 ${p.completed_new_chapters??run.jobs.filter(j=>j.seq>0&&j.status==='completed').length} / ${num(run.payload.max_chapters)} 个新章节`;
        progress=[phase,goal].filter(Boolean).join(' · ');error=job?.error||error;
    }
    const controls=run?runControlsHTML(run,{compact:true}):resume?btn('从原进度继续','task-resume','small primary',attr):'';
    return `<section class="card task-record" data-task-id="${h(t.id)}"><div class="spread wrap gap6"><div><h3>${h(t.title)}</h3><p class="source-line">${fmtTime(t.created_at)} · ${h(t.id.slice(-6))}</p></div>${tag(taskStatus(t),taskGroup(t)==='pending'?'orange':'')}</div>${progress?`<p class="task-progress">${h(progress)}</p>`:''}${error?`<p class="task-error">${h(typeof error==='string'?error:error.message)}</p>`:''}${taskBudgetHTML(t,{compact:true,action:false})}<div class="spread wrap gap6 task-actions"><div class="row wrap gap6">${btn('查看详情','task-detail','small',attr)}${controls}${t.budget?btn('追加预算','task-budget','small',attr):''}</div>${taskDeleteButton(t)}</div></section>`;
}
function renderTaskContent() {
    if(G.page!=='tasks'||!G.taskOwner||!sameScope(G.taskOwner))return;
    const data=G.taskData||{}, totals=data.totals||{}, all=data.tasks||[], query=(G.taskQuery||'').trim().toLowerCase();
    const rank={active:0,pending:1,done:2};
    const rows=all.filter(t=>(!G.taskKind||G.taskKind==='all'||t.kind===G.taskKind)&&(!G.taskState||G.taskState==='all'||taskGroup(t)===G.taskState)&&(!query||`${t.title} ${t.id} ${t.progress}`.toLowerCase().includes(query))).sort((a,b)=>rank[taskGroup(a)]-rank[taskGroup(b)]||b.created_at.localeCompare(a.created_at));
    const size=12,page=Math.min(G.taskListPage||0,Math.max(0,Math.ceil(rows.length/size)-1));G.taskListPage=page;
    const stats=`<div class="stats-grid"><div class="card stat"><div class="stat-label">累计已记录费用</div><div class="stat-value">${taskMoney(totals.spent||0)}</div><div class="stat-bottom">${totals.estimated?'含估算 · ':''}${totals.unknown_calls||0} 次待核对</div></div><div class="card stat"><div class="stat-label">正在调用预留</div><div class="stat-value">${taskMoney(totals.reserved||0)}</div><div class="stat-bottom">返回实际用量后结算</div></div><div class="card stat"><div class="stat-label">输入 / 输出 token</div><div class="stat-value" style="font-size:23px">${num(totals.input_tokens)} / ${num(totals.output_tokens)}</div><div class="stat-bottom">${totals.unknown_tokens?'部分用量待核对':'累计已记录用量'}</div></div><div class="card stat"><div class="stat-label">全部任务</div><div class="stat-value">${all.length}</div><div class="stat-bottom">${all.filter(t=>taskGroup(t)==='active').length} 项进行中</div></div></div><p class="source-line">费用与连接单价使用相同币种。累计统计保留已删除任务的用量，包含全局的新作品构思；筛选只改变列表。</p>`;
    const pages=`<div class="spread mt"><p>${rows.length} 项 · 第 ${page+1} / ${Math.max(1,Math.ceil(rows.length/size))} 页</p><div class="row">${page?btn('上一页','task-page','','data-direction="-1"'):''}${(page+1)*size<rows.length?btn('下一页','task-page','','data-direction="1"'):''}</div></div>`;
    const html=stats+rows.slice(page*size,(page+1)*size).map(taskRecordHTML).join('')+(rows.length?'':empty('没有符合条件的任务。'))+pages;
    const node=$('#runs-content');if(node&&node.innerHTML!==html)node.innerHTML=html;
}
async function taskDetailData(kind,id) {
    const owner=scope(),page=G.page,epoch=G.modalEpoch,ticket=G.taskDetailRequest=(G.taskDetailRequest||0)+1;
    const task=await api('tasks',null,{...owner,kind,id});
    const current=()=>sameScope(owner)&&G.page===page&&G.modalEpoch===epoch&&G.taskDetailRequest===ticket;
    return current()?{task,owner,current}:null;
}
async function increaseTaskBudget(kind,id) {
    const result=await taskDetailData(kind,id);if(!result)return;
    const {task,owner}=result;
    openModal('追加任务预算',`<h3>${h(task.title)}</h3>${taskBudgetHTML(task,{action:false})}<p>填写这项任务新的累计预算上限。正在运行的任务会在下一次调用前读取新预算；暂停的任务可在追加后继续。</p>${field('新的累计预算上限','budget',task.budget.limit||1,{type:'number',min:task.budget.limit||0.000001,required:true})}`,async f=>{
        await api('tasks/budget',{...owner,kind,id,budget:Number(f.get('budget'))});
        if(sameScope(owner)){await updateTasks();toast('预算已更新，原进度已保留。');}
    },'保存预算');
}
async function resumeTask(kind,id) {
    const result=await taskDetailData(kind,id);if(!result)return;
    const {task,owner}=result;
    openModal('继续原任务',`<h3>${h(task.title)}</h3>${taskBudgetHTML(task)}<p>沿用已完成内容，从中断处继续。</p>`,async()=>{
        await api('tasks/resume',{...owner,kind,id});
        if(sameScope(owner)){await updateTasks();toast('已继续原任务。');}
    },'继续任务');
}
async function showTaskDetail(kind,id) {
    if(kind==='story')return storyUI.actions['story-details']({dataset:{id}});
    if(kind==='planning')return viewPlanningCompletion(id);
    const result=await taskDetailData(kind,id);if(!result)return;
    const {task}=result,r=task.result||{};
    if(kind==='run'){
        const data=await api('runs',null,result.owner);if(!result.current())return;
        const run=data.runs.find(r=>r.id===id);if(!run)throw new Error('任务记录已移除。');
        G.runs=data.runs;
        openModal('写作与审校任务详情',`<div class="row">${btn('刷新详情','task-detail','small',`data-kind="run" data-id="${h(id)}"`)}</div>${runCardHTML(run,task)}`,null,null,true);
        return;
    }
    let body='';
    if(kind==='idea'){
        const labels={...IDEA_FIELDS,audience:'目标读者',pov:'叙述视角',style:'语言要求',target_chars:'全书目标字数',volume_count:'卷数',chapter_target:'每章字数'};
        body=Object.keys(labels).filter(k=>k!=='all'&&(r.output?.[k]||r.preferences?.[k])).map(k=>`<h3 class="mt">${h(labels[k])}</h3><p class="planning-value">${h(r.output?.[k]||r.preferences?.[k])}</p>`).join('');
        if(r.output)body+=`<p class="mt">${btn('恢复到新建作品','task-idea-restore','primary',`data-id="${h(id)}"`)}</p>`;
    } else if(kind==='sample') {
        const a=r.analysis;body=a?`<p>${h(a.summary)}</p>${(a.techniques||[]).map(t=>`<article class="planning-unit"><h3>${h(t.name)}</h3><p>${h(t.description)}</p><blockquote>${h(t.quote)}</blockquote><p>${h(t.application)}</p></article>`).join('')}<p>${h(a.writing_notes)}</p>`:'<p>已下载文本和已学分段会随进度保存。</p>';
        body+=`<p class="mt">${btn('打开风格学习','nav','','data-page="styles"')}</p>`;
    }
    openModal(h(task.title),`<p>${h(taskStatus(task))} · ${h(task.progress)}</p>${taskBudgetHTML(task)}${task.error?notice(h(typeof task.error==='string'?task.error:task.error.message),'orange'):''}${body}`,null,null,true);
}
async function deleteTaskDialog(kind,id) {
    const result=await taskDetailData(kind,id);if(!result)return;
    const {task,owner}=result;
    if(typeof task.can_delete!=='boolean')throw new Error('删除功能需要重新启动应用后生效。请等正在执行的任务完成，再重新打开启动脚本。');
    if(!taskCanDelete(task)){toast('任务仍在执行，请等它停止后再删除记录。',true);return;}
    openModal('删除任务记录',`<h3>${h(task.title)}</h3><p class="mt">删除这条任务记录，已保存的正文、编辑稿和累计用量保留。已生成的规划、下载样本和学习成果也会保留。</p>`,async()=>{
        await api('tasks/delete',{...owner,kind,id});
        if(sameScope(owner)){await updateTasks();toast('任务记录已删除，生成内容和累计用量已保留。');}
    },'删除记录');
}
async function restoreIdeaTask(id) {
    const result=await taskDetailData('idea',id);if(!result)return;
    const r=result.task.result;if(!r.output)throw new Error('这项构思尚未生成结果。');
    newProject();
    const values={...r.preferences};
    const keys=r.field==='all'?(r.constraints?.generation_fields||BOOK_INPUTS):[r.field];
    for(const key of keys)if(r.output[key]!=null)values[key]=r.output[key];
    for(const key of BOOK_INPUTS){const input=$('#f-'+key);if(input&&values[key]!=null)input.value=String(values[key]);}
    $('#f-idea_budget').value=String(result.task.budget.limit||1);
    if(r.field==='all'){G.idea={id,output:r.output,volume_count:Number(values.volume_count),plotBasis:ideaPlotBasis(ideaValues()),stale:false};renderIdeaPreview();}
    $('#idea-status').innerHTML=notice('已恢复这次构思，检查后即可创建作品。');
}
function renderSettings(el) {
    const s = S();
    el.innerHTML = pageHeading(btn('编辑创作契约', 'edit-contract')) + `<div class="settings-layout"><div class="stack">${planningSettingsCardHTML()}${proseSettingsCardHTML()}${authorPromptSettingsCardHTML('language')}${emotionSettingsCardHTML()}${authorPromptSettingsCardHTML('review')}${authorPromptSettingsCardHTML('memory')}${authorPromptSettingsCardHTML('revision')}<section class="card settings-card"><div class="spread"><h2>模型分工</h2>${btn('管理 API', 'model-manager', 'small')}</div>${modelRouteSummary(['writing','model_review','planning'])}</section><section class="card settings-card"><div class="spread"><h2>成稿语言规则</h2>${btn('新增规则', 'edit-style', 'small')}</div><p>写完后逐条检查。精确词项由本地检查，句法、语境、节奏与对白由模型优先审核。</p>${s.style_rules.map(languageRuleHTML).join('') || '<p>本作品尚未添加额外的逐条规则。通用语言要求与审核方法在上方的独立提示词中设置；这里可按需补充具体标准、适用范围、等级与例外。</p>'}</section></div><aside class="stack"><section class="card settings-card"><h2>${h(s.contract.title)}</h2><dl class="detail-list"><dt>题材</dt><dd>${h(s.contract.genre || '待定')}</dd><dt>主题</dt><dd>${h(s.contract.theme || '待定')}</dd><dt>叙述视角</dt><dd>${h(s.contract.pov)}</dd><dt>目标篇幅</dt><dd>${num(s.contract.target_chars)} 字</dd><dt>每章最低字数</dt><dd>${num(s.contract.chapter_target)} 字</dd><dt>语言要求</dt><dd>${h(s.contract.style)}</dd></dl></section><section class="card settings-card"><h2>样本与创作方法</h2><p>持续上传新样本，分别学习语言、叙事手法和人物描写。</p>${btn('打开风格学习', 'nav', 'primary', 'data-page="styles"')}</section><section class="card settings-card"><h2>作品备份</h2><div class="stack mt">${btn('导出完整工程', 'export')}${btn('数据库备份', 'backup')}${btn('导入工程', 'import-project')}${btn('章节回收站', 'show-trash')}</div><p class="source-line mt">作品、样本和配置保存在当前项目目录。</p></section></aside></div>`;
}
const field = (label, name, value = '', opts = {}) => `<div class="form-field ${opts.full ? 'full-width' : ''}"><label for="f-${name}">${label}</label>${opts.area ? `<textarea class="field" id="f-${name}" name="${name}" ${opts.required ? 'required' : ''} placeholder="${h(opts.placeholder || '')}">${h(value)}</textarea>` : `<input class="field" id="f-${name}" name="${name}" type="${opts.type || 'text'}" value="${h(value)}" ${opts.required ? 'required' : ''} ${opts.min != null ? 'min="' + opts.min + '"' : ''} ${opts.max != null ? 'max="' + opts.max + '"' : ''} ${opts.type === 'number' ? 'step="' + (opts.step ?? 'any') + '"' : ''} placeholder="${h(opts.placeholder || '')}">`}${opts.help ? `<small>${opts.help}</small>` : ''}</div>`;
const selectField = (label, name, options, full = false) => `<div class="form-field ${full ? 'full-width' : ''}"><label for="f-${name}">${label}</label><select class="input" id="f-${name}" name="${name}">${options}</select></div>`;
const options = (values, selected) => values.map(x => { const [v, t] = Array.isArray(x) ? x : [x, x]; return `<option value="${h(v)}" ${v === selected ? 'selected' : ''}>${h(t)}</option>`; }).join('');
function openModal(title, body, callback = null, primary = '保存', wide = false, description = '') {
    G.modalEpoch = (G.modalEpoch || 0) + 1;
    const dialog = $('#modal');
    dialog.dataset.kind = 'generic';
    const modalOwner = scope();
    modalSubmit = callback ? async (form) => {
        if (!sameScope(modalOwner))
            throw new Error('作品或分支已切换，请重新打开此操作。');
        return callback(form);
    } : null;
    dialog.className = wide ? 'modal-wide' : '';
    dialog.innerHTML = `<form id="modal-form"><header class="modal-head"><h2 id="modal-title">${title}</h2>${btn(icon('close', 17), 'close-modal', 'ghost icon-only', 'aria-label="关闭窗口"')}</header><div class="modal-body">${description ? `<p class="modal-description">${description}</p>` : ''}${body}<div class="modal-error" id="modal-error" role="alert"></div></div><footer class="modal-foot">${btn(primary ? '取消' : '关闭', 'close-modal')}${primary ? `<button type="submit" class="btn primary" id="modal-submit">${primary}</button>` : ''}</footer></form>`;
    if (!dialog.open)
        dialog.showModal();
}
function closeModal() { G.modalEpoch=(G.modalEpoch||0)+1; G.ideaRequest = null; const d = $('#modal'); d.close(); modalSubmit = null; }
async function mutate(op, data) { await api('mutate', { op, data, expected_head: head() }); await refresh(); renderShell(); }
function newProject() {
    G.idea = null;
    G.ideaRequest = null;
    openModal('新建作品', `<div class="ai-create"><div><strong>从一个意想不到的故事开始</strong><p>整套构思是新书的初始规划，使用默认规划提示词，生成全书主线、分卷、人物与世界。先填写已有想法；建立作品后可在「卷与剧情规划」编辑和补全。</p></div>${btn(icon('dice', 14) + 'AI 随机生成整套构思', 'ai-idea', 'primary', 'data-field="all"')}</div><div id="idea-status" role="status"></div><div class="form-grid">${aiField('作品名称', 'title', '', true)}${aiField('题材', 'genre')}${field('目标读者', 'audience', '中文长篇读者')}${aiField('核心主题', 'theme', '', true)}${aiField('核心冲突', 'conflict', '', true, true)}${field('全书目标字数', 'target_chars', 3120000, { type: 'number', min: 1000, max: 100000000 })}${field('卷数 / 主要事件数', 'volume_count', 12, { type: 'number', min: 1, max: 50 })}${field('每章最低字数', 'chapter_target', 2600, { type: 'number', min: 100, max: 100000 })}${field('叙述视角', 'pov', '第三人称限知')}${field('语言要求', 'style', '自然完整的中文，语气随人物与场景变化；兼顾情感、阅读停留和题材体验。', { area: true, full: true })}${field('本次 AI 构思预算', 'idea_budget', 1, { type: 'number', min: 0.000001, help: '与模型单价使用相同币种。' })}<div class="form-field"><label>模型连接</label>${btn(G.provider.configured ? '调整模型' : '先连接模型', 'model-settings', '', 'data-return="new-project"')}</div></div><div id="idea-preview"></div>`, async (f) => {
        if (G.ideaRequest)
            throw new Error('构思仍在生成，请稍候。');
        await saveEditor();
        const data = Object.fromEntries(f);
        delete data.idea_budget;
        if (G.idea && f.has('use_idea')) {
            if (G.idea.stale || ideaPlotBasis(Object.fromEntries(f)) !== G.idea.plotBasis)
                throw new Error('设定已更新，请重新生成整套构思后沿用人物和剧情。');
            if (Number(data.volume_count) !== G.idea.volume_count)
                throw new Error('卷数已调整，请重新生成构思，或取消沿用人物和剧情。');
            data.idea_id = G.idea.id;
        }
        const p = await api('projects', data);
        G.project = p.project_id;
        G.branch = p.branch_id;
        G.editor = null;
        G.editorKind = null;
        G.volume = null;
        G.reviewDraft = null;
        G.memoryResults = null;
        await refresh();
        G.page = 'overview';
        updateURL();
        renderShell();
        toast('作品已建立，可以开始写第一章。');
    }, '建立作品', true);
    $('#modal').dataset.kind = 'new-project';
}
function projectList() { openModal('我的作品', `<div class="projects-list">${G.projects.map(p => `<div class="book-card"><div class="book-cover">${h(p.title.slice(0, 4))}</div><div><h3>${h(p.title)} ${p.demo ? tag('演示', 'gray') : ''}</h3><p>${h(p.genre)} · ${p.chapters} 章 · ${num(p.chars)} 字</p></div>${btn('打开', 'switch-project', 'small', `data-id="${p.id}"`)}${btn("\u5220\u9664", "project-delete", "small danger-ghost", `data-id="${p.id}"`)}</div>`).join('')}</div><div class="row mt">${btn("\u4f5c\u54c1\u56de\u6536\u7ad9", "project-trash")}${btn(icon('plus', 13) + '新建作品', 'new-project')}${btn(icon('upload', 13) + '导入工程', 'import-project')}</div>`, null, null); }
async function switchProject(pid) { G.editorRequest = (G.editorRequest || 0) + 1; await saveEditor(); G.project = pid; G.qualityRun = null; G.timelineFocus = null; G.visibleMemoryResults = null; G.branch = G.projects.find(p => p.id === pid)?.default_branch; G.editor = null; G.editorKind = null; G.reviewDraft = null; G.reviewSelection = null; G.reviewKind = 'draft'; G.reviewQuery = ''; G.reviewVolume = ''; G.reviewState = 'pending'; G.volume = null; G.memoryResults = null; G.memoryQuery = ''; G.memoryPOV = ''; G.page = 'overview'; closeModal(); await refresh(); renderShell(); }
function editContract() { const c = S().contract; openModal('创作契约', `<div class="form-grid">${field('作品名称', 'title', c.title, { required: true, full: true })}${field('题材', 'genre', c.genre)}${field('目标读者', 'audience', c.audience)}${field('核心主题', 'theme', c.theme, { full: true })}${field('核心冲突', 'conflict', c.conflict, { area: true, full: true })}${field('目标总字数', 'target_chars', c.target_chars, { type: 'number', min: 1000, max: 100000000 })}${field('每章目标字数', 'chapter_target', c.chapter_target, { type: 'number', min: 100, max: 100000 })}${field('叙述视角', 'pov', c.pov)}${selectField('主角', 'protagonist_id', characterOptions(c.protagonist_id))}${selectField('故事时间尺度','timeline_unit',options([['year','年'],['month','月'],['era','纪元（万年）'],['hour','小时']],c.timeline_unit||'year'))}${field('语言要求', 'style', c.style, { area: true, full: true })}</div>`, async (f) => { const data = Object.fromEntries(f); data.chapter_target = Number(data.chapter_target); await mutate('contract', data); toast('契约已保存为新版本。'); }, '保存新版本'); }
function editMilestone(id) {
    const s = S(), m = byId(s.milestones, id) || { volume_id: currentVolume().id, title: '', day: null, core_event: '', cause: '', world_requirements: '', participation: '', outcome: '开放', aftermath: '', locks: {}, requirements: [] };
    const req = m.requirements.map(r => `${r.title} | ${storyTimeValue(r.duration)} | ${(r.after || []).map(k => m.requirements.findIndex(x => x.id === k) + 1).filter(x => x > 0).join(',')}`).join('\n');
    openModal(id ? '编辑重大事件' : '添加事件', `<div class="form-grid">${field('事件名称', 'title', m.title, { required: true, full: true })}${selectField('所属卷', 'volume_id', volumeOptions(m.volume_id))}${field('事件时间（'+storyTimeUnit()[0]+'，未知可留空）', 'day', storyTimeValue(m.day), { type: 'number', min: 0 })}${field('事件核心性质', 'core_event', m.core_event, { full: true, required: true })}${field('世界原因', 'cause', m.cause, { area: true, full: true })}${field('世界发生条件', 'world_requirements', m.world_requirements || '', { area: true, full: true, help: '世界条件与主角介入条件分开；主角未准备好不会自动让世界事件延期。' })}${field('主角介入要求', 'participation', m.participation, { full: true })}${field('结果或结果策略', 'outcome', m.outcome, { full: true })}<div class="form-field full-width"><label>独立锁定属性</label><div class="checkbox-group">${[['time', '时间'], ['core_event', '事件核心'], ['participation', '主角介入'], ['outcome', '结果']].map(([k, t]) => `<label class="checkbox-row"><input type="checkbox" name="lock_${k}" ${m.locks[k] ? 'checked' : ''}>${t}</label>`).join('')}</div></div>${field('介入路径：每行「行动 | 最短时长（按当前时间尺度） | 前置行号」', 'requirements', req, { area: true, full: true, help: '例如：取得资格 | 5 |\n旅行 | 12 | 1。空前置表示可并行，多个前置用英文逗号。' })}${field('事件后的代价与余波', 'aftermath', m.aftermath, { area: true, full: true })}${selectField('已发生的正文证据（未发生请保持未来计划）', 'occurred_chapter_id', '<option value="">未来计划 / 尚未确认发生</option>' + S().chapters.map(c => `<option value="${c.id}" ${c.id === m.occurred_chapter_id ? 'selected' : ''}>第${c.seq}章 · ${h(c.title)}</option>`).join(''), true)}${id && Object.values(m.locks).some(Boolean) ? field('修改锁定项的明确理由（仅在变更锁定内容时需要）', 'unlock_reason', '', { full: true }) : ''}</div>`, async (f) => {
        const data = Object.fromEntries(f);
        data.id = m.id;
        data.day = data.day === '' ? null : storyTimeCoordinate(data.day);
        data.locks = Object.fromEntries(['time', 'core_event', 'participation', 'outcome'].map(k => [k, f.has('lock_' + k)]));
        const rows = data.requirements.split('\n').filter(x => x.trim());
        data.requirements = rows.map((row, i) => {
            const a = row.split('|').map(x => x.trim());
            if (a.length < 2 || !a[0] || !Number.isFinite(Number(a[1])) || Number(a[1]) < 0)
                throw new Error('请按「行动 | 最短时长（按当前时间尺度） | 前置行号」填写路径。');
            return { id: m.requirements[i]?.id || 'req_line_' + i, title: a[0], duration: storyTimeCoordinate(a[1]), after: (a[2] || '').split(',').filter(Boolean).map(v => 'req_line_' + (Number(v) - 1)), earliest: S().world_day };
        });
        const normalizedIds = data.requirements.map(r => r.id);
        data.requirements.forEach((r, i) => {
            const arr = (rows[i].split('|')[2] || '').split(',').map(x => x.trim()).filter(Boolean);
            r.after = arr.map(x => {
                const n = Number(x) - 1;
                if (!Number.isInteger(n) || n < 0 || n >= normalizedIds.length)
                    throw new Error('前置行号超出范围。');
                return normalizedIds[n];
            });
        });
        data.occurred_chapter_id = data.occurred_chapter_id || null;
        for (const k of Object.keys(data))
            if (k.startsWith('lock_'))
                delete data[k];
        if (!data.id)
            delete data.id;
        await mutate('milestone', data);
        toast('事件已保存，锁定项与路径独立记录。');
    }, '保存事件', true);
}
function validateTimeline() { openModal('时间与路径推演', `<div class="form-grid">${field('假设当前时间（'+storyTimeUnit()[0]+'）', 'current_day', storyTimeValue(S().world_day), { type: 'number', min: 0, full: true })}</div><p class="modal-description mt8">这是只读推演，不会改变世界时钟。按已有前置图计算最早 / 最迟开始与时间余量。</p><div id="timeline-simulation"></div>`, async (f) => { const result = await api('timeline/validate', { expected_head: head(), current_day: storyTimeCoordinate(f.get('current_day')) }); $('#timeline-simulation').innerHTML = result.results.filter(r => r.path.length || r.status === 'blocked').map(r => `<div class="card mt"><div class="card-pad"><h3>${h(r.title)}</h3><p class="mt8" style="font-size:11px;color:${r.status === 'blocked' ? 'var(--red)' : 'var(--green)'}">${h(r.message)}</p></div><table class="table"><thead><tr><th>行动</th><th>最早开始</th><th>最迟开始</th><th>余量</th></tr></thead><tbody>${r.path.map(p => `<tr><td>${h(p.title)}</td><td>${h(storyTime(p.earliest_start))}</td><td>${h(storyTime(p.latest_start))}</td><td>${num(storyTimeValue(p.slack))} ${storyTimeUnit()[0]}</td></tr>`).join('')}</tbody></table></div>`).join('') || notice('没有可计算的已拆解路径。请先为事件补充前置条件。'); return false; }, '计算可行性', true); }
function editCharacter(id) {
    const c = byId(S().characters, id) || byId(G.snap.current_characters, id) || { name: '', role: '', goal: '', long_goal: '', belief: '', location: '', injury: '', boundary: '', voice: '', planned_arc: '', observed_arc: '', relations: [] };
    openModal('人物档案', `<div class="form-grid">${field('姓名', 'name', c.name, { required: true })}${field('身份与角色', 'role', c.role)}${field('当前目标', 'goal', c.goal, { full: true })}${field('长期追求', 'long_goal', c.long_goal, { full: true })}${field('核心信念与应对方式', 'belief', c.belief, { area: true, full: true })}${field('当前位置', 'location', c.location)}${field('伤势与资源限制', 'injury', c.injury)}${field('价值底线', 'boundary', c.boundary, { full: true })}${field('人物语言特点与适用情境', 'voice', c.voice, { area: true, full: true })}${field('计划中的弧光（未发生）', 'planned_arc', c.planned_arc, { area: true, full: true })}${field('已观察的变化（请附正文位置或作者确认说明）', 'observed_arc', c.observed_arc, { area: true, full: true })}${field('有方向的关系：每行「对方姓名 | 当前关系与依据」', 'relation_lines', (c.relations || []).map(r => characterName(r.target) + ' | ' + r.text).join('\n'), { area: true, full: true })}</div>`, async (f) => {
        const data = { ...c, ...Object.fromEntries(f) };
        data.relations = data.relation_lines.split('\n').filter(x => x.trim()).map(line => {
            const [name, ...text] = line.split('|').map(x => x.trim());
            const target = S().characters.find(c => c.name === name);
            if (!target)
                throw new Error('关系人物「' + name + '」还未建档，请先添加。');
            return { target: target.id, text: text.join(' | ') };
        });
        delete data.relation_lines;
        delete data.derived_from_text;
        await mutate('character', data);
        toast('人物档案已保存为作者确认资料。');
    }, '保存档案', true, '档案中的解释性判断属于作者确认资料。原文证据可在记忆中心关联；也可以补充人物在故事中的实际变化。');
}
function viewCharacter(id) {
    const c = byId(G.snap.current_characters || S().characters, id);
    if (!c)
        return;
    const facts = S().facts.filter(f => (f.known_by || []).includes(id));
    openModal(h(c.name) + ' · 人物与此刻', `<div class="row mb"><span class="person-avatar">${h(c.name.slice(-1))}</span><div><h2 class="serif">${h(c.name)}</h2><p class="subtle">${h(c.role)}</p></div><span class="grow"></span>${btn(icon('edit', 12) + '编辑档案', 'edit-character', 'small', `data-id="${c.id}"`)}</div>${c.introduction_status?tag(characterStatusLabel(c)):''}${c.reference_source?`<div class="quote mt"><p>人物引用来自已保存正文，第 ${num(c.reference_chapter_seq)} 章。</p><blockquote>${h(c.reference_source.quote)}</blockquote>${btn('查看原文','view-source','small',`data-id="${h(c.reference_source.revision_id)}" data-quote="${h(c.reference_source.quote)}"`)}</div>`:''}${c.entrance_reason?`<p class="mt"><strong>剧情需要：</strong>${h(c.entrance_reason)}<br><strong>计划登场：</strong>${h(c.first_appearance||'')}</p>`:''}<dl class="detail-list">${[['当前目标', c.goal], ['长期追求', c.long_goal], ['信念', c.belief], ['位置 / 伤势', c.location + ' / ' + c.injury], ['价值底线', c.boundary], ['语言特点', c.voice], ['计划弧光', c.planned_arc], ['实际变化', c.observed_arc]].map(([t, v]) => `<dt>${t}</dt><dd>${h(v || '待定')}</dd>`).join('')}</dl><div class="section-label">他 / 她现在知道的</div>${facts.map(f => `<div class="quote">${h(f.text)}<div class="source-line mt8">${h(sourceLabel(f.source))}</div></div>`).join('') || '<p class="subtle">尚无确认的获知记录。</p>'}`, null, null, true);
}
function editFact(id, evidence = null) {
    const f = byId(S().facts, id) || { kind: evidence ? 'world' : 'author', text: evidence?.text || '', entity_id: '', property: '', value: '', known_by: [], world_day: S().world_day, acquired_day: S().world_day, source: evidence?.source || { type: 'author', note: '' } };
    openModal(evidence ? '把原句确认为记忆' : '确认与编辑记忆', `<div class="form-grid">${selectField('记录类型', 'kind', options(evidence || f.source?.type === 'text' ? [['world', '正文事实'], ['belief', '人物信念 / 怀疑 / 误信'], ['reader', '读者披露']] : [['author', '作者确认设定'], ['belief', '人物信念 / 怀疑 / 误信'], ['reader', '读者披露']], f.kind))}${selectField('关联人物', 'entity_id', characterOptions(f.entity_id))}${field('记忆命题', 'text', f.text, { area: true, full: true, required: true })}${field('状态属性（可选）', 'property', f.property, { placeholder: '如：物品持有人' })}${field('属性值（可选）', 'value', f.value)}${field('发生时间（'+storyTimeUnit()[0]+'）', 'world_day', f.world_day == null ? '' : storyTimeValue(f.world_day), { type: 'number', min: 0 })}${field('获知时间（'+storyTimeUnit()[0]+'）', 'acquired_day', f.acquired_day == null ? '' : storyTimeValue(f.acquired_day), { type: 'number', min: 0 })}<div class="form-field full-width"><label>哪些人物明确知道 / 相信它</label><div class="checkbox-group">${S().characters.map(c => `<label class="checkbox-row"><input type="checkbox" name="known_by" value="${c.id}" ${(f.known_by || []).includes(c.id) ? 'checked' : ''}>${h(c.name)}</label>`).join('') || '<span class="subtle">尚未建立人物，幕后事实可以保持无人获知。</span>'}</div></div>${f.source?.type === 'text' ? `<div class="full-width"><div class="quote">${h(f.source.quote)}</div><p class="source-line">来源：${h(sourceLabel(f.source))}。提交时验证原句、段落与哈希。</p></div>` : field('作者确认说明', 'source_note', f.source?.note || '', { area: true, full: true, required: true, placeholder: '说明这是哪项作者设定，或为何确认此命题。' })}<div class="full-width"><label class="checkbox-row"><input type="checkbox" name="author_confirm" required>确认保存这条记忆及人物获知记录。</label></div></div>`, async (form) => {
        const data = { ...f, ...Object.fromEntries(form) };
        data.known_by = form.getAll('known_by');
        data.world_day = data.world_day === '' ? null : storyTimeCoordinate(data.world_day);
        data.acquired_day = data.acquired_day === '' ? null : storyTimeCoordinate(data.acquired_day);
        if (f.source?.type !== 'text')
            data.source = { type: 'author', note: form.get('source_note') };
        delete data.source_note;
        delete data.author_confirm;
        await mutate('fact', data);
        G.memoryResults = null;
        toast('记忆已确认并关联来源。');
    }, '确认并保存', false, '选择记录类型，并标记获知人物与时间。');
}
function editPromise(id) {
    const p = byId(S().promises, id) || { title: '', kind: '信息问题', status: '提出', target_volume_id: currentVolume().id, note: '', source: { type: 'author', note: '作者维护的叙事承诺' } };
    openModal('伏笔与叙事承诺', `<div class="form-grid">${field('读者期待得到什么回应', 'title', p.title, { required: true, full: true })}${selectField('承诺类型', 'kind', options(['信息问题', '行动期待', '关系期待', '人物考验', '规则代价'], p.kind))}${selectField('当前状态', 'status', options(['提出', '推进', '部分兑现', '兑现', '明确放弃', '待重规划'], p.status))}${selectField('预计回应范围', 'target_volume_id', volumeOptions(p.target_volume_id), true)}${field('已推进的线索、允许路径与剩余代价', 'note', p.note, { area: true, full: true })}${selectField('兑现 / 进展正文依据', 'evidence_revision', '<option value="">作者确认的规划记录</option>' + S().chapters.map(c => `<option value="${c.revision_id}" ${c.revision_id === p.source?.revision_id ? 'selected' : ''}>第${c.seq}章 · ${h(c.title)}</option>`).join(''), true)}${field('正文中的精确回应原句（兑现时必填）', 'evidence_quote', p.source?.quote || '', { area: true, full: true })}</div>`, async (f) => {
        const data = { ...p, ...Object.fromEntries(f) };
        if (['兑现', '部分兑现'].includes(data.status) && (!data.evidence_revision || !data.evidence_quote))
            throw new Error('兑现状态需要关联正式正文与精确回应原句。');
        if (data.evidence_revision) {
            const rev = await api('revision', null, { id: data.evidence_revision });
            const para = rev.paragraphs.find(p => p.text.includes(data.evidence_quote));
            if (!data.evidence_quote || !para)
                throw new Error('没有在所选章节中找到精确原句。');
            data.source = { type: 'text', revision_id: rev.revision_id, paragraph_id: para.id, quote: data.evidence_quote, source_hash: para.source_hash };
        }
        delete data.evidence_revision;
        delete data.evidence_quote;
        await mutate('promise', data);
        toast('承诺清单已更新。');
    });
}
function editStyle(id) { const r = byId(S().style_rules, id) || { scope: '旁白', description: '', term: '', replacement: '', priority: 'review', exceptions: '' }; openModal('成稿语言规则与例外', `<div class="form-grid">${selectField('适用范围', 'scope', options(['全书', '旁白', '人物对白', '内心活动', '故事内文书'], r.scope))}${selectField('规则等级', 'priority', options(Object.entries(SEVERITY), r.priority))}${field('具体语言要求', 'description', r.description, { area: true, required: true, full: true })}${field('精确词项（可选，每行一个）', 'term', r.term, {area:true,full:true,help:'也支持中英文逗号、分号分隔。留空时由模型按规则描述进行语境审核。'})}${field('修改建议（可选）', 'replacement', r.replacement, {area:true,full:true,help:'单一词项的单行建议可作局部替换；多词或多行建议作为改写指导。'})}${field('适用例外', 'exceptions', r.exceptions, { area: true, full: true })}</div>`, async (f) => { await mutate('style', { ...r, ...Object.fromEntries(f) }); toast('语言规范已产生新版本，旧审校需重跑。'); }, '保存规范', false, '规则用于写完后的第一层语言审核；创作方向与写作方法在“去 AI 味提示词”中设置。'); }
async function createNewDraft(planId = null) {
    const owner = scope(), ticket = G.editorRequest = (G.editorRequest || 0) + 1;
    await saveEditor();
    if (!sameScope(owner) || G.editorRequest !== ticket)
        return;
    const data = planId ? { plan_id: planId } : { volume_id: currentVolume().id };
    const editor = await api('drafts', { ...owner, ...data, expected_head: head() });
    if (!sameScope(owner) || G.editorRequest !== ticket)
        return;
    G.editor = editor;
    G.editorKind = 'draft';
    G.dirty = false;
    G.page = 'writer';
    await refresh();
    if (!sameScope(owner))
        return;
    updateURL();
    renderShell();
}
function draftMeta() {
    const d = G.editor;
    if (!d || G.editorKind !== 'draft')
        return;
    openModal('章节信息', `<div class="form-grid">${field('章节标题', 'title', d.title, { full: true, required: true })}${selectField('所属卷', 'volume_id', volumeOptions(d.volume_id))}${selectField('视角人物', 'pov', characterOptions(d.pov))}${field('本章目标字数', 'target_chars', wordTarget(d), { type: 'number', min: 1, max: 100000 })}<div></div>${field('开始时间（'+storyTimeUnit()[0]+'）', 'world_start', storyTimeValue(d.world_start), { type: 'number', min: 0 })}${field('结束时间（'+storyTimeUnit()[0]+'）', 'world_end', storyTimeValue(d.world_end), { type: 'number', min: 0 })}${field('本章目标', 'goal', d.goal || '', { area: true, full: true })}${field('场景：每行“名称 | 作用 | 地点”', 'scenes', d.scenes.map(s => [s.title, s.purpose, s.setting].join(' | ')).join('\n'), { area: true, full: true })}</div>`, async (f) => { await saveEditor(); const data = Object.fromEntries(f); data.target_chars = Number(data.target_chars); data.world_start = storyTimeCoordinate(data.world_start); data.world_end = storyTimeCoordinate(data.world_end); data.scenes = data.scenes.split('\n').filter(s => s.trim()).map((line, i) => { const a = line.split('|').map(s => s.trim()); return { id: d.scenes[i]?.id || 'scene_' + crypto.randomUUID().replaceAll('-', ''), title: a[0], purpose: a[1] || '', setting: a[2] || '', participants: d.scenes[i]?.participants || [] }; }); G.editor = await api('draft/save', { id: d.id, version: G.editor.version, ...data }); await refresh(); renderShell(); toast('章节信息已保存。'); }, '保存章节信息', true);
}
async function generateDialog(planId, writingGoal = 'next', volumeId = null) {
    if (!taskConfigured('writing') && !S().contract.demo) {
        await openModelManager();
        toast('请配置正文写作使用的 API。');
        return;
    }
    const owner = scope();
    await saveEditor();
    if (!sameScope(owner) || !await refresh())
        return;
    const explicit = byId(S().plans, planId);
    volumeId = volumeId || explicit?.volume_id || G.editor?.volume_id || G.volume || S().chapters.at(-1)?.volume_id || currentVolume().id;
    const plan = explicit && !planIsWritten(explicit) ? explicit : S().plans.find(p => p.volume_id === volumeId && !planIsWritten(p));
    const requestKey = crypto.randomUUID();
    openModal('AI 连续写作', `${modelRouteSummary(['planning','writing','model_review','rewriting'])}<div class="form-grid">${selectField('写作目标', 'writing_goal', options([['next', '续写下一章'], ['chapters', '连续写指定章数'], ['volume', '写完本卷'], ['book', '写完整本（按分卷顺序）']], writingGoal))}${selectField('写入哪一卷', 'volume_id', volumeOptions(volumeId))}<div id="writing-count">${field('新写章节数', 'max_chapters', 3, { type: 'number', min: 1, step: 1, required: true, help: '填写任意正整章数，按顺序逐章完成。' })}</div><div id="writing-volume-target">${field('写到本卷总字数', 'volume_target_chars', byId(S().volumes, volumeId)?.target_chars, { type: 'number', min: 1, step: 1, required: true, help: '已有完整章段时按规划章数写完；若改成不同的目标字数，则按该字数结束。含本卷已保存正文。' })}</div>${S().contract.demo ? selectField('写作方式', 'engine', options([['api', '连接的模型'], ['demo', '离线示例']], taskConfigured('writing') ? 'api' : 'demo')) : '<input type="hidden" name="engine" value="api">'}${selectField('每章完成后', 'mode', options([['automatic', '审核通过后保存，继续下一章'], ['collaborative', '每章停下，等待我确认']], 'automatic'))}${selectField('首个新章节的计划', 'plan_id', '<option value="">按最新正文接续规划</option>' + S().plans.filter(p => p.volume_id === volumeId && !planIsWritten(p)).map(p => `<option value="${h(p.id)}" ${p.id === plan?.id ? 'selected' : ''}>${h(p.title)}</option>`).join(''), true)}${field('本批写作要求', 'goal', '', { area: true, full: true, placeholder: '希望接续的情节、人物选择或本卷结局方向' })}${selectField('默认视角人物', 'free_pov', characterOptions(S().contract.protagonist_id))}${field('每章最低字数', 'target_chars', plan?.target_chars || S().contract.chapter_target, { type: 'number', min: 1, step: 1, required: true })}${qualityLimitFields()}${field('本批累计预算', 'budget', 1, { type: 'number', min: 0.000001, required: true, help: '包括下一章规划、写作、审核和重写，与模型单价同币种。' })}<div class="full-width"><input type="hidden" name="auto_plan" value="1"><p class="subtle">每章先读取最新资料、完善并保存章节规划，再按计划写正文。</p><label class="checkbox-row mt8"><input type="checkbox" name="use_dice" checked>加入轻度随机情节</label></div><div class="full-width" id="writing-revision-option"><label class="checkbox-row"><input type="checkbox" name="revise_existing">先按本批要求重构本卷已写章节</label><label class="checkbox-row mt8"><input type="checkbox" name="revision_only">只修改已有章节，完成后结束任务</label><p class="source-line">逐章重新规划、改写、审核并保存，保留旧版本；请在本批写作要求中写明调整方案。</p></div><div class="full-width card card-pad" id="writing-initial-draft"></div><p class="source-line full-width" id="writing-progress"></p></div><p class="modal-description mt">每章先规划并保存到剧情规划页，再写正文。保存正文后更新记忆、人物状态、时间和实际进度，再规划下一章。补字数和按必改问题修改分别计数；修改后逐项复核。达到设定次数或预算时显示具体原因，可调整后恢复。</p>`, async (f) => {
        await saveEditor();
        const values = Object.fromEntries(f), count = values.writing_goal === 'chapters' ? Number(values.max_chapters) : 1;
        if (!Number.isSafeInteger(count) || count < 1)
            throw new Error('请填写大于零的整章节数。');
        const overrides = { volume_id: values.volume_id, target_chars: Number(values.target_chars), pov: values.free_pov };
        if (values.goal.trim())
            overrides.goal = values.goal.trim();
        const body = { quality_limits: readQualityLimits(f), idempotency_key: requestKey, expected_head: head(), engine: values.engine, mode: values.mode, writing_scope: ['volume', 'book'].includes(values.writing_goal) ? values.writing_goal : 'chapters', max_chapters: count, volume_id: values.volume_id, budget: Number(values.budget), plan_id: values.plan_id || null, plan_overrides: overrides, auto_plan: f.has('auto_plan'), use_dice: f.has('use_dice') };
        if (values.writing_goal === 'volume')
            body.volume_target_chars = Number(values.volume_target_chars);
        if (values.writing_goal === 'volume' && f.has('revise_existing')) {
            if (!values.goal.trim()) throw new Error('请填写本卷重构要求。');
            if (values.mode !== 'automatic') throw new Error('整卷重构请选择审核通过后保存并继续。');
            body.revise_existing = true; body.revision_only = f.has('revision_only'); body.rewrite_note = values.goal.trim(); body.plan_id = null;
        }
        if (values.writing_goal !== 'book' && f.has('include_initial') && !body.revise_existing) {
            let initial = await api('draft', null, { id: values.initial_draft_id });
            if (!sameScope(owner))
                return false;
            if (initial.volume_id !== values.volume_id)
                throw new Error('待保存章节与所选卷不同，请重新选择。');
            if (initial.base_commit !== head())
                initial = await api('draft/rebase', { id: initial.id, expected_head: head() });
            body.initial_draft_id = initial.id;
            body.initial_draft_version = initial.version;
        }
        if (!sameScope(owner))
            return false;
        const result = await api('runs', body);
        if (!sameScope(owner))
            return false;
        if (body.initial_draft_id === G.editor?.id) {
            G.editor = null;
            G.editorKind = null;
            G.reviewDraft = null;
            G.dirty = false;
        }
        G.writerFollowRun = result.run_id;
        G.writerPinnedRun = false;
        await refresh();
        if (!sameScope(owner))
            return false;
        G.page = 'writer';
        updateURL();
        renderShell();
        window.scrollTo(0, 0);
        toast(result.status === 'completed' ? (body.writing_scope === 'book' ? '全书各卷已完成。' : '本卷已达到目标。') : '顺序写作已开始。');
    }, '开始写作', true);
    $('#modal').dataset.kind = 'writing';
    updateWritingGoal();
}
async function reviewCurrent(fromReview = false) {
    if (fromReview && !await selectReviewedDraft())
        return;
    return startQuality('review', false);
}
async function acceptDialog() {
    const owner=scope(),id=G.editor?.id,page=G.page;
    if(!id||G.editorKind!=='draft')throw new Error('请选择编辑中的章节。');
    if(G.publishing)return;
    const pending=G.publishing={id};
    updatePublicationUI();
    try {
        await saveEditor();
        if(!sameScope(owner)||G.editor?.id!==id)return;
        await refresh();
        if(!sameScope(owner)||G.editor?.id!==id)return;
        const d=G.editor,epoch=G.editEpoch;
        const result=await api('draft/publish',{id,version:d.version,expected_head:head(),confirm_changes:[]},owner);
        if(!sameScope(owner))return;
        await refresh();
        if(!sameScope(owner))return;
        if(G.editor?.id===id&&!G.dirty&&G.editEpoch===epoch&&G.page===page){
            if(page==='writer')await viewSavedChapter(result.revision_id);
            else if(page==='review'){
                const revision=await api('revision',null,{...owner,id:result.revision_id});
                if(!sameScope(owner)||G.page!==page)return;
                G.editor=revision;G.editorKind='revision';G.reviewDraft=revision;G.reviewKind='saved';
                G.reviewSelection={id:result.revision_id,kind:'saved'};G.reviewState='saved';renderShell();
            }
        }
        toast(result.remaining_tasks_paused?'正文已保存，剩余写作任务已暂停。':'正文已保存。');
    } finally {
        if(G.publishing===pending)G.publishing=null;
        if(sameScope(owner))updatePublicationUI();
    }
}
async function localPatch(before = '', after = '') {
    await saveEditor();
    const d = G.page === 'review' ? G.reviewDraft : G.editor;
    if (!d)
        throw new Error('先选择一份草稿。');
    const body = $('#chapter-body');
    if (!before && body)
        before = body.value.slice(body.selectionStart, body.selectionEnd);
    openModal('局部修订与含义对照', `<div class="form-grid">${field('修改前的精确原句 / 段落', 'before', before, { area: true, required: true, full: true })}${field('修改后的表达', 'after', after, { area: true, required: true, full: true })}</div><div id="patch-preview" class="mt"></div>`, async (f) => {
        const data = { id: d.id, version: d.version, before: f.get('before'), after: f.get('after') };
        const preview = await api('draft/patch-preview', data);
        if (preview.protected.length) {
            $('#patch-preview').innerHTML = notice('这次修改触及受保护的伏笔或誓言，普通语言修改不能应用。请保留原句。', 'red');
            return false;
        }
        openModal('确认局部修订', `<div class="version-diff"><div class="diff-pane"><header>修改前</header><div class="diff-content">${h(preview.before)}</div></div><div class="diff-pane"><header>修改后</header><div class="diff-content">${h(preview.after)}</div></div></div><div class="mt">${preview.risks.length ? notice(preview.risks.map(h).join('<br>'), 'orange') : notice('已完成词项检查，请对照前后表达确认。')}</div>${preview.risks.length ? '<label class="checkbox-row mt"><input type="checkbox" name="confirm_meaning" required>我已核对含义变化，明确接受这次修订。</label>' : ''}`, async (ff) => { const updated = await api('draft/patch', { ...data, confirm_meaning: ff.has('confirm_meaning') }); G.editor = updated; G.editorKind = 'draft'; G.reviewDraft = updated; G.page = 'writer'; G.dirty = false; renderShell(); toast('局部修订已保存到编辑稿，可单独审核或保存正文。'); }, '应用并保留旧版本', true);
        return false;
    }, '查看对照', true, '默认只替换第一次出现的精确原文。修改后旧审校报告会失效，需要新意见时可单独审核。');
}
function resolveIssue(id) {
    const d = G.reviewDraft, i = d?.review?.issues.find(i => i.issue_id === id);
    if (!i)
        return;
    openModal('保留本次表达', `<div class="quote">${h(issueQuote(i) || i.explanation)}</div>${field('保留理由或有意变化的情境依据', 'reason', '', { area: true, full: true, required: true })}`, async (f) => {
        G.reviewDraft = await api('draft/resolve', { id: d.id, issue_id: id, reason: f.get('reason'), version: d.version });
        if (G.editor?.id === d.id)
            G.editor = G.reviewDraft;
        renderShell();
        toast('已记录本次决定，不会变成后续章节的通用例外。');
    });
}
function forkDialog() { openModal('从此刻，走向另一种可能', `<p class="modal-description">新分支继承当前版本 ${shortHead()} 的正文、人物与计划，此后的修改互不影响。</p>${field('故事分支名称', 'name', '', { required: true, full: true, placeholder: '例如：公开全部证词' })}`, async (f) => { await saveEditor(); const b = await api('branches', { name: f.get('name'), expected_head: head() }); G.branch = b.branch_id; G.editor = null; G.reviewDraft = null; await refresh(); renderShell(); toast('已切换到新故事分支。'); }, '建立分支'); }
async function compareCommit(id, restore = false) { const view = await api('commit', null, { id }); const old = view.state; const current = S(); const changes = current.chapters.filter(c => !old.chapters.some(o => o.id === c.id && o.revision_id === c.revision_id)); const gone = old.chapters.filter(c => !current.chapters.some(o => o.id === c.id && o.revision_id === c.revision_id)); const oldText = view.chapters.map(c => `第${c.seq}章 ${c.title}\n\n${c.text}`).join('\n\n'); const currentRev = await Promise.all(current.chapters.map(c => api('revision', null, { id: c.revision_id }))); openModal(restore ? '恢复版本 · 影响预览' : '正式版本对照', `<div class="row wrap mb">${tag('选择版本 ' + id.slice(-8), 'gray')}${tag('当前 HEAD ' + shortHead())}${tag(changes.length + ' 项当前章节差异', 'orange')}</div><div class="version-diff"><div class="diff-pane"><header>选择版本 · ${old.chapters.length} 章 / ${num(old.chapters.reduce((n, c) => n + c.chars, 0))} 字 / ${old.facts.length} 条记忆</header><div class="diff-content">${h(oldText || '尚无正文')}</div></div><div class="diff-pane"><header>当前版本 · ${current.chapters.length} 章 / ${num(G.snap.counts.chars)} 字 / ${current.facts.length} 条记忆</header><div class="diff-content">${h(currentRev.map(c => `第${c.seq}章 ${c.title}\n\n${c.text}`).join('\n\n') || '尚无正文')}</div></div></div><div class="mt">${notice(restore ? '将整体恢复正文、世界时间、人物、记忆、计划与语言规则，并产生一个新的提交。已经保存的旧历史与草稿继续保留；草稿需要在恢复后的正式版本重新检查。' : '对照来自两个实际提交的正文。恢复操作保留原有版本，不删除历史。', restore ? 'orange' : '')}</div><p class="subtle mt8">世界时间：第 ${old.world_day} 天 → 当前第 ${current.world_day} 天。计划版本：v${old.plan_version} / v${current.plan_version}。正文修订差异 ${changes.length + gone.length} 项。</p>`, restore ? async () => { await saveEditor(); await api('restore', { commit_id: id, expected_head: head() }); G.editor = null; G.reviewDraft = null; await refresh(); renderShell(); toast('已建立恢复提交，原有历史仍在。'); } : null, restore ? '确认恢复并创建新提交' : null, true); }
function exportDialog() { openModal('把故事，完整带走', `<div class="export-option">${icon('book', 25)}<div><strong>完整作品工程包</strong><p>所有分支、提交祖先、正文、人物、记忆、计划与骰子账本；不含密钥。</p></div>${btn('生成工程包', 'do-export', 'small primary', 'data-format="project"')}</div><div class="export-option">${icon('file', 25)}<div><strong>纯文本正文 · TXT</strong><p>当前分支按章节顺序导出，适合阅读或排版。</p></div>${btn('生成 TXT', 'do-export', 'small', 'data-format="txt"')}</div><div class="export-option">${icon('pen', 25)}<div><strong>Markdown 正文</strong><p>包含作品与章节标题，不混入模型报告。</p></div>${btn('生成 Markdown', 'do-export', 'small', 'data-format="md"')}</div><div class="export-option">${icon('save', 25)}<div><strong>SQLite 一致性备份</strong><p>保留任务、草稿和检查点；停止服务后可恢复数据库文件。</p></div>${btn('创建备份', 'backup', 'small')}</div><div id="export-result"></div>`, null, null, false, '所有导出文件写入当前项目的 exports/ 目录。工程包导入恢复作品，数据库备份恢复运行任务。'); }
async function doExport(format) {
    await saveEditor();
    const result = await api('export', { format });
    const target = $('#export-result');
    if (target)
        target.innerHTML = `<div class="path-box">${icon('check', 13)}已保存到项目目录<br><span class="mono">${h(result.path)}</span><br><a href="${h(result.url)}" target="_blank" rel="noopener">打开导出文件 ${icon('arrow', 11)}</a></div>`;
    toast('已保存：exports/' + result.filename);
}
function importProject() {
    openModal('导入完整作品工程', `<label class="file-zone">${icon('upload', 28)}<span>选择 .narra.json 工程包</span><input id="project-file" name="file" type="file" accept=".json" required></label><div class="mt">${notice('导入时校验正文哈希、版本祖先与证据引用。会新建一部作品；章节、人物、段落等逻辑 ID 保留。运行中的旧任务不会直接续跑。')}</div>`, async () => {
        const file = $('#project-file').files[0];
        if (!file)
            throw new Error('请选择工程包。');
        if (file.size > 32 * 1024 * 1024)
            throw new Error('工程包超过本地导入接口 32MB 上限。');
        let value;
        try {
            value = JSON.parse(await file.text());
        }
        catch {
            throw new Error('文件不是有效的 JSON 工程包。');
        }
        const result = await api('import-project', { package: value });
        G.project = result.project_id;
        G.branch = result.branch_id;
        G.editor = null;
        G.reviewDraft = null;
        G.volume = null;
        await refresh();
        G.page = 'overview';
        renderShell();
        toast('作品已恢复到新工程，原作品保留。');
    }, '校验并恢复');
}
function importText() {
    openModal('导入已有正文', `<label class="file-zone">${icon('upload', 27)}<span>选择 UTF-8 的 TXT 或 Markdown 正文</span><input id="text-file" type="file" accept=".txt,.md,.text" required></label><div class="mt">${notice('识别「第十二章 …」等章节标题，未识别的文件作为一个章节保存。原稿完整保存；人物和事件可继续整理。')}</div>`, async () => {
        await saveEditor();
        const file = $('#text-file').files[0];
        if (!file)
            throw new Error('请选择正文文件。');
        const text = await file.text();
        const result = await api('import-text', { expected_head: head(), text, title: file.name.replace(/\.[^.]+$/, '') });
        await refresh();
        renderShell();
        toast('已导入 ' + result.chapters + ' 章，原始版本已保存。');
    }, '导入并保存版本');
}
function qualityLimitFields(run = null) {
    const fallback = S().contract.quality_policy?.max_rewrites ?? 2;
    const limits = run?.payload.quality_limits || { expansions: fallback, repairs: fallback };
    return field('每章自动补字数次数', 'quality_expansions', limits.expansions, { type: 'number', min: 0, step: 1, required: true, help: '与按问题修改分别计数；0 表示不自动扩写。' }) + field('每章按问题修改次数', 'quality_repairs', limits.repairs, { type: 'number', min: 0, step: 1, required: true, help: '只修改必改项并复核；0 表示交给我处理。恢复任务会开始新一轮计数，调用仍计入本批预算。' });
}
function readQualityLimits(form) {
    const limits = { expansions: Number(form.get('quality_expansions')), repairs: Number(form.get('quality_repairs')) };
    if (Object.values(limits).some(n => !Number.isSafeInteger(n) || n < 0)) throw new Error('自动修改次数请填写非负整数。');
    return limits;
}
async function controlRun(id, control) {
    const run = G.runs?.find(r => r.id === id);
    if (control === 'resume') {
        const unknown = run?.jobs.some(j => j.status === 'result_unknown'), generate = (run?.payload.operation || 'generate') === 'generate';
        openModal(generate ? '恢复写作任务' : run?.payload.operation === 'rewrite' ? (run?.payload.delivery === 'editor' ? '恢复 AI 修改' : '继续生成候选修订') : '恢复章节审核', `${unknown ? notice('中断前已保存的正文和审核意见仍在。请先在任务详情中核对计费，恢复后从中断步骤继续。', 'orange') : ''}${field('本批累计预算', 'budget', run?.payload.budget || 1, { type: 'number', min: 0.000001, required: true })}${generate ? qualityLimitFields(run) : ''}${generate ? '<label class="checkbox-row mt"><input type="checkbox" name="automatic"'+(run?.payload.mode === 'automatic' ? ' checked' : '')+'>逐章审核、保存并继续写作</label><input type="hidden" name="auto_plan" value="1"><p class="subtle mt8">每个新章节先规划，保存后再写作。</p>' : ''}${run?.payload.engine === 'api' ? '<label class="checkbox-row mt"><input type="checkbox" name="use_current_models">改用模型管理中当前的分工继续</label>' : ''}${unknown ? '<label class="checkbox-row mt"><input type="checkbox" name="confirm_unknown" required>已核对调用记录，允许继续调用</label>' : ''}`, async (f) => { await api('runs/control', { run_id: id, action: 'resume', budget: Number(f.get('budget')), use_current_models: f.has('use_current_models'), confirm_unknown: f.has('confirm_unknown'), ...(generate ? { quality_limits: readQualityLimits(f), mode: f.has('automatic') ? 'automatic' : 'collaborative', auto_plan: f.has('auto_plan') } : {}) }); await updateTasks(); }, '恢复任务');
        return;
    }
    await api('runs/control', { run_id: id, action: control });
    toast(control === 'pause' ? '当前步骤完成后暂停。' : '任务已取消，已写内容保留。');
    await updateTasks();
}
function reconcileUsage(jobId) { const job = G.runs?.flatMap(r => r.jobs).find(j => j.id === jobId); const usage = job?.payload.usage || {}; openModal('核对供应商计费', `<p class="modal-description">请先在服务商账单中核实本章节任务的所有尝试。这里只保存你确认的记录，不会自动查询或退费。</p><div class="form-grid">${field('已核实的累计计费金额', 'confirmed_cost', usage.cost ?? '', { type: 'number', min: 0, required: true, full: true })}${field('输入 token（未知可留空）', 'input_tokens', usage.input_tokens ?? '', { type: 'number', min: 0 })}${field('输出 token（未知可留空）', 'output_tokens', usage.output_tokens ?? '', { type: 'number', min: 0 })}${field('核查依据或账单编号', 'reason', '', { area: true, full: true, required: true })}</div>`, async (f) => { await api('jobs/reconcile', { job_id: jobId, ...Object.fromEntries(f) }); await updateTasks(); toast('已保存作者核实的用量与费用记录。'); }, '保存核实记录'); }
async function performLegacy(action, e) {
    const id = e.dataset.id;
    switch (action) {
        case 'planning-field': return generatePlanningField(e.dataset.field);
        case 'use-planning-field': return planningFieldResult(G.planningFieldResult,true);
        case 'add-chapter-plans': return addChapterPlans();
        case 'complete-planning': return startPlanningCompletion(e.dataset.kind,id);
        case 'view-planning-completion': return viewPlanningCompletion(id);
        case 'edit-history':
            if(G.page==='review'&&!await selectReviewedDraft())return;
            return showEditHistory();
        case 'memory-settings': return memorySettingsDialog();
        case 'edit-book-plan': return editBookPlan();
        case 'preview-plan-context': return previewPlanningContext(id,e.dataset.volume);
        case 'saved-plan-context': return savedPlanningContext(id);
        case 'move-plan': return mutate('reorder_plan',{id,direction:e.dataset.direction});
        case 'plan-page': G.planListPage=Number(e.dataset.page);return renderPage();
        case 'repair-current': return startQuality('rewrite',{repair:true});
        case 'repair-reviewed':
        case 'repair-issue':
            if(!await selectReviewedDraft())return;
            return startQuality('rewrite',{repair:true,issueId:action==='repair-issue'?id:null});
        case 'repair-proposal': {
            const owner=scope();await saveEditor();
            const view=await api('rewrite-proposal',null,{...owner,id});
            if(!sameScope(owner))return;
            G.editor=view.source;G.editorKind='draft';G.dirty=false;
            return startQuality('rewrite',{repair:true,proposalId:id});
        }
        case 'new-rewrite-candidate': return startQuality('rewrite',{newCandidate:true});
        case 'refresh-review': return updateReviewCenter(G.reviewSyncTicket,scope(),true);
        case 'open-review-report': return openReviewReport(id);
        case 'nav': return navigate(e.dataset.page);
        case 'menu':
            document.body.classList.toggle('nav-open');
            return;
        case 'close-modal': return closeModal();
        case 'new-project': return newProject();
        case 'project-list': return projectList();
        case 'switch-project': return switchProject(id);
        case 'edit-contract': return editContract();
        case 'continue':
            await saveEditor();
            if (!G.snap)
                return newProject();
            if (G.editor)
                return navigate('writer');
            if (G.snap.drafts.some(reviewPendingDraft))
                return loadEditor(G.snap.drafts.find(reviewPendingDraft).id, 'draft');
            return createNewDraft(nextPlan()?.id);
        case 'open-latest': {
            const ch = [...S().chapters].sort((a, b) => b.seq - a.seq)[0];
            if (ch)
                return loadEditor(ch.revision_id, 'revision');
            return createNewDraft();
        }
        case 'open-chapter': return loadEditor(id, 'revision');
        case 'evidence-open':
            closeModal();
            return loadEditor(id, 'revision');
        case 'open-draft': return loadEditor(id, 'draft');
        case 'new-draft': return createNewDraft();
        case 'draft-plan': return createNewDraft(id);
        case 'edit-current': {
            await saveEditor();
            const d = await api('drafts', { chapter_id: G.editor.chapter_id, expected_head: head() });
            await refresh();
            G.editor = d;
            G.editorKind = 'draft';
            G.dirty = false;
            renderShell();
            return;
        }
        case 'save-draft':
            await saveEditor();
            toast('草稿已保存。');
            return;
        case 'draft-meta': return draftMeta();
        case 'generate': return generateDialog(e.dataset.plan);
        case 'review-current': return reviewCurrent();
        case 'review-selected': return reviewCurrent(true);
        case 'accept-draft': return acceptDialog();
        case 'focus':
            G.focus = !G.focus;
            document.body.classList.toggle('focus-mode', G.focus);
            return;
        case 'local-patch': return localPatch();
        case 'context-evidence': return contextEvidence();
        case 'edit-milestone': return editMilestone(id);
        case 'validate-timeline': return validateTimeline();
        case 'timeline-mode':
            G.timelineMode = id;
            return renderPage();
        case 'select-volume':
            G.volume = id;
            G.plannerChapterKey = null;
            return renderPage();
        case 'select-planning-chapter':
            G.plannerChapterKey = id;
            return renderPage();
        case 'edit-selected-plan': {
            const entry=plannerEntries().find(x=>x.key===id);
            if(entry) return editPlan(entry.plan_id,entry.key);
            return;
        }
        case 'edit-volume': return editVolume(id);
        case 'edit-unit': return editUnit(id);
        case 'edit-plan': return editPlan(id);
        case 'view-character': return viewCharacter(id);
        case 'edit-character': return editCharacter(id);
        case 'edit-fact': return editFact(id);
        case 'evidence-fact': return editFact(null, G.visibleMemoryResults?.[Number(e.dataset.index)]);
        case 'edit-promise': return editPromise(id);
        case 'edit-style': return editStyle(id);
        case 'search-memory':
            G.memoryQuery = $('#memory-search').value;
            G.memoryPOV = $('#memory-pov').value;
            G.memoryResults = await api('search', null, { q: G.memoryQuery, pov: G.memoryPOV });
            return renderPage();
        case 'memory-tab':
            G.memoryTab = id;
            G.memoryResults = null;
            G.memoryQuery = '';
            return renderPage();
        case 'review-layer-filter':
            G.reviewLayerFilter=id;
            return renderReviewContent();
        case 'review-filter':
            G.reviewFilter = id;
            return renderPage();
        case 'issue-patch': {
            const i = G.reviewDraft?.review?.issues.find(i => i.issue_id === id);
            if (i)
                return localPatch(issueQuote(i) || '', i.extensions.suggested_text || '');
            return;
        }
        case 'resolve-issue': return resolveIssue(id);
        case 'fork': return forkDialog();
        case 'compare-commit': return compareCommit(id);
        case 'restore-commit': return compareCommit(id, true);
        case 'control-run': return controlRun(id, e.dataset.control);
        case 'reconcile-usage': return reconcileUsage(id);
        case 'export': return exportDialog();
        case 'do-export': return doExport(e.dataset.format);
        case 'backup': {
            const result = await api('backup', {});
            const target = $('#export-result');
            if (target)
                target.innerHTML = `<div class="path-box">${h(result.path)}<br>${h(result.note)}</div>`;
            else
                openModal('数据库备份已保存', `<div class="path-box">${h(result.path)}<br>${h(result.note)}</div>`, null, null);
            toast('数据库一致性备份已保存至 exports/。');
            return;
        }
        case 'import-project': return importProject();
        case 'import-text': return importText();
    }
}
document.addEventListener('click', async (event) => {
    const target = event.target.closest('[data-action]');
    if (!target || target.disabled)
        return;
    event.preventDefault();
    const action = target.dataset.action;
    if (!G.snap && !(action === 'nav' && target.dataset.page === 'models') && !['model-manager','model-return-book','model-connect-codex','model-add','model-edit','model-copy','model-default','model-delete','new-project', 'new-project-ai', 'ai-idea', 'model-settings', 'import-project', 'close-modal', 'project-list', 'switch-project', 'menu'].includes(action)) {
        newProject();
        return;
    }
    target.disabled = true;
    try {
        await perform(action, target);
    }
    catch (e) {
        toast(e.message, true);
    }
    finally {
        if (target.isConnected)
            target.disabled = false;
    }
});
document.addEventListener('keydown', event => {
    if ((event.metaKey || event.ctrlKey) && event.key === 's') {
        event.preventDefault();
        saveEditor().then(() => toast('草稿已保存。')).catch(e => toast(e.message, true));
    }
    if ((event.key === 'Enter' || event.key === ' ') && event.target.matches('[role="button"][data-action]')) {
        event.preventDefault();
        perform(event.target.dataset.action, event.target).catch(e => toast(e.message, true));
    }
    if (event.key === 'Enter' && event.target.id === 'memory-search') {
        event.preventDefault();
        perform('search-memory', event.target).catch(e => toast(e.message, true));
    }
});
document.addEventListener('input', event => {
    if(event.target.id==='f-task_query'){G.taskQuery=event.target.value;G.taskListPage=0;renderTaskContent();return;}
    if(event.target.id==='plan-search'){
        G.planQuery=event.target.value;G.planListPage=0;
        const position=event.target.selectionStart;renderPage();const input=$('#plan-search');input?.focus?.();input?.setSelectionRange?.(position,position);
    }
    for(const kind of Object.keys(AUTHOR_PROMPTS))if(event.target.id===kind+'-prompt')markAuthorPromptDirty(kind);
    if (event.target.id === 'review-chapter-search') {
        G.reviewQuery = event.target.value;
        G.reviewListPage = 0;
        renderReviewList();
    }
    if ($('#modal')?.dataset.kind === 'new-project' && BOOK_INPUTS.includes(event.target.name))
        updateIdeaPreviewValidity();
    if (event.target.id === 'chapter-search') {
        $$('.directory-row').forEach(row => row.hidden = !row.dataset.search.includes(event.target.value.toLowerCase()));
    }
    if (event.target.id === 'chapter-target' && G.editorKind === 'draft' && G.editor) {
        const target = Number(event.target.value);
        if (target >= 1 && target <= 100000) {
            G.editor.target_chars = target;
            markDirty();
        }
    }
    if (G.editorKind === 'draft' && G.editor) {
        if (event.target.id === 'chapter-body') {
            G.editor.text = event.target.value;
            markDirty();
        }
        if (event.target.id === 'chapter-title') {
            G.editor.title = event.target.value;
            markDirty();
        }
    }
});
document.addEventListener('change', async (event) => {
    const e = event.target;
    try {
        if(['f-task_kind','f-task_state'].includes(e.id)){G[e.id==='f-task_kind'?'taskKind':'taskState']=e.value;G.taskListPage=0;renderTaskContent();return;}
        if ($('#modal').dataset.kind === 'writing' && ['f-writing_goal', 'f-volume_id'].includes(e.id))
            updateWritingGoal(e.id === 'f-volume_id');
        for(const kind of Object.keys(AUTHOR_PROMPTS))if(e.id===kind+'-enabled')markAuthorPromptDirty(kind);
        if (e.id === 'review-volume' || e.id === 'review-state') {
            G[e.id === 'review-volume' ? 'reviewVolume' : 'reviewState'] = e.value;
            G.reviewListPage = 0;
            renderReviewList();
        }
        if (e.id === 'project-select')
            await switchProject(e.value);
        if (e.id === 'branch-select') {
            G.editorRequest = (G.editorRequest || 0) + 1;
            await saveEditor();
            G.branch = e.value;
            G.volume = null;
            G.timelineFocus = null;
            G.qualityRun = null;
            G.editorKind = null;
            G.visibleMemoryResults = null;
            G.memoryQuery = '';
            G.memoryPOV = '';
            G.editor = null;
            G.reviewDraft = null;
            G.reviewSelection = null;
            G.reviewKind = 'draft';
            G.reviewQuery = '';
            G.reviewVolume = '';
            G.reviewState = 'pending';
            G.memoryResults = null;
            await refresh();
            renderShell();
        }
        if (e.id === 'timeline-volume') {
            G.volume = e.value || null;
            renderPage();
        }
        if (e.id === 'review-draft-select') {
            G.reviewDraft = e.value ? await api('draft', null, { id: e.value }) : null;
            renderPage();
        }
        if (e.id === 'memory-pov') {
            G.memoryPOV = e.value;
            G.memoryResults = await api('search', null, { q: G.memoryQuery, pov: e.value });
            renderPage();
        }
        if(e.id==='plan-pending-only'){G.planPendingOnly=e.checked;G.planListPage=0;renderPage();}
        if(e.id==='planner-chapter-select'){G.plannerChapterKey=e.value;renderPage();}
        if(e.id==='plan-volume-select'){
            const unit=$('#plan-unit-select');if(unit){unit.innerHTML=planUnitOptions(e.value);unit.value='';}
        }
        if (e.name === 'engine' && $('#engine-notice'))
            $('#engine-notice').innerHTML = notice(e.value === 'demo' ? '将载入固定离线样稿。不会连接模型、产生 token 或 API 费用。' : '会将本章资料发送到你配置的模型服务商；调用前预留费用。', e.value === 'demo' ? 'orange' : '');
    }
    catch (error) {
        toast(error.message, true);
    }
});
document.addEventListener('submit', async (event) => {
    event.preventDefault();
    const form = event.target;
    if (form.id === 'modal-form') {
        const callback = modalSubmit;
        const epoch = G.modalEpoch;
        if (!callback)
            return;
        const button = $('#modal-submit');
        if (button)
            button.disabled = true;
        const error = $('#modal-error');
        if (error)
            error.textContent = '';
        try {
            const result = await callback(new FormData(form));
            if (result !== false && G.modalEpoch === epoch && modalSubmit === callback)
                closeModal();
        }
        catch (e) {
            const target = G.modalEpoch === epoch ? $('#modal-error') : null;
            if (target)
                target.textContent = e.message;
            else
                toast(e.message, true);
        }
        finally {
            if (button?.isConnected)
                button.disabled = false;
        }
    }
    if(form.id==='model-routing-form')return saveModelRoutes(form);
    for(const kind of Object.keys(AUTHOR_PROMPTS))if(form.id===kind+'-policy-form')return saveAuthorPrompt(kind,form);
    if (form.id === 'provider-form') {
        const button = $('button[type=submit]', form);
        button.disabled = true;
        try {
            const f = new FormData(form);
            G.provider = await api('provider', { ...Object.fromEntries(f), clear_key: f.has('clear_key') });
            renderShell();
            toast('模型配置已保存。');
        }
        catch (e) {
            toast(e.message, true);
        }
        finally {
            button.disabled = false;
        }
    }
});
window.addEventListener('beforeunload', event => {
    if (G.dirty || G.saving) {
        event.preventDefault();
        event.returnValue = '';
    }
});
window.addEventListener('hashchange', () => {
    const page = location.hash.slice(1);
    if (PAGES[page] && page !== G.page)
        navigate(page).catch(e => toast(e.message, true));
});
async function bootstrap() {
    try {
        const url = new URL(location.href), [projects, provider] = await Promise.all([api('projects'), api('provider')]);
        G.projects = projects.projects;
        G.provider = provider;
        G.project = G.projects.some(p => p.id === url.searchParams.get('project')) ? url.searchParams.get('project') : G.projects[0]?.id;
        G.branch = url.searchParams.get('branch') || G.projects.find(p => p.id === G.project)?.default_branch;
        G.page = PAGES[url.hash.slice(1)] ? url.hash.slice(1) : 'overview';
        G.volume = url.searchParams.get('volume');
        G.timelineFocus = url.searchParams.get('event');
        if (G.project) {
            try {
                await refresh();
            }
            catch (e) {
                G.branch = G.projects.find(p => p.id === G.project)?.default_branch;
                await refresh();
            }
        }
        if (G.snap && url.searchParams.get('draft')) {
            try {
                await loadEditor(url.searchParams.get('draft'), 'draft');
                return;
            }
            catch (e) {
                toast(e.message, true);
            }
        }
        if (G.snap && url.searchParams.get('chapter')) {
            try {
                await viewSavedChapter(url.searchParams.get('chapter'));
                return;
            }
            catch (e) {
                toast(e.message, true);
            }
        }
        renderShell();
    }
    catch (error) {
        $('#app').innerHTML = `<div class="loading-screen"><span class="brand-symbol">叙</span><p>请启动本项目中的启动脚本，然后刷新页面。</p><p>${h(error.message)}</p></div>`;
    }
}
PAGES.styles = ['风格学习', 'STYLE LIBRARY', '从喜欢的文本中提炼方法，写出自己的故事。', 'book'];
PAGES.review[2] = '优先审校语言，再检查人物场景与事实衔接。';
pathIcons.trash = 'M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7';
CATEGORY.word_count = '章节字数';
CATEGORY.logic = '剧情逻辑';
CATEGORY.knowledge = '人物认知';
CATEGORY.character = '人物表现';
CATEGORY.style = '小说语言';
STATUS_NAMES.rewriting = '重写中';
const STYLE_NAMES = { language: '语言风格', narrative: '叙事手法', character: '人物描写' };
function wordTarget(chapter) {
    return Number(chapter?.target_chars || S()?.contract.chapter_target || 2600);
}
function wordStatus(chapter) {
    const count = chapter?.text == null ? Number(chapter?.chars || 0) : chars(chapter.text);
    const target = wordTarget(chapter);
    return { count, target, missing: Math.max(0, target - count), percent: Math.min(100, count / target * 100) };
}
function wordLabel(chapter, compact = false) {
    const w = wordStatus(chapter);
    return `<span class="word-meter ${w.missing ? 'under' : 'complete'}">${num(w.count)} / ${num(w.target)} 字${compact ? '' : `<small>${w.missing ? '还差 ' + num(w.missing) + ' 字' : '已达标'}</small>`}</span>`;
}
function routeButton(label, action, data = '', cls = 'text-btn') {
    return `<button type="button" class="${cls}" data-action="${action}" ${data}>${label}</button>`;
}
async function openChapter(revisionId) {
    const owner = scope(), ticket = G.editorRequest = (G.editorRequest || 0) + 1;
    await saveEditor();
    if (!sameScope(owner) || G.editorRequest !== ticket)
        return;
    const chapter = S().chapters.find(c => c.revision_id === revisionId || c.id === revisionId);
    if (!chapter)
        return loadEditor(revisionId, 'revision');
    const editor = await api('drafts', { ...owner, chapter_id: chapter.id, reuse: true, expected_head: head() });
    if (!sameScope(owner) || G.editorRequest !== ticket)
        return;
    G.editor = editor;
    G.editorKind = 'draft';
    G.dirty = false;
    G.page = 'writer';
    await refresh();
    if (!sameScope(owner))
        return;
    updateURL();
    renderShell();
}
async function prepareSavedReview(revisionId, operation = 'review') {
    if (G.preparingSavedReview) return;
    const owner = scope(), page = G.page, selection = G.reviewRequest || 0,
        navigation = G.navigationRequest || 0, editorRequest = G.editorRequest;
    const request = G.preparingSavedReview = {};
    const active = () => G.preparingSavedReview === request && sameScope(owner) && G.page === page &&
        (G.navigationRequest || 0) === navigation && (G.reviewRequest || 0) === selection && G.editorRequest === editorRequest;
    try {
        await saveEditor();
        if (!active()) return;
        if (!taskConfigured(operation === 'review' ? 'model_review' : 'rewriting')) return openModelManager();
        await refresh();
        if (!active()) return;
        const chapter = S().chapters.find(c => c.revision_id === revisionId);
        if (!chapter) throw new Error('已保存正文已有更新，请选择最新版本。');
        const draft = await api('drafts', {...owner, chapter_id:chapter.id, expected_head:head(),
            expected_revision_id:revisionId, reuse:true, review_session:true});
        if (!active()) return;
        await refresh();
        if (!active()) return;
        G.editorRequest = (G.editorRequest || 0) + 1;
        G.reviewRequest = (G.reviewRequest || 0) + 1;
        G.editor = draft; G.editorKind = 'draft'; G.dirty = false;
        G.reviewDraft = draft; G.reviewKind = 'draft'; G.reviewSelection = {id:draft.id, kind:'draft'};
        G.reviewState = 'pending'; G.reviewQuery = ''; G.reviewVolume = ''; G.reviewListPage = 0;
        G.reviewFilter = 'all'; G.reviewLayerFilter = 'all'; G.page = 'review';
        updateURL(); renderShell();
        if (draft.is_processing) return toast('本章正在处理，完成后会在这里显示结果。');
        return await startQuality(operation);
    } finally {
        if (G.preparingSavedReview === request) G.preparingSavedReview = null;
    }
}
function chapterOptions(chapterId, draftId = null) {
    const chapter = S().chapters.find(c => c.id === chapterId), draft = G.snap.drafts.find(d => d.id === draftId || d.chapter_id === chapterId);
    const item = draft || chapter;
    if (!item)
        return;
    openModal('第' + item.seq + '章 · ' + h(item.title), `<div class="chapter-menu">${btn(icon('pen', 15) + '打开编辑', draft ? 'open-draft' : 'open-chapter', 'full', `data-id="${h(draft?.id || chapter.revision_id)}" data-close="true"`)}${btn(icon('settings', 15) + '标题、字数与场景', 'chapter-meta', 'full', `data-id="${chapterId}" data-draft="${draft?.id || ''}"`)}${chapter ? `<div class="row">${btn('上移一章', 'move-chapter', 'grow', `data-id="${h(chapterId)}" data-direction="up"`)}${btn('下移一章', 'move-chapter', 'grow', `data-id="${h(chapterId)}" data-direction="down"`)}</div>` : ''}${chapter && draft ? btn('放弃本次修改', 'delete-draft', 'full', `data-id="${h(draft.id)}"`) : ''}${btn(icon('trash', 15) + '移到回收站', chapter ? 'delete-chapter' : 'delete-draft', 'danger full', `data-id="${h(chapter?.id || draft.id)}"`)}</div>`, null, null);
}
async function deleteItem(id, kind) {
    await saveEditor();
    const item = kind === 'chapter' ? S().chapters.find(c => c.id === id) : G.snap.drafts.find(d => d.id === id);
    if (!item)
        return;
    openModal('移到回收站', `<p>第 ${item.seq} 章 · ${h(item.title)}</p><p class="subtle mt8">之后可以在章节目录的回收站恢复。</p>`, async () => {
        const result = await api(kind === 'chapter' ? 'chapter/delete' : 'draft/delete', kind === 'chapter' ? { chapter_id: id, expected_head: head() } : { id, version: item.version });
        if (G.editor?.chapter_id === (item.chapter_id || item.id)) {
            G.editor = null;
            G.editorKind = null;
            G.dirty = false;
        }
        G.reviewDraft = null;
        await refresh();
        renderShell();
        toast('已移到回收站。');
    }, '移到回收站');
}
async function showTrash() {
    const owner = scope();
    await saveEditor();
    if (!sameScope(owner))
        return;
    const result = await api('trash', null, owner);
    if (!sameScope(owner))
        return;
    G.trashItems = result.items;
    openModal('章节回收站', `<div class="trash-list">${result.items.map(item => `<div class="trash-item"><div class="grow"><strong>第${item.seq}章 · ${h(item.title)}</strong><p class="source-line">${item.kind === 'chapter' ? '正文' : '编辑稿'} · ${num(item.chars || 0)} 字 · ${fmtTime(item.deleted_at)}</p></div>${btn('恢复', 'restore-item', 'small primary', `data-id="${h(item.id)}" data-kind="${item.kind}"`)}</div>`).join('') || empty('回收站是空的。')}</div>`, null, null);
}
function repairIssues(d) {
    const checks=new Map((d?.model_review?.repair_checks||[]).map(c=>[c.issue_id,c]));
    const pending=(d?.repair_targets||[]).filter(i=>!checks.get(i.issue_id)?.resolved).map(i=>({...i,current_quote:checks.get(i.issue_id)?.quote||i.current_quote,source_spans:checks.get(i.issue_id)?.quote?[{quote:checks.get(i.issue_id).quote}]:i.source_spans}));
    const keys=new Set(pending.map(i=>i.issue_id));
    return [...pending,...(d?.review?.issues||[]).filter(i=>(i.resolution||'open')==='open'&&!keys.has(i.issue_id))];
}
function repairToolbar(d,action) {
    return repairIssues(d).length?btn('按审核意见修改',action,'small',d.is_processing?'disabled':''):'';
}
function repairIssueButton(i) {
    return (i.resolution||'open')==='open'?btn('修改这处问题','repair-issue','small',`data-id="${h(i.issue_id)}"`):'';
}
function applyEditorActionResult(saved, owner, id, epoch) {
    if (!sameScope(owner) || G.editorKind !== 'draft' || G.editor?.id !== id || saved.id !== id || saved.version < G.editor.version) return false;
    if (G.dirty || G.editEpoch !== epoch) {
        // Keep typing that happened during this request; update only the save baseline.
        G.editor.version = saved.version;
        G.editor.base_commit = saved.base_commit;
        G.editor.review = null;
        G.editor.model_review = null;
        return false;
    }
    G.editor = saved;
    return true;
}
async function startQuality(operation = 'review', options = {}) {
    options=options||{};
    if (operation === 'rewrite' && !options.proposalId && !options.newCandidate) return startEditorModification(options);
    const owner = scope(), editorId = G.editor?.id, ticket = G.editorRequest;
    const isCurrentEditor = () => sameScope(owner) && G.editor?.id === editorId && G.editorRequest === ticket;
    await saveEditor();
    if (!isCurrentEditor())
        return;
    if (G.editorKind !== 'draft' || !G.editor)
        throw new Error('请先打开一个章节。');
    if (!taskConfigured(operation === 'review' ? 'model_review' : 'rewriting')) {
        openModelManager();
        return;
    }
    await refresh();
    if (!isCurrentEditor())
        return;
    let d = G.editor;
    if(operation==='rewrite'&&!options.proposalId&&!options.newCandidate&&d.rewrite_proposals?.length){
        return viewRewriteProposal(d.rewrite_proposals[0].id);
    }
    if (d.base_commit !== head()) {
        const current = S().chapters.find(c => c.id === d.chapter_id);
        if (current && d.origin_revision_id && current.revision_id !== d.origin_revision_id) {
            throw new Error('这章已有更新，请先查看版本对照。');
        }
        const epoch = G.editEpoch, rebased = await api('draft/rebase', { id: d.id, expected_head: head() }, owner);
        if (!isCurrentEditor() || !applyEditorActionResult(rebased, owner, d.id, epoch)) return;
        d = G.editor;
    }
    let candidate=null;
    if(options.proposalId){
        const view=await api('rewrite-proposal',null,{...owner,id:options.proposalId});
        if(!sameScope(owner)||G.editor?.id!==d.id)return;
        if(!view.can_apply||view.source.id!==d.id)throw new Error(view.reason||'候选已更新，请重新打开对照。');
        candidate=view.proposal;
    }
    const issues=repairIssues(candidate||d),targeted=operation==='rewrite'&&(options.repair||issues.length>0),requestKey=crypto.randomUUID();
    if(targeted&&!issues.length)throw new Error('当前版本没有待修改的审核问题，请先审核当前正文。');
    const checklist=targeted?`<div class="repair-selection mb"><h3>本次要解决的问题 · ${issues.length} 项</h3>${issues.map(i=>`<label class="repair-item"><input type="checkbox" name="issue_ids" value="${h(i.issue_id)}" ${!options.issueId||options.issueId===i.issue_id?'checked':''}><span><strong>${h(SEVERITY[i.severity]||'待修改')}</strong> ${h(i.explanation)}${issueQuote(i)?`<blockquote>${h(issueQuote(i))}</blockquote>`:''}</span></label>`).join('')}</div>`:'';
    const title=targeted?(candidate?'继续修改当前候选':'按审核意见修改'):operation==='rewrite'?'生成本章候选修订':'审核';
    openModal(title, `<div class="spread mb"><h3>第 ${d.seq} 章 · ${h(d.title)}</h3>${wordLabel(candidate||d, true)}</div><p class="modal-description">${targeted?'按选中问题定点修改，随后逐项复核是否解决。'+(candidate?'继续更新这份候选，保留每轮修改记录。':'修改结果放入候选稿，供你对照采用。'):operation === 'rewrite' ? '模型修订本章并审核候选版本。原稿保持不变，完成后对照两稿，再决定是否采用。' : '只检查当前正文并保存意见。字数不足或存在问题时也保留原文。'}每轮记录正文与用量。</p>${checklist}<div class="form-grid">${field('本次任务预算', 'budget', 1, { type: 'number', min: 0.000001, help: '使用模型单价对应的币种。' })}${targeted?`<p>本章目标 ${num(wordTarget(candidate||d))} 字</p>`:field('本章目标字数', 'target_chars', wordTarget(d), { type: 'number', min: 1, max: 100000 })}${field('补充要求', 'rewrite_note', '', { area: true, full: true, placeholder: '可说明希望保留或改进的场景。' })}</div>`, async (f) => {
        if(!sameScope(owner)||G.editor?.id!==d.id)throw new Error('当前章节已切换，请重新打开本次操作。');
        const selected=f.getAll('issue_ids');
        if(targeted&&!selected.length)throw new Error('请选择至少一个要修改的问题。');
        await saveEditor();
        if(!sameScope(owner)||G.editor?.id!==d.id)return;
        if (targeted&&G.editor.version!==d.version)throw new Error('正文或审核已更新，请重新选择问题。');
        if (!targeted&&Number(f.get('target_chars')) !== wordTarget(G.editor)) {
            const epoch=G.editEpoch,saved=await api('draft/save', { id: d.id, version: G.editor.version, target_chars: Number(f.get('target_chars')) },owner);
            if(!isCurrentEditor()||!applyEditorActionResult(saved,owner,d.id,epoch))return;
        }
        if(!isCurrentEditor())return;
        const extra=targeted?{rewrite_mode:'issues',issue_ids:selected,...(candidate?{proposal_id:candidate.id,proposal_version:candidate.version}:{})}:{};
        const run = await api('runs', { idempotency_key: requestKey, expected_head: head(), engine: 'api', operation, draft_id: d.id, draft_version: G.editor.version, mode: 'collaborative', max_chapters: 1, budget: Number(f.get('budget')), rewrite_note: f.get('rewrite_note'),...extra },owner);
        if(!sameScope(owner)||G.editor?.id!==d.id)return;
        G.qualityRun = { id: run.run_id, draftId: d.id };
        if(G.reviewDraft?.id===d.id)G.reviewDraft={...G.reviewDraft,is_processing:true,processing_phase:'queued'};
        G.writerFollowRun = run.run_id;
        G.writerPinnedRun = false;
        watchQuality(run.run_id, d.id, false);
        renderShell();
        toast('模型开始处理本章。');
    }, targeted?'开始按问题修改':operation === 'rewrite' ? '生成候选修订' : '开始审核');
}
async function watchQuality(runId, draftId, publish, owner = scope()) {
    try {
        if (!sameScope(owner))
            return;
        const { runs } = await api('runs', null, owner);
        if (!sameScope(owner))
            return;
        const run = runs.find(r => r.id === runId);
        if (!run)
            return;
        const job = run.jobs[0], status = job.status;
        if (['completed', 'awaiting_accept', 'blocked', 'failed', 'result_unknown', 'cancelled', 'paused'].includes(status)) {
            if (G.qualityRun?.id === runId) G.qualityRun = null;
            await refresh();
            if (!sameScope(owner))
                return;
            if (!G.dirty && !G.saving) {
                const epoch = G.editEpoch, editorRequest = G.editorRequest, selection = G.reviewRequest || 0;
                const draft = await api('draft', null, { ...owner, id: draftId });
                if (!sameScope(owner) || G.dirty || G.saving || G.editEpoch !== epoch)
                    return;
                if ((G.reviewRequest || 0) === selection &&
                    (G.reviewKind !== 'saved' && G.reviewDraft?.id === draftId || !G.reviewDraft && !G.reviewSelection)) {
                    G.reviewDraft = draft;
                    G.reviewKind = draft.status === 'accepted' ? 'saved' : 'draft';
                    G.reviewSelection = {id:G.reviewKind === 'saved' ? draft.accepted_revision || draft.saved_revision_id : draft.id, kind:G.reviewKind};
                    if (G.page === 'review') { renderReviewList(); renderReviewContent(); }
                }
                if (G.editor?.id === draftId && G.editorRequest === editorRequest) {
                    if (draft.status === 'accepted') {
                        if (G.page === 'writer')
                            await viewSavedChapter(draft.chapter_id);
                        else {
                            G.editor = null;
                            G.editorKind = null;
                        }
                    }
                    else {
                        G.editor = draft;
                        G.editorKind = 'draft';
                        if (G.page === 'writer')
                            renderShell();
                    }
                }
            }
            if (job.error)
                toast(job.error.message, true);
            else if (status === 'completed' || status === 'awaiting_accept')
                toast(run.payload?.operation === 'rewrite' ? (run.payload.delivery === 'editor' ? '编辑稿已修改，可再审核、继续修改或直接保存正文。' : '候选修订已就绪，请对照后决定是否采用。') : '审核意见已保存，原文保持不变。');
            return;
        }
        setTimeout(() => watchQuality(runId, draftId, publish, owner), 1600);
    }
    catch (error) {
        toast(error.message, true);
    }
}
function aiField(label, name, value = '', full = false, area = false) {
    const labels = { title: 'AI 起名', genre: 'AI 选题材', theme: 'AI 生成主题', conflict: 'AI 生成冲突' };
    return `<div class="form-field ${full ? 'full-width' : ''}"><div class="spread"><label for="f-${name}">${label}</label>${btn(icon('spark', 12) + labels[name], 'ai-idea', 'small ghost', `data-field="${name}"`)}</div>${area ? `<textarea class="field" id="f-${name}" name="${name}">${h(value)}</textarea>` : `<input class="field" id="f-${name}" name="${name}" value="${h(value)}" ${name === 'title' ? 'required' : ''}>`}</div>`;
}
function ideaProgressMessage(result, fieldName) {
    const state = result.network_retry || {}, pieces = [];
    pieces.push(state.status === 'reconnecting' ? '连接暂时中断，正在等待重连' : '正在生成' + IDEA_FIELDS[fieldName]);
    const connection = result.active_connection;
    if (connection) pieces.push([connection.profile_name, connection.model].filter(Boolean).join(' · '));
    const started = Date.parse(result.active_request?.started_at || result.created_at || '');
    if (Number.isFinite(started)) pieces.push('本次调用已等待 ' + Math.max(0, Math.floor((Date.now() - started) / 1000)) + ' 秒');
    if (result.request_timeout_seconds != null) pieces.push('连接 / 读取等待设置 ' + num(result.request_timeout_seconds) + ' 秒');
    if (state.count) pieces.push('自动重试 ' + num(state.count) + ' / ' + num(state.limit) + ' 次');
    else if (state.limit === 0) pieces.push('自动重试已关闭');
    if (result.output_tokens_limit != null) pieces.push('最大输出 ' + num(result.output_tokens_limit) + ' token');
    return pieces.join(' · ');
}
function ideaUsageMessage(usage) {
    if (!usage) return '';
    const pieces = [];
    if (usage.input_tokens != null || usage.output_tokens != null)
        pieces.push((usage.input_tokens == null ? '待核对' : num(usage.input_tokens)) + ' 输入 / ' + (usage.output_tokens == null ? '待核对' : num(usage.output_tokens)) + ' 输出 token' + (usage.reasoning_tokens ? '（其中 ' + num(usage.reasoning_tokens) + ' 为思考）' : ''));
    else if (usage.cost == null || usage.cost_is_estimate) pieces.push('调用用量待核对');
    if (usage.cost != null) pieces.push((usage.cost_is_estimate ? '估算费用 ' : '费用 ') + usage.cost.toFixed(5));
    if (usage.attempt_count > 1) pieces.push('累计 ' + num(usage.attempt_count) + ' 次调用');
    return pieces.length ? ' · ' + pieces.join(' · ') : '';
}
async function generateIdea(fieldName) {
    if (!Object.hasOwn(IDEA_FIELDS, fieldName))
        throw new Error('请选择明确的生成项目。');
    if (!taskConfigured(fieldName === 'all' ? 'book_idea' : 'book_field')) {
        $('#idea-status').innerHTML = notice('先连接模型，再回来生成构思。');
        return;
    }
    if (G.ideaRequest) {
        toast('正在生成' + IDEA_FIELDS[G.ideaRequest.field] + '，完成后可继续其他项目。');
        return;
    }
    const before = ideaValues(), token = crypto.randomUUID(), status = $('#idea-status');
    G.ideaRequest = { token, field: fieldName };
    const active = () => G.ideaRequest?.token === token;
    const buttons = $$('[data-action="ai-idea"]', $('#modal'));
    buttons.forEach(b => b.disabled = true);
    status.innerHTML = notice('正在生成' + IDEA_FIELDS[fieldName] + '，依据当前填写的内容…');
    try {
        const task = await api('ideas', { field: fieldName, preferences: before, budget: Number(before.idea_budget || 1), idempotency_key: token });
        if (!active())
            return;
        status.innerHTML = notice(h(ideaProgressMessage(task, fieldName)));
        let result;
        for (;;) {
            result = await api('ideas', null, { id: task.id });
            if (!active())
                return;
            if (!['running', 'queued'].includes(result.status))
                break;
            const progress = notice(h(ideaProgressMessage({ ...task, ...result }, fieldName)));
            if (status.innerHTML !== progress) status.innerHTML = progress;
            await new Promise(r => setTimeout(r, 1500));
            if (!active())
                return;
        }
        if (result.status !== 'completed') {
            throw new Error((result.error?.message || '这次构思未完成，请重新生成。') + ideaUsageMessage(result.usage));
        }
        if (!$('#modal').open || !active())
            return;
        const current = ideaValues();
        if (ideaBasis(current, fieldName === 'all' ? null : fieldName) !== ideaBasis(before, fieldName === 'all' ? null : fieldName)) {
            status.innerHTML = notice('生成期间设定已修改，本次结果按旧设定生成，未填入表单。请按当前设定重新生成。', 'orange');
            return;
        }
        const out = result.output;
        const keys = fieldName === 'all' ? (result.constraints?.generation_fields || BOOK_INPUTS.filter(k => !String(before[k] || '').trim())) : [fieldName];
        let applied = 0;
        for (const key of keys) {
            const input = $('#f-' + key);
            if (input && out[key] && input.value === String(before[key] || '')) {
                input.value = out[key];
                applied++;
            }
        }
        if (fieldName === 'all') {
            G.idea = { id: task.id, output: out, volume_count: Number(before.volume_count), plotBasis: ideaPlotBasis(ideaValues()), stale: false };
            renderIdeaPreview();
        }
        else
            updateIdeaPreviewValidity();
        const resultMessage = fieldName === 'all' && result.constraints?.adapt_genre_to_audience ? '已按目标读者调整题材方向，并补全整套构思。' : (applied || fieldName === 'all' ? '已生成' + IDEA_FIELDS[fieldName] + '，可以继续修改。' : '你已改写' + IDEA_FIELDS[fieldName] + '，保留当前内容。');
        status.innerHTML = notice(h(resultMessage + ideaUsageMessage(result.usage)));
    }
    catch (e) {
        if (active())
            status.innerHTML = notice(h(e.message), 'orange');
    }
    finally {
        if (active()) {
            G.ideaRequest = null;
            buttons.forEach(b => b.disabled = false);
        }
    }
}
async function renderStyles(el) {
    el.innerHTML = pageHeading(btn(icon('upload', 13) + '上传学习样本', 'sample-upload', 'primary')) + `<div class="style-intro card card-pad"><div><h2>把喜欢的写法，变成可用的创作方法</h2><p>上传小说、片段或写作笔记，提炼语言、场景组织和人物塑造技巧。启用后，模型会在写作、重写与审核时参考。</p></div>${btn('查看写作设置', 'nav', '', 'data-page="settings"')}</div><div class="style-categories">${Object.entries(STYLE_NAMES).map(([k, v]) => `<button class="card style-category ${G.sampleCategory === k ? 'selected' : ''}" data-action="sample-category" data-id="${k}"><span>${icon(k === 'language' ? 'pen' : k === 'narrative' ? 'timeline' : 'people', 22)}</span><h3>${v}</h3><p>${{ language: '用词、节奏、对话、感官细节', narrative: '视角、信息揭示、场景、悬念', character: '动作、动机、关系、人物声音' }[k]}</p></button>`).join('')}</div><div class="spread mt"><h2>${STYLE_NAMES[G.sampleCategory] || '全部样本'}</h2>${G.sampleCategory ? btn('查看全部', 'sample-category', 'small') : ''}</div><div class="sample-grid mt" id="sample-list">${empty('正在读取样本…')}</div><p class="footer-note">支持 TXT、Markdown、DOCX、EPUB、HTML、RTF、ODT、文字型 PDF。每个文件最多 12 MB，原文件和学习结果保存在本项目中。</p>`;
    await updateSamples();
}
async function updateSamples() {
    if (G.page !== 'styles')
        return;
    clearTimeout(pollTimer);
    const owner = scope(), request = G.sampleRequest = (G.sampleRequest || 0) + 1;
    const current = () => G.page === 'styles' && sameScope(owner) && G.sampleRequest === request;
    const data = await api('samples', null, owner);
    if (!current())
        return;
    const activeSamples = new Set((S().style_examples || []).filter(x => x.enabled !== false).map(x => x.sample_id));
    if (data.samples.some(x => x.active !== activeSamples.has(x.id)))
        await refresh();
    if (!current())
        return;
    G.samples = data.samples;
    const list = $('#sample-list');
    if (!list)
        return;
    const statusName = { processing: '读取文本中', uploaded: '已上传 · 待分析', analyzing: '学习中', ready: '已提炼', failed: '需要重试', result_unknown: '调用待核对' };
    const rows = data.samples.filter(s => !G.sampleCategory || s.category === G.sampleCategory);
    list.innerHTML = rows.map(s => `<article class="card sample-card"><div class="spread">${tag(STYLE_NAMES[s.category])}${tag(s.active ? '写作中使用' : statusName[s.status] || s.status, s.active ? '' : s.status === 'failed' ? 'orange' : 'gray')}</div><h3>${h(s.name)}</h3><p class="source-line">${num(s.chars)} 字 · ${fmtTime(s.created_at)}${s.metadata?.truncated ? ' · 已取前 400 万字符抽样' : ''}${s.metadata?.format ? ' · ' + h(s.metadata.format) : ''}</p>${storyUI.learningHTML(s)}${s.analysis ? `<p>${h(s.analysis.summary)}</p><div class="technique-tags">${s.analysis.techniques.slice(0, 4).map(t => tag(h(t.name), 'gray')).join('')}</div>` : '<p class="subtle">' + (s.status === 'processing' ? (s.download_pending?'正在下载所选来源的正文。':'正在从文件中提取正文。') : s.status === 'analyzing' ? '模型正在分析样本的写作手法。' : '样本已保存，开始分析即可提炼写作技巧。') + '</p>'}${s.error ? notice(h(s.error), 'orange') : ''}<footer>${btn('查看样本', 'sample-detail', 'small', `data-id="${s.id}"`)}${s.download_pending ? btn(s.status==='processing'?'暂停下载':'继续下载',s.status==='processing'?'sample-download-pause':'sample-download-resume','small primary',`data-id="${s.id}"`) : s.status === 'ready' ? btn(s.active ? '暂停使用' : '用于当前作品', 'sample-use', 'small ' + (s.active ? '' : 'primary'), `data-id="${s.id}" data-enabled="${!s.active}"`) : !['processing', 'analyzing'].includes(s.status) ? btn('开始学习', 'sample-analyze', 'small primary', `data-id="${s.id}"`) : ''}</footer></article>`).join('') || `<section class="card full-width">${empty('上传一篇喜欢的小说或一个精彩片段。', 'sample-upload', '添加学习样本')}</section>`;
    if (data.samples.some(s => ['processing', 'analyzing'].includes(s.status)))
        pollTimer = setTimeout(() => { if (current()) updateSamples().catch(e => { if (sameScope(owner)) toast(e.message, true); }); }, 1800);
}
function fileBase64(file) {
    return new Promise((resolve, reject) => { const reader = new FileReader(); reader.onload = () => resolve(String(reader.result).split(',')[1]); reader.onerror = () => reject(new Error('文件读取失败，请重新选择。')); reader.readAsDataURL(file); });
}
function sampleModeField(mode='sample') { return selectField('学习范围', 'analysis_mode', options([['sample','代表性片段（较省用量）'],['full','全文分段学习（覆盖全部提取文字）']],mode)); }
function uploadSample() {
    const owner = scope();
    openModal('上传学习样本', `<div class="form-grid"><div class="upload-zone full-width">${icon('upload', 27)}<strong>选择小说、片段或写作资料</strong><input class="field" type="file" name="sample_files" accept=".txt,.md,.markdown,.docx,.epub,.html,.htm,.rtf,.odt,.pdf" multiple required><p>可一次添加多个文件，每个最多 12 MB。</p></div>${selectField('学习重点', 'category', options(Object.entries(STYLE_NAMES), G.sampleCategory || 'language'))}${field('每份样本的分析预算', 'budget', 1, { type: 'number', min: 0.000001 })}${sampleModeField()}<div class="full-width"><label class="checkbox-row"><input type="checkbox" name="analyze" ${taskConfigured('style_learning') ? 'checked' : ''}>上传后立即用模型学习</label><label class="checkbox-row mt8"><input type="checkbox" name="apply" checked>学习完成后用于当前作品</label></div><div class="full-width" id="upload-progress" role="status"></div></div>`, async (f) => {
        const epoch = G.modalEpoch, current = () => sameScope(owner) && G.modalEpoch === epoch && $('#modal').open;
        const files = f.getAll('sample_files').filter(x => x.size);
        if (!files.length)
            throw new Error('请选择文件。');
        if (files.some(x => x.size > 12 * 1024 * 1024))
            throw new Error('每个文件最多 12 MB，请将过大的文件拆成章节。');
        if (f.has('analyze') && !taskConfigured('style_learning'))
            throw new Error('请先连接模型，或取消立即学习。');
        for (let i = 0; i < files.length; i++) {
            if (!current()) return;
            $('#upload-progress').textContent = `上传 ${i + 1} / ${files.length}：${files[i].name}`;
            const content = await fileBase64(files[i]);
            if (!current()) return;
            await api('samples/upload', { ...owner, name: files[i].name, content_base64: content, category: f.get('category'), analysis_mode: f.get('analysis_mode') || 'sample', budget: Number(f.get('budget')), analyze: f.has('analyze'), apply: f.has('apply') });
        }
        if (!current()) return;
        await refresh();
        if (!current()) return;
        G.sampleCategory = f.get('category');
        G.page = 'styles';
        updateURL();
        renderShell();
        toast('样本已保存，处理进度会自动更新。');
    }, '上传样本', false, '同一篇小说可以分别学习语言、叙事和人物描写，也可以持续补充新的样本。');
}
function analyzeSample(id) {
    const s = byId(G.samples, id);
    if (!s)
        return;
    openModal('学习' + STYLE_NAMES[s.category], `<p class="mb">${h(s.name)}</p>${sampleModeField(s.analysis_mode||'sample')}${field('本次分析预算', 'budget', 1, { type: 'number', min: 0.000001 })}${s.status === 'result_unknown' ? '<label class="checkbox-row mt"><input type="checkbox" name="confirm_unknown" required>已核对上次调用记录，继续分析</label>' : ''}<label class="checkbox-row mt"><input type="checkbox" name="apply" checked>分析完成后用于当前作品</label>`, async (f) => { await api('samples/analyze', { id, analysis_mode:f.get('analysis_mode')||s.analysis_mode||'sample', budget: Number(f.get('budget')), apply: f.has('apply'), confirm_unknown: f.has('confirm_unknown') }); await updateSamples(); toast('已开始学习。'); }, '开始学习');
}
function sampleDetail(id) {
    const s = byId(G.samples, id);
    if (!s)
        return;
    const a = s.analysis;
    openModal(h(s.name), `<div class="row mb">${tag(STYLE_NAMES[s.category])}${tag(num(s.chars) + ' 字', 'gray')}</div>${a ? `<h3>学习结果</h3><p class="mt8">${h(a.summary)}</p><div class="sample-techniques mt">${a.techniques.map(t => `<article><h3>${h(t.name)}</h3><p>${h(t.description)}</p><blockquote>${h(t.quote)}</blockquote><p><strong>写作时：</strong>${h(t.application)}</p></article>`).join('')}</div><h3 class="mt">应用到这部作品</h3><p class="mt8">${h(a.writing_notes)}</p><h3 class="mt">审核要点</h3><ul>${(a.review_points || []).map(p => `<li>${h(p)}</li>`).join('')}</ul><div class="row mt">${btn(s.active ? '暂停使用' : '用于当前作品', 'sample-use', 'primary', `data-id="${s.id}" data-enabled="${!s.active}" data-close="true"`)}${btn('重新学习', 'sample-analyze', '', `data-id="${s.id}"`)}</div>` : ''}<details class="mt"><summary>查看抽样原文</summary>${(s.passages || []).map((p, i) => `<div class="quote"><strong>片段 ${i + 1}</strong><p>${h(typeof p === 'string' ? p : p.text)}</p></div>`).join('')}</details>${s.usage ? `<p class="source-line mt">本次分析费用 ${s.usage.cost == null ? '待核对' : s.usage.cost.toFixed(5)}</p>` : ''}`, null, null, true);
}
async function viewSource(revisionId, quote = '') {
    const owner = scope();
    const rev = await api('revision', null, { ...owner, id: revisionId });
    if (!sameScope(owner))
        return;
    const current = S().chapters.find(c => c.revision_id === revisionId);
    openModal(h(rev.title) + ' · 原文', `<p class="source-line">第${rev.seq}章 · ${h(storyTimeRange(rev.world_start,rev.world_end))}</p>${quote ? `<div class="quote">${h(quote)}</div>` : ''}<div class="source-text">${h(rev.text)}</div><div class="row mt">${current ? btn('编辑这一章', 'open-chapter', 'primary', `data-id="${revisionId}" data-close="true"`) : tag('历史版本', 'gray')}</div>`, null, null, true);
}
async function perform(action, e) {
    if (storyUI.actions[action]) return storyUI.actions[action](e);
    const id = e.dataset.id;
    if (e.dataset.close === 'true')
        closeModal();
    switch (action) {
        case 'task-refresh': return updateTasks();
        case 'task-page': G.taskListPage=Math.max(0,(G.taskListPage||0)+Number(e.dataset.direction));return renderTaskContent();
        case 'task-budget': return increaseTaskBudget(e.dataset.kind,id);
        case 'task-resume': return resumeTask(e.dataset.kind,id);
        case 'task-detail': return showTaskDetail(e.dataset.kind,id);
        case 'task-delete': return deleteTaskDialog(e.dataset.kind,id);
        case 'task-idea-restore': return restoreIdeaTask(id);
        case 'task-planning-restore': return restorePlanningTask(id);

        case 'view-saved-chapter': return viewSavedChapter(id);
        case 'revise-candidate': return reviseCandidate(id);
        case 'choose-review-chapter': return chooseReviewChapter(id, e.dataset.kind);
        case 'review-show-pending':
            G.reviewState='pending';G.reviewQuery='';G.reviewVolume='';G.reviewListPage=0;G.reviewDraft=null;G.reviewSelection=null;G.reviewFilter='all';
            renderPage();
            return G.reviewSyncPromise;
        case 'review-show-saved':
            G.reviewState = 'saved';
            G.reviewListPage = 0;
            return renderPage();
        case 'review-page':
            G.reviewListPage = (G.reviewListPage || 0) + Number(e.dataset.direction);
            return renderReviewList();
        case 'reset-prose-prompt': return resetProsePrompt();
        case 'reset-planning-prompt': return resetAuthorPrompt('planning');
        case 'reset-emotion-prompt': return resetAuthorPrompt('emotion');
        case 'reset-language-prompt': return resetAuthorPrompt('language');
        case 'reset-review-prompt': return resetAuthorPrompt('review');
        case 'reset-memory-prompt': return resetAuthorPrompt('memory');
        case 'reset-revision-prompt': return resetAuthorPrompt('revision');
        case 'writer-control-run': return controlWriterRun(id, e.dataset.control);
        case 'preview-writing-draft': return previewWritingDraft(id);
        case 'select-writing-run':
            G.writerFollowRun = id;
            G.writerPinnedRun = true;
            if (G.writerActivity && sameScope(G.writerActivity))
                $('#writer-activity').innerHTML = writerActivityHTML(G.writerActivity);
            return;
        case 'generate-batch': return generateDialog(null, 'chapters', e.dataset.volume);
        case 'generate-volume': return generateDialog(null, 'volume', e.dataset.volume);
        case 'delete-run': return deleteRunDialog(id);
        case 'new-project-ai': return newProject();
        case 'ai-idea': return generateIdea(e.dataset.field);
        case 'model-settings':
            if (G.ideaRequest)
                throw new Error('请等待当前生成完成，再调整模型。');
            return modelSettings(e.dataset.return);
        case 'open-chapter':
        case 'open-logical-chapter': return openChapter(id);
        case 'open-latest': {
            const ch = [...S().chapters].sort((a, b) => b.seq - a.seq)[0];
            return ch ? openChapter(ch.revision_id) : createNewDraft();
        }
        case 'edit-current': return openChapter(G.editor.revision_id || G.editor.chapter_id);
        case 'view-source':
        case 'evidence-open': return viewSource(id, e.dataset.quote || '');
        case 'chapter-options': return chapterOptions(id, e.dataset.draft || null);
        case 'delete-chapter': return deleteItem(id, 'chapter');
        case 'delete-draft': return deleteItem(id, 'draft');
        case 'show-trash': return showTrash();
        case 'restore-item':
            await api('trash/restore', { id, kind: e.dataset.kind, expected_head: head() });
            await refresh();
            renderShell();
            return showTrash();
        case 'move-chapter':
            await saveEditor();
            await api('chapter/move', { chapter_id: id, direction: e.dataset.direction, expected_head: head() });
            closeModal();
            await refresh();
            renderShell();
            return;
        case 'chapter-meta': {
            if (e.dataset.draft) {
                await loadEditor(e.dataset.draft, 'draft');
                return draftMeta();
            }
            const ch = byId(S().chapters, id);
            if (ch)
                await openChapter(ch.revision_id);
            return draftMeta();
        }
        case 'open-volume':
            G.volume = id;
            return navigate('planner');
        case 'open-milestone': {
            const m = byId(S().milestones, id);
            G.volume = m?.volume_id;
            G.timelineFocus = id;
            return navigate('timeline');
        }
        case 'write-volume': {
            G.volume = id;
            const plan = S().plans.find(p => p.volume_id === id && !planIsWritten(p));
            return createNewDraft(plan?.id);
        }
        case 'world-time': return openModal('故事当前时间', field('累计时间（'+storyTimeUnit()[0]+'）', 'world_day', storyTimeValue(S().world_day), { type: 'number', min: storyTimeValue(S().world_day) }) + field('时间推进原因', 'reason', '', { full: true, required: true }), async (f) => mutate('world_day', { day: storyTimeCoordinate(f.get('world_day')), reason: f.get('reason') }), '保存时间');
        case 'view-rewrite-proposal': return viewRewriteProposal(id);
        case 'discard-rewrite-proposal': return discardRewriteProposal(id, Number(e.dataset.version));
        case 'rewrite-current': return startQuality('rewrite', false);
        case 'rewrite-reviewed':
        case 'publish-reviewed':
            if (!await selectReviewedDraft())
                return;
            return action === 'publish-reviewed' ? acceptDialog() : startQuality('rewrite');
        case 'review-current-report':
            G.reviewDraft = G.editor;
            G.reviewKind = G.editorKind === 'revision' ? 'saved' : 'draft';
            G.reviewSelection = { id: G.reviewKind === 'saved' ? G.editor.revision_id : G.editor.id, kind: G.reviewKind };
            G.reviewState = G.reviewKind === 'saved' ? 'saved' : 'pending';
            G.reviewQuery = '';
            G.reviewVolume = '';
            G.reviewListPage = 0;
            return navigate('review');
        case 'review-saved-chapter': return prepareSavedReview(id, 'review');
        case 'modify-saved-chapter': return prepareSavedReview(id, 'rewrite');
        case 'model-manager': return openModelManager();
        case 'model-return-book': return returnToBook();
        case 'model-connect-codex': return connectCodex();
        case 'model-add': return editModelProfile();
        case 'model-edit': return editModelProfile(id);
        case 'model-copy': return editModelProfile(id, true);
        case 'model-default': return setDefaultModel(id);
        case 'model-delete': return deleteModelProfile(id);
        case 'sample-upload': return uploadSample();
        case 'sample-category':
            G.sampleCategory = id || null;
            return renderPage();
        case 'sample-detail': return sampleDetail(id);
        case 'sample-analyze': return analyzeSample(id);
        case 'sample-use':
            await api('samples/apply', { id, enabled: e.dataset.enabled === 'true', expected_head: head() });
            await refresh();
            renderShell();
            toast(e.dataset.enabled === 'true' ? '已加入这部作品的写作参考。' : '已暂停使用。');
            return;
        default: return performLegacy(action, e);
    }
}
const IDEA_FIELDS = { title: '书名', genre: '题材', theme: '核心主题', conflict: '核心冲突', all: '整套构思' };
const BOOK_INPUTS = ['title', 'genre', 'theme', 'conflict', 'audience', 'pov', 'style', 'target_chars', 'chapter_target', 'volume_count'];
function sameScope(s) { return s.project_id === G.project && s.branch_id === G.branch; }
function ideaValues() { return Object.fromEntries(new FormData($('#modal-form'))); }
function ideaBasis(values, exclude = null) { return JSON.stringify(BOOK_INPUTS.filter(k => k !== exclude).map(k => [k, String(values[k] ?? '').trim()])); }
function ideaPlotBasis(values) { return JSON.stringify(['genre', 'theme', 'conflict', 'audience', 'pov', 'style', 'volume_count'].map(k => [k, String(values[k] ?? '').trim()])); }
function updateIdeaPreviewValidity() {
    if (!G.idea || $('#modal').dataset.kind !== 'new-project')
        return;
    G.idea.stale = ideaPlotBasis(ideaValues()) !== G.idea.plotBasis;
    const box = $('#use-idea');
    if (box) {
        box.disabled = G.idea.stale;
        if (G.idea.stale)
            box.checked = false;
    }
    const note = $('#idea-plan-status');
    if (note)
        note.textContent = G.idea.stale ? '设定已更新，重新生成整套构思可同步人物与剧情。' : '人物和分卷剧情已按以上设定生成。';
}
function renderIdeaPreview() {
    if (!G.idea)
        return;
    const out = G.idea.output;
    const sections = (record, fields) => Object.entries(fields).filter(([key]) => record[key]).map(([key, label]) => planningText(label, record[key])).join('');
    const book = sections(out, {story_outline:'全书发展阶段与主人公长期变化',ending:'全书收束'});
    const volumes = (out.volumes || []).map((v, i) => `<details class="story-task"><summary>第${i + 1}卷 · ${h(v.title)}</summary><div class="planning-points">${sections(v, {summary:'本卷独立故事与人物目标',core_event:'核心事件',opening:'开局与新增处境',cause:'事件原因',participation:'人物介入与行动',turning_point:'改变局面的事件',character_arc:'人物实际变化',ending:'阶段结果',outcome:'结果策略',aftermath:'持续后果',handoff:'下一阶段'})}</div>${v.unit?`<h4>${h(v.unit.title)}</h4><div class="planning-points">${sections(v.unit,{goal:'首个剧情单元目标',causal_reason:'动机',start_state:'起始局面',end_state:'单元结果',handoff:'单元承接'})}</div>`:''}</details>`).join('');
    $('#idea-preview').innerHTML = `<section class="idea-preview"><label class="checkbox-row"><input type="checkbox" id="use-idea" name="use_idea" checked>沿用以下全书规划、人物与世界设定</label><p class="subtle mt8" id="idea-plan-status">人物和分卷剧情已按以上设定生成。</p>${book?`<div class="section-label">全书方向</div><div class="planning-points">${book}</div>`:''}<div class="section-label">分卷规划</div>${volumes}<div class="section-label">人物</div><div class="sample-techniques">${(out.characters || []).map(c => `<article><strong>${h(c.name)} · ${h(c.role)}</strong><p>${h(c.goal || c.belief || '')}</p></article>`).join('')}</div></section>`;
    if(out.world_bible || out.world_map) $('#idea-preview').innerHTML += `<section class="card card-pad mt"><h3>\u4e16\u754c\u89c2\u4e0e\u603b\u5730\u56fe</h3><p>${h(out.world_bible?.overview||'')}</p><p>${h(out.world_bible?.geography||'')}</p>${storyUI.mapHTML(out.world_map||{locations:[],routes:[]})}</section>`;
}
async function selectReviewedDraft() {
    const id = G.reviewDraft?.id;
    if (!id)
        throw new Error('请先选择要审核的章节。');
    const owner = scope(), selection = G.reviewRequest || 0, editorRequest = G.editorRequest;
    const active = () => sameScope(owner) && G.reviewDraft?.id === id && (G.reviewRequest || 0) === selection && G.editorRequest === editorRequest;
    await saveEditor();
    if (!active()) return false;
    const editor = await api('draft', null, { ...owner, id });
    if (!active())
        return false;
    G.editorRequest = (G.editorRequest || 0) + 1;
    G.editor = editor;
    G.editorKind = 'draft';
    G.reviewDraft = editor;
    G.reviewKind = 'draft';
    G.reviewSelection = {id,kind:'draft'};
    return true;
}
function continuationDrafts(volumeId) {
    return G.snap.drafts.filter(d => d.volume_id === volumeId && d.chars > 0 && !d.formal_chapter_id && !S().chapters.some(c => c.id === d.chapter_id));
}
function updateWritingGoal(resetVolume = false) {
    const goal = $('#f-writing_goal')?.value || 'next', volumeId = $('#f-volume_id')?.value;
    $('#writing-count').hidden = goal !== 'chapters';
    $('#writing-volume-target').hidden = goal !== 'volume';
    if ($('#writing-revision-option')) $('#writing-revision-option').hidden = goal !== 'volume';
    $('#f-max_chapters').disabled = goal !== 'chapters';
    $('#f-volume_target_chars').disabled = goal !== 'volume';
    $('#f-volume_id').disabled = goal === 'book';
    $('#f-plan_id').disabled = goal === 'book';
    if (resetVolume) {
        $('#f-volume_target_chars').value = byId(S().volumes, volumeId)?.target_chars || '';
        const plans = S().plans.filter(p => p.volume_id === volumeId && !planIsWritten(p));
        $('#f-plan_id').innerHTML = '<option value="">按最新正文接续规划</option>' + plans.map(p => `<option value="${h(p.id)}">${h(p.title)}</option>`).join('');
        $('#f-plan_id').value = plans[0]?.id || '';
    }
    const pending = continuationDrafts(volumeId), source = $('#writing-initial-draft');
    if (source.dataset.volumeId !== volumeId) {
        source.innerHTML = pending.length ? `<label class="checkbox-row"><input type="checkbox" name="include_initial" checked>先审核保存当前章，再接着写</label>${selectField('待保存章节（不计入新写章数）', 'initial_draft_id', pending.map(d => `<option value="${h(d.id)}" ${d.id === G.editor?.id ? 'selected' : ''}>第${d.seq}章 · ${h(chapterDisplayTitle(d))} · ${h(candidateLabel(d))} · ${num(d.chars)} 字</option>`).join(''), true)}` : '';
        source.dataset.volumeId = volumeId;
    }
    source.hidden = goal === 'book' || !pending.length;
    const volume = byId(S().volumes, volumeId), written = S().chapters.filter(c => c.volume_id === volumeId).reduce((n, c) => n + c.chars, 0);
    $('#writing-progress').textContent = goal === 'book' ? `按 ${S().volumes.length} 卷顺序续写，总目标约 ${num(S().volumes.reduce((n, v) => n + v.target_chars, 0))} 字。从首个未完成卷继续，保留已有正文；每卷完成后自动转入下一卷。` : `${volumeName(volumeId)}：已有 ${num(written)} 字，卷目标 ${num(volume?.target_chars)} 字。`;
}
function runJobHTML(job, run) {
    const stages = run.payload.delivery === 'editor' ? ['queued','preparing','rewriting','completed'] : run.payload.operation === 'review' ? ['queued', 'preparing', 'reviewing', 'completed'] : run.payload.operation === 'rewrite' ? ['queued', 'preparing', 'rewriting', 'reviewing', 'awaiting_accept', 'completed'] : ['queued', 'preparing', 'planning', 'writing', 'rewriting', 'reviewing', 'awaiting_accept', 'completed'], idx = stages.indexOf(job.phase), u = job.payload.usage;
    const canContinue = job.payload.draft_id && (run.status === 'paused' || (job.status === 'awaiting_accept' && run.payload.operation !== 'rewrite'));
    const priced = job.error?.code === 'UNKNOWN_COST' && u?.cost != null;
    return `<div class="run-job"><div class="spread"><strong>${job.payload.volume_revision ? '重构第 '+job.payload.volume_revision.seq+' 章' : job.seq === 0 ? '先保存当前章' : job.chapter?.seq ? '第 ' + job.chapter.seq + ' 章' : '新章节任务 ' + job.seq} · ${STATUS_NAMES[job.status] || job.status}</strong><div class="row wrap gap6">${canContinue ? btn(run.payload.operation === 'review' ? '重试审核' : run.payload.operation === 'rewrite' ? '继续修订' : '继续当前步骤', 'control-run', 'small primary', `data-id="${h(run.id)}" data-control="resume"`) : ''}${job.payload.proposal_id ? btn('对照候选修订', 'view-rewrite-proposal', 'small primary', `data-id="${h(job.payload.proposal_id)}"`) : ''}${job.payload.draft_id ? btn(run.payload.operation === 'rewrite' && run.payload.delivery !== 'editor' ? '查看原稿审核意见' : '查看审核意见', 'open-review-report', 'small', `data-id="${h(job.payload.draft_id)}"`) : ''}${job.payload.draft_id ? btn(icon('pen', 11) + '打开编辑稿', 'open-draft', 'small', `data-id="${h(job.payload.draft_id)}"`) : ''}</div></div><div class="stage-track">${stages.map((stage, i) => `<span class="stage ${i < idx ? 'done' : i === idx ? 'current' : ''}">${STATUS_NAMES[stage] || '重写中'}</span>`).join('')}</div>${priced ? notice('已按当前单价估算用量，点击恢复即可继续。') : job.error ? notice(h(networkPauseMessage(job)) + ' <span class="mono">' + h(job.error.code) + '</span>', 'red') : ''}${job.payload.output_retry?.count ? `<p class="source-line">${job.payload.output_retry.status === 'retrying' && job.phase === job.payload.output_retry.stage ? '正在自动重试生成格式' : '本章生成格式重试记录'} ${job.payload.output_retry.count} / ${job.payload.output_retry.limit} 次</p>` : ''}${job.payload.review_retry?.count ? `<p class="source-line mb">${job.payload.review_retry.status === 'succeeded' ? '已完成的审核重试' : '自动重审'} ${num(job.payload.review_retry.count)} / ${num(job.payload.review_retry.limit)} 次 · 正文已保留</p>` : ''}${job.payload.repair_retry?.count ? `<p class="source-line mb">${job.payload.repair_retry.status === 'succeeded' || job.payload.repair_retry.status === 'recovered' ? '已完成的修改重试' : '修改自动重试'} ${num(job.payload.repair_retry.count)} / ${num(job.payload.repair_retry.limit)} 次 · 原稿与问题清单已保留</p>` : ''}${job.payload.generated_plan ? `<details class="mb"><summary>本章自动细纲 · ${h(job.payload.generated_plan.title)}</summary><p class="subtle mt8">${h(job.payload.generated_plan.goal)}</p>${(job.payload.generated_plan.scenes || []).map(s => `<p class="source-line mt8">${h(s.title)} · ${h(s.purpose)}</p>`).join('')}</details>` : ''}${job.dice ? `<div class="source-line mb">${icon('dice', 13)}情节选项 ${h(job.dice.selected.id + ' ' + job.dice.selected.text)}</div>` : ''}<div class="job-log">${(job.events || []).map(e => `<p><time>${fmtTime(e.created_at)}</time>${h(e.message)}</p>`).join('')}</div>${job.event_count > 30 ? '<p class="source-line mt8">显示最近 30 条进度，完整记录已保存在本地。</p>' : ''}${u ? `<div class="spread mt8"><span class="source-line">${u.attempt_count || job.payload.attempts?.length || 1} 次调用尝试${u.models_used?.length ? ' · ' + u.models_used.map(h).join(' / ') : ''}</span>${u.cost == null || u.cost_is_estimate ? btn('核对计费', 'reconcile-usage', 'small', `data-id="${h(job.id)}"`) : ''}</div><p class="source-line mt8">${u.input_tokens == null ? '待核对' : num(u.input_tokens)} 输入 / ${u.output_tokens == null ? '待核对' : num(u.output_tokens)} 输出 token · ${h(u.cost_basis || '')} · ${u.cost_is_estimate ? '估算费用' : '费用'} ${u.cost == null ? '待核对' : u.cost.toFixed(5)}</p>` : ''}</div>`;
}
function volumeProgressLabel(v) {
    return v.completion_basis === 'chapter_plan' ? `本卷 ${num(v.chapters)} / ${num(v.target_chapters)} 章 · ${num(v.chars)} 字` : `本卷 ${num(v.chars)} / ${num(v.target_chars)} 字`;
}
function bookProgressLabel(b = {}) {
    const count = b.target_chapters ? `${num(b.chapters)} / ${num(b.target_chapters)} 章` : `${num(b.chars)} / ${num(b.target_chars)} 字`;
    return `全书 ${count} · 已完成 ${num(b.completed_volumes)} / ${num(b.total_volumes)} 卷`;
}
function runCardHTML(run, task=G.taskData?.tasks?.find(t=>t.kind==='run'&&t.id===run.id)) {
    const progress = run.progress || {}, v = progress.volume || {}, volume = run.payload.writing_scope === 'volume', completed = progress.completed_new_chapters ?? run.jobs.filter(j => j.seq > 0 && j.status === 'completed').length;
    const goal = run.payload.revision_only ? '修改现有章节，完成后结束' : run.payload.operation && run.payload.operation !== 'generate' ? '本章处理' : run.payload.writing_scope === 'book' ? `${bookProgressLabel(v.book)} · ${h(v.title || '')} · ${volumeProgressLabel(v)}` : volume ? `${h(v.title || volumeName(run.payload.volume_id))} · ${volumeProgressLabel(v)}` : `已完成 ${completed} / ${num(run.payload.max_chapters)} 个新章节`;
    return `<section class="card run-card"><div class="spread wrap gap6"><div class="row wrap"><h3>${({ review: '章节审核', rewrite: '章节重写', generate: '写作批次' })[run.payload.operation || 'generate']} ${h(run.id.slice(-6))}</h3>${tag(STATUS_NAMES[run.status] || run.status, run.status === 'paused' ? 'orange' : '')}${tag(run.payload.engine === 'demo' ? '离线演示' : '模型 API', 'gray')}</div><div class="row wrap gap6">${runControlsHTML(run)}${taskDeleteButton(task||{kind:'run',id:run.id,status:run.status})}</div></div><p class="source-line mt8">${fmtTime(run.created_at)} · ${goal}${progress.requested_revisions ? ' · 已重构 '+num(progress.completed_revisions)+' / '+num(progress.requested_revisions)+' 章' : ''} · ${run.payload.operation === 'rewrite' ? (run.payload.delivery === 'editor' ? '修改当前编辑稿，完成后自行选择审核或保存' : '生成候选修订，等待作者采用') : run.payload.operation === 'review' ? '只检查并保存意见' : run.payload.mode === 'automatic' ? '逐章审核、保存并继续' : '每章完成后等待确认'}</p>${taskBudgetHTML(task)}${run.payload.model_routes ? modelRouteSummary(Object.keys(run.payload.model_routes), run.payload.model_routes) : ''}${run.jobs.map(j => runJobHTML(j, run)).join('')}</section>`;
}
function deleteRunDialog(id) {
    return deleteTaskDialog('run',id);
}
function networkPauseMessage(job) {
    let message = job.error?.message || '本次调用未返回完整结果，请打开任务详情。';
    const transport = job.error?.details?.transport, retry = job.network_retry || job.payload?.network_retry;
    if (['connection_interrupted', 'incomplete_read', 'timeout'].includes(transport?.kind) && retry?.limit === 0 && !message.includes('设为 0 次')) {
        const connection = job.model_connection || job.error?.details?.connection;
        message += ' 发生中断时，' + (connection?.profile_name ? '「' + connection.profile_name + '」的' : '本连接的') + '网络自动重试设为 0 次，因此暂停；可在模型管理中调整。';
    }
    return message;
}
function writingActivityPhase(run) {
    const job = run.current_job;
    if (!job)
        return { key: run.status, text: run.status === 'completed' ? (run.writing_scope === 'book' ? '全书已写完' : '本卷已达到目标') : '等待开始', detail: '' };
    const n = job.chapter?.seq, chapter = n ? `第 ${n} 章` : '当前章';
    if ((run.status==='completed'||job.status==='completed')&&run.operation==='rewrite'&&run.delivery==='editor')
        return {key:'completed',text:chapter+'编辑稿已修改',detail:'可以再次审核、继续修改或直接保存正文。'};
    if ((run.status==='completed'||job.status==='completed')&&run.operation==='review')
        return {key:'completed',text:'本章审核已完成',detail:'审核意见已保存，正文由你单独保存。'};
    if (run.status === 'completed')
        return { key: 'completed', text: run.operation === 'review' ? '本章审核已完成' : run.operation === 'rewrite' ? '本章候选修订已采用' : run.writing_scope === 'book' ? '全书已写完' : '本次写作已完成', detail: run.operation === 'rewrite' ? '修订已写入编辑稿，原稿保留在修改历史中。' : run.mode === 'automatic' ? '正文已审核并保存。' : '审核意见已保存，原文保持不变。' };
    if (run.status === 'cancelled')
        return { key: 'cancelled', text: '任务已取消', detail: '已写内容保留，可以从这里继续创作。' };
    const outputRetry=job.output_retry;
    if (run.status==='running' && outputRetry?.status==='retrying' && outputRetry.stage===job.phase) {
        const stageName={planning:'章节规划',writing:'正文生成',rewriting:'整章重写'}[outputRetry.stage]||'当前步骤';
        return {key:job.phase,text:`正在重试${chapter}的${stageName} · ${outputRetry.count} / ${outputRetry.limit}`,detail:'生成格式未通过校验，已保留响应，正在自动重试当前步骤。'};
    }
    const reconnect=job.network_retry;
    if (run.status==='running' && reconnect?.count>0 && ['reconnecting','requesting'].includes(reconnect.status)) {
        const stageName={planning:'规划',writing:'写作',rewriting:'修改',reviewing:'审核'}[reconnect.stage]||'当前步骤';
        return {key:job.phase,text:`正在重试${chapter}的${stageName} · ${reconnect.count} / ${reconnect.limit}`,detail:reconnect.status==='reconnecting'?`网络连接中断，${reconnect.delay_seconds} 秒后自动重连。当前稿件与进度已保留。`:'已重新请求当前步骤，等待模型返回。'};
    }
    if (job.status === 'result_unknown') {
        const network = ['connection_interrupted', 'incomplete_read', 'timeout'].includes(job.error?.details?.transport?.kind);
        const stageName = {planning:'规划',writing:'写作',rewriting:'修改',reviewing:'审核'}[job.phase] || '';
        return { key: 'result_unknown', text: network ? `${chapter}${stageName}连接中断，已暂停` : `${chapter}的调用结果待核对`, detail: networkPauseMessage(job) };
    }
    if (['blocked', 'failed'].includes(job.status))
        return { key: 'blocked', text: `${chapter}需要处理，已暂停`, detail: job.error?.message || '打开任务详情调整后，可继续写作。' };
    if (job.status === 'awaiting_accept' && run.operation === 'rewrite')
        return { key: 'awaiting_accept', text: `${chapter}候选修订待确认`, detail: '原稿已保留。对照两稿后，选择采用修订或保留原稿。' };
    if (job.status === 'awaiting_accept')
        return { key: 'awaiting_accept', text: `${chapter}已审核，等待保存`, detail: '打开编辑稿审阅，或选择自动保存并继续后面的章节。' };
    if (run.status === 'paused' && !job.active_call_stage)
        return { key: 'paused', text: `写作已暂停 · ${chapter}`, detail: '进度已保留，恢复后从当前步骤继续。' };
    const key = job.active_call_stage || job.phase || job.status;
    if (key === 'reviewing' && job.review_retry?.status === 'retrying' && job.review_retry.count > 0) {
        const reason = {review_schema:'上轮审核报告字段格式有误',json_syntax:'上轮审核报告格式无法读取',issue_quote:'上轮审核意见的原句未匹配',change_quote:'上轮状态记录的原句未匹配',issue_category:'上轮审核意见分类不明确',review_conclusion:'上轮审核结论与问题清单不一致',rule_reference:'上轮审核引用的规则有误',repair_check:'上轮审核未完整复核修改清单'}[job.review_retry.reason_kind || job.review_retry.feedback?.kind] || '上轮审核报告未通过校验';
        return { key: 'reviewing', text: `正在重新审核${chapter} · 第 ${job.review_retry.count} / ${job.review_retry.limit} 次${run.status === 'paused' ? '，完成后暂停' : ''}`, detail: reason + '。本次仅重试审核，已写正文保留。' };
    }
    if (key === 'rewriting' && job.repair_retry?.status === 'retrying' && job.repair_retry.count > 0)
        return {key:'rewriting',text:`正在重试${chapter}的修改 · 第 ${job.repair_retry.count} / ${job.repair_retry.limit} 次`,detail:'上轮修改结果未通过校验，正在按原稿和同一份问题清单重新修改，完成后继续原任务。'};
    if (key==='rewriting'&&run.delivery==='editor') return {key,text:'正在修改'+chapter,detail:'根据选中的审核意见和补充要求修改编辑稿，完成后由你选择下一步。'};
    const descriptions = { queued: [`等待处理${chapter}`, '任务按顺序执行，前一项完成后开始。'], preparing: [`正在准备${chapter}`, '整理前章正文、人物资料和本章要求。'], planning: [`正在规划${chapter}`, '接续前章，安排本章要发生的事和具体场景。'], writing: [`正在写${chapter}`, '模型正在生成正文，返回后核对字数并审核。'], rewriting: [`正在重写${chapter}${job.quality_round ? ' · 第 ' + job.quality_round + ' 轮' : ''}`, '根据字数要求和审核意见，重新写出完整章节。'], reviewing: [`正在审核${chapter}`, '检查字数、语言、人物行动与前后剧情。'], committing: [`正在保存${chapter}`, '本章已通过审核，正在保存正式正文。'], completed: [`${chapter}已保存，准备下一章`, '接下来会根据最新正文继续安排下一章。'] };
    const [text, detail] = descriptions[key] || [`正在处理${chapter}`, '任务正在推进。'];
    return { key, text: run.status === 'paused' ? text + '，完成后暂停' : text, detail };
}
function writingActivityPriority(run) {
    if (run.current_job?.active_call_stage)
        return run.status === 'running' ? 5 : 4;
    if (run.status === 'running' && ['preparing', 'planning', 'writing', 'rewriting', 'reviewing', 'committing'].includes(run.current_job?.status))
        return 5;
    if (run.status === 'running' && run.current_job?.status !== 'awaiting_accept')
        return 3;
    if (['running', 'paused'].includes(run.status))
        return 2;
    return 0;
}
function writerActivityHTML(data) {
    const rows = [...(data?.runs || [])].sort((a, b) => writingActivityPriority(b) - writingActivityPriority(a) || b.created_at.localeCompare(a.created_at));
    const preferred = rows.find(r => r.id === G.writerFollowRun);
    const run = preferred && (G.writerPinnedRun || writingActivityPriority(rows[0]) < 3 || writingActivityPriority(preferred) >= 3) ? preferred : rows[0];
    if (!run)
        return `<div class="writing-idle"><span class="writing-orb">${icon('pen', 18)}</span><div><strong>AI 当前空闲</strong><p>可以手动写作，或点击“续写下一章”开始。</p></div></div>`;
    const job = run.current_job, c = job?.chapter || {}, phase = writingActivityPhase(run), p = run.progress || {}, v = p.volume || {}, isGeneration = run.operation === 'generate';
    const live = ['queued', 'preparing', 'planning', 'writing', 'rewriting', 'reviewing', 'committing'].includes(phase.key);
    const volume = c.volume_seq ? `第 ${c.volume_seq} 卷 · ${c.volume_title}` : volumeName(c.volume_id || v.volume_id);
    let progressText = '', percent = 0;
    if (isGeneration && run.writing_scope === 'book') {
        const b = v.book || {};
        progressText = `${bookProgressLabel(b)} · ${volumeProgressLabel(v)}`;
        percent = b.target_chapters ? Math.min(100, (b.chapters || 0) / b.target_chapters * 100) : b.target_chars ? Math.min(100, (b.chars || 0) / b.target_chars * 100) : 0;
    }
    else if (isGeneration && run.writing_scope === 'volume') {
        progressText = run.revision_only ? `已重构 ${num(p.completed_revisions)} / ${num(p.requested_revisions)} 章 · 完成后结束` : `${p.requested_revisions ? '已重构 '+num(p.completed_revisions)+' / '+num(p.requested_revisions)+' 章 · ' : ''}${volumeProgressLabel(v)}`;
        percent = run.revision_only ? Math.min(100, (p.completed_revisions || 0) / Math.max(1, p.requested_revisions || 0) * 100) : v.completion_basis === 'chapter_plan' ? Math.min(100, v.chapters / Math.max(1, v.target_chapters) * 100) : v.target_chars ? Math.min(100, v.chars / v.target_chars * 100) : 0;
    }
    else if (isGeneration) {
        progressText = `已完成 ${num(p.completed_new_chapters)} / ${num(p.requested_new_chapters)} 个新章节`;
        percent = p.requested_new_chapters ? Math.min(100, p.completed_new_chapters / p.requested_new_chapters * 100) : 0;
    }
    else
        progressText = run.operation === 'rewrite' ? (run.delivery==='editor'?'当前任务：修改编辑稿':'当前任务：重写并审核本章') : '当前任务：模型审核本章';
    const words = c.chars != null ? `已返回 ${num(c.chars)} / ${num(c.target_chars)} 字` : `本章最低 ${num(c.target_chars)} 字`;
    const steps = run.delivery==='editor' ? ['准备','修改','完成'] : isGeneration ? ['准备', '规划', '写作', '审核', '保存'] : run.operation === 'rewrite' ? ['准备', '重写', '审核', '完成'] : ['准备', '审核', '完成'];
    const stageKey = ['blocked', 'paused', 'result_unknown', 'awaiting_accept'].includes(phase.key) ? job?.phase : phase.key;
    let index = run.delivery==='editor' ? ({queued:0,preparing:0,rewriting:1,completed:2})[stageKey] : isGeneration ? ({ queued: 0, preparing: 0, planning: 1, writing: 2, rewriting: 2, reviewing: 3, awaiting_accept: 3, committing: 4, completed: 4 })[stageKey] : run.operation === 'rewrite' ? ({ queued: 0, preparing: 0, rewriting: 1, writing: 1, reviewing: 2, awaiting_accept: 2, committing: 3, completed: 3 })[stageKey] : ({ queued: 0, preparing: 0, reviewing: 1, awaiting_accept: 1, committing: 2, completed: 2 })[stageKey];
    if (index == null)
        index = 0;
    const finished = run.status === 'completed', stopped = ['blocked', 'paused', 'result_unknown'].includes(phase.key), waiting = phase.key === 'awaiting_accept';
    const mayPreview = job && c.draft_id;
    const canEdit = mayPreview && (!live || finished) && !job.active_call_stage;
    const controls = `${job?.proposal_id ? btn('对照候选修订', 'view-rewrite-proposal', 'small primary', `data-id="${h(job.proposal_id)}"`) : ''}${canEdit ? btn('查看审核意见', 'open-review-report', 'small', `data-id="${h(c.draft_id)}"`) : ''}${mayPreview ? btn(icon('file', 12) + (canEdit ? '打开这一章' : '查看当前稿'), canEdit ? 'open-draft' : 'preview-writing-draft', 'small', `data-id="${h(c.draft_id)}"`) : ''}${run.status === 'running' && !waiting ? btn(icon('pause', 11) + '暂停', 'writer-control-run', 'small', `data-id="${h(run.id)}" data-control="pause"`) : ''}${run.status === 'paused' || (waiting && run.operation !== 'rewrite') ? btn(icon('play', 11) + (waiting ? '保存并继续' : '恢复任务'), 'writer-control-run', 'small primary', `data-id="${h(run.id)}" data-control="resume"`) : ''}${btn('任务详情', 'nav', 'small ghost', 'data-page="tasks"')}`;
    const other = rows.filter(r => r.id !== run.id && ['running', 'paused'].includes(r.status));
    const mismatch = G.editor && c.seq && (c.chapter_id ? G.editor.chapter_id !== c.chapter_id : G.editor.seq !== c.seq);
    return `<div class="writing-live ${live ? 'is-running' : ''} ${stopped ? 'is-paused' : ''} ${finished ? 'is-complete' : ''}"><div class="writing-live-head"><div class="writing-live-title"><span class="writing-orb">${icon(live ? 'spark' : finished ? 'check' : stopped ? 'pause' : 'file', 18)}</span><div><div class="writing-live-label">AI 写作动态 · ${run.engine === 'demo' ? '离线示例' : run.operation === 'review' ? '章节审核' : run.operation === 'rewrite' ? '章节重写' : '连续写作'}</div><h2>${h(phase.text)}</h2></div></div><div class="row wrap gap6">${controls}</div></div><div class="writing-live-body"><div class="writing-chapter-line"><strong>${c.title ? h(c.title) : !job ? (run.writing_scope === 'book' ? '全书目标已完成' : '本卷目标已完成') : phase.key === 'queued' ? '等待安排本章' : '本章标题正在构思中'}</strong><span>${h(volume)}</span>${job ? `<span>${words}</span>` : ''}${job?.model_connection ? `<span>本步骤：${h(job.model_connection.profile_name)} · ${h(job.model_connection.model)}</span>` : ''}${job?.seq === 0 ? tag('先保存当前章，不计入新写章数', 'orange') : ''}</div><p class="writing-description ${stopped ? 'needs-action' : ''}">${h(phase.detail)}</p><ol class="writing-stages" aria-label="当前章节流程">${steps.map((label, i) => `<li class="${finished || i < index ? 'done' : i === index ? 'current' : ''}" ${i === index && !finished ? 'aria-current="step"' : ''}><span>${finished || i < index ? '✓' : i + 1}</span>${label}</li>`).join('')}</ol><div class="writing-batch-progress"><span>${progressText}</span><span class="writing-mode">${run.operation === 'rewrite' ? '候选修订由你决定是否采用' : run.operation === 'review' ? '只检查并保存意见' : run.mode === 'automatic' ? '逐章审核保存，自动继续' : '每章完成后等待确认'}</span></div>${isGeneration ? `<div class="progress"><span style="width:${percent}%"></span></div>` : ''}${mismatch ? `<p class="writing-view-note">阅读区当前是第 ${G.editor.seq} 章，AI 任务正在处理第 ${c.seq} 章。</p>` : ''}</div>${other.length ? `<div class="writing-other"><span>其他任务</span>${other.slice(0, 3).map(r => btn(h(writingActivityPhase(r).text), 'select-writing-run', 'small ghost', `data-id="${h(r.id)}"`)).join('')}${other.length > 3 ? routeButton('还有 ' + (other.length - 3) + ' 项 · 查看全部', 'nav', 'data-page="tasks"') : ''}</div>` : ''}</div>`;
}
function startWriterActivity() {
    const ticket = G.writerActivityTicket = (G.writerActivityTicket || 0) + 1, owner = scope(), container = $('#writer-activity');
    if (!container)
        return;
    const cached = G.writerActivity;
    container.innerHTML = cached && cached.project_id === owner.project_id && cached.branch_id === owner.branch_id ? writerActivityHTML(cached) : '<div class="writing-idle"><span class="writing-orb">' + icon('task', 18) + '</span><div><strong>正在读取写作进度…</strong><p>当前章节、处理步骤和批次进度会显示在这里。</p></div></div>';
    updateWriterActivity(ticket, owner);
}
async function updateWriterActivity(ticket = G.writerActivityTicket, owner = scope()) {
    const active = () => G.page === 'writer' && sameScope(owner) && G.writerActivityTicket === ticket;
    if (!active())
        return;
    clearTimeout(pollTimer);
    const request = G.writerActivityRequest = (G.writerActivityRequest || 0) + 1, current = () => active() && G.writerActivityRequest === request;
    try {
        const data = await api('runs/activity', null, owner);
        if (!current())
            return;
        if (data.head && data.head !== head()) {
            await refresh();
            if (!current())
                return;
            const directory = $('.editor-directory');
            if (directory)
                directory.innerHTML = directoryHTML();
        }
        G.writerActivity = data;
        updatePublicationUI();
        const container = $('#writer-activity'), html = writerActivityHTML(data);
        if (container && container.innerHTML !== html)
            container.innerHTML = html;
        const connection = $('#writer-activity-connection');
        if (connection) {
            connection.textContent = '自动更新';
            connection.classList.remove('offline');
        }
    }
    catch (error) {
        if (!current())
            return;
        const connection = $('#writer-activity-connection');
        if (connection) {
            connection.textContent = '连接中断，正在重试';
            connection.classList.add('offline');
        }
        if (!G.writerActivity || G.writerActivity.project_id !== owner.project_id || G.writerActivity.branch_id !== owner.branch_id) {
            const container = $('#writer-activity');
            if (container)
                container.innerHTML = notice('暂时无法读取任务状态，稍后会自动重试。', 'orange');
        }
    }
    finally {
        if (current())
            pollTimer = setTimeout(() => updateWriterActivity(ticket, owner), 1600);
    }
}
async function controlWriterRun(id, action) {
    const owner = scope();
    if (action === 'resume') {
        const data = await api('runs', null, owner);
        if (!sameScope(owner))
            return;
        G.runs = data.runs;
    }
    await controlRun(id, action);
    if (sameScope(owner))
        await updateWriterActivity();
}
async function previewWritingDraft(id) {
    const owner = scope(), draft = await api('draft', null, { ...owner, id });
    if (!sameScope(owner))
        return;
    openModal(`第 ${draft.seq} 章 · ${h(draft.title)}`, `<p class="source-line mb">最近保存的稿件 · ${num(chars(draft.text))} 字</p><div class="source-text">${h(draft.text)}</div>`, null, null, true);
}
function chapterDisplayTitle(item) {
    const title = String(item?.title || '未命名章节');
    return title.replace(/^第[零〇一二三四五六七八九十百千万两\d]+[章节回][\s　:：.．、·-]+/u, '') || title;
}
function chapterGroupKey(d) {
    if (d.chapter_group_id)
        return d.chapter_group_id;
    const formal = S()?.chapters.find(c => c.id === d.chapter_id || (d.plan_id && c.plan_id === d.plan_id && c.volume_id === d.volume_id));
    return formal ? 'chapter:' + formal.id : d.plan_id ? 'plan:' + d.volume_id + ':' + d.plan_id : 'chapter:' + d.chapter_id;
}
function candidateLabel(d) {
    if (d.draft_variant_count > 1)
        return '候选稿 ' + d.draft_variant_index + ' / ' + d.draft_variant_count;
    return d.origin_revision_id ? '修订草稿' : d.formal_chapter_id && d.formal_chapter_id !== d.chapter_id ? '另一候选稿' : '草稿';
}
function chapterPublicationState(d, kind = 'draft', dirty = false) {
    if (!d)
        return { key: 'draft', label: '草稿 · 未存正文', detail: '', busy: false };
    const formal = S()?.chapters.find(c => c.id === d.chapter_id || c.revision_id === d.revision_id);
    if (kind === 'revision' || kind === 'chapter' || d.status === 'accepted')
        return { key: 'saved', label: formal ? '正文 · 已保存' : '历史正文 · 已保留', detail: (formal ? '当前查看的是已保存的正式正文。' : '当前查看的是保留的历史正文版本。')+savedReviewLabel(d), busy: false };
    const matched = G.writerActivity?.runs.find(r => r.current_job?.chapter?.draft_id === d.id), job = matched?.current_job;
    const reviewSource=G.page==='review'&&typeof d.is_processing==='boolean';
    const busy = reviewSource ? d.is_processing : job ? ['queued', 'preparing', 'planning', 'writing', 'rewriting', 'reviewing', 'committing'].includes(job.status) : !!d.is_processing || G.qualityRun?.draftId === d.id;
    const phase = reviewSource ? d.processing_phase : job?.active_call_stage || job?.phase || d.processing_phase;
    if (busy)
        return { key: 'busy', label: (STATUS_NAMES[phase] || 'AI 处理中') + ' · 未存正文', detail: '模型正在处理这份草稿，完成后会更新审核或保存状态。', busy: true };
    if (d.formal_chapter_id && d.formal_chapter_id !== d.chapter_id)
        return { key: 'candidate', label: '候选稿 · 本章已有正文', detail: '这份候选稿保留在本章下；要采用它，请先选择“作为本章修订”。', busy: false };
    if (dirty)
        return { key: 'draft', label: '草稿已修改 · 未存正文', detail: '草稿会自动保存到本地；点击“保存正文”后更新正式正文，审核可单独进行。', busy: false };
    if (d.has_unpublished_changes === false && !d.has_review_session)
        return { key: 'saved-copy', label: '正文已保存 · 当前为编辑副本', detail: '这份编辑副本与已保存正文一致，当前没有待处理的审核事项。', busy: false };
    const r = d.review, valid = r && r.base_commit === head() && r.plan_version === S()?.plan_version && r.style_version === S()?.style_version;
    if(r?.model_requirements_current===false)
        return {key:'draft',label:'旧审核意见 · 待复核',detail:'原报告已保留。点击审核可按当前要求复核，也可直接保存正文。',busy:false};
    const enough = !wordStatus(d).missing, passed = valid && !(r.issues || []).some(i => i.severity === 'must_fix') && (r.model_checked && r.model_passed || S()?.contract.demo);
    if (passed && enough)
        return { key: 'ready', label: d.has_review_session && d.has_unpublished_changes === false ? '复核通过 · 正文未修改' : '审核通过 · 待存正文', detail: '本稿已通过审核。可以选择可选意见继续修改，或点击“保存正文”保存本次结果。', busy: false };
    if (r && !valid)
        return { key: 'draft', label: '草稿已修改 · 未存正文', detail: '草稿或作品资料已更新。可以直接保存正文，需要新意见时再点击审核。', busy: false };
    if (valid && r.model_checked && !r.model_passed)
        return { key: 'draft', label: '草稿 · 需要修改', detail: '勾选需要处理的意见，补充修改要求后让 AI 修改；也可以直接保存当前正文。', busy: false };
    if (d.has_review_session && d.has_unpublished_changes === false)
        return {key:'draft',label:'已保存正文 · 审校中',detail:'当前审校的是已保存正文。可点击审核获取意见，或填写修改要求；完成后再保存本次结果。',busy:false};
    if(!r&&d.last_ai_edit)
        return {key:'draft',label:'AI 已修改 · 未存正文',detail:'修改已写入编辑稿。可以再次审核、继续修改，或直接保存正文。修改前的文字可从修改记录恢复。',busy:false};
    if(!r&&d.recovery_info?.kind==='restored_original')
        return {key:'draft',label:'原稿已恢复 · 待审核',detail:'原来的章节内容已从改写历史恢复，另存的续写稿独立保留。可以继续编辑或按当前规则审核。',busy:false};
    if(!r&&d.recovery_info?.kind==='preserved_unexpected_continuation')
        return {key:'draft',label:'保留的续写稿 · 待确认',detail:'这份内容由越界重写另存保留，原章已恢复。确认本章计划、场景和时间后，可单独审核或保存正文。',busy:false};
    return { key: 'draft', label: d.origin_revision_id ? '修订草稿 · 未更新正文' : '草稿 · 未存正文', detail: d.origin_revision_id ? '已有正文仍保留，当前修订尚未保存到正式正文。' : '本稿已自动保存到本地，尚未作为正式正文保存。', busy: false };
}
function publicationBadge(d, kind = 'draft', dirty = false) {
    const state = chapterPublicationState(d, kind, dirty);
    return `<span class="publication-badge ${state.key}">${icon(state.key === 'saved' || state.key === 'saved-copy' ? 'check' : state.busy ? 'spark' : 'file', 11)}${h(state.label)}</span>`;
}
function publicationPanelHTML(d, kind, dirty = false) {
    const state = chapterPublicationState(d, kind, dirty), revision = d.saved_revision_id || S()?.chapters.find(c => c.id === d.chapter_id)?.revision_id;
    return `<div class="publication-panel ${state.key}"><div>${publicationBadge(d, kind, dirty)}${d.draft_variant_count > 1 ? tag(h(candidateLabel(d)), 'gray') : ''}<p>${h(state.detail)}</p></div>${state.key === 'candidate' ? btn('作为本章修订', 'revise-candidate', 'small', `data-id="${h(d.id)}"`) : state.key === 'saved-copy' && revision ? btn('查看已保存正文', 'view-saved-chapter', 'small', `data-id="${h(revision)}"`) : ''}</div>${rewriteProposalsHTML(d)}`;
}
function draftStorageLabel(d, dirty = false) {
    return dirty ? '草稿正在编辑 · 即将自动保存' : d?.origin_revision_id ? '修订草稿已自动保存 · 尚未更新正文' : '草稿已自动保存 · 尚未存为正文';
}
function reviewPendingDraft(d) {
    return d.status !== 'accepted' && (d.has_unpublished_changes !== false || d.has_review_session || !!d.rewrite_proposals?.length) && (!d.formal_chapter_id || d.formal_chapter_id === d.chapter_id);
}
function reviewEntries() {
    if (!G.snap)
        return [];
    const drafts = G.snap.drafts.map(d => ({ ...d, reviewKind: 'draft' })), saved = S().chapters.map(c => ({ ...c, reviewKind: 'saved' }));
    let rows = G.reviewState === 'saved' ? saved : G.reviewState === 'all' ? [...saved, ...drafts] : G.reviewState === 'ready' ? drafts.filter(d => reviewPendingDraft(d) && chapterPublicationState(d).key === 'ready') : drafts.filter(reviewPendingDraft);
    if (G.reviewVolume)
        rows = rows.filter(d => d.volume_id === G.reviewVolume);
    const query = (G.reviewQuery || '').trim().toLowerCase();
    if (query) {
        const match = query.match(/^(?:第\s*)?(\d+)\s*(?:章)?$/u);
        rows = rows.filter(d => match ? d.seq === Number(match[1]) : (d.seq + ' ' + d.title + ' ' + (d.goal || '')).toLowerCase().includes(query));
    }
    return rows.sort((a, b) => a.seq - b.seq || String(a.reviewKind).localeCompare(b.reviewKind) || String(a.updated_at || '').localeCompare(b.updated_at || ''));
}
function renderReviewList() {
    const rows = reviewEntries(), size = 20, pages = Math.max(1, Math.ceil(rows.length / size));
    G.reviewListPage = Math.max(0, Math.min(G.reviewListPage || 0, pages - 1));
    const list = $('#review-chapter-list');
    if (!list)
        return;
    const selected = G.reviewSelection;
    const listHTML = rows.slice(G.reviewListPage * size, (G.reviewListPage + 1) * size).map(d => `<button class="review-chapter-choice ${selected?.id === (d.reviewKind === 'saved' ? d.revision_id : d.id) ? 'selected' : ''}" data-action="choose-review-chapter" data-id="${h(d.reviewKind === 'saved' ? d.revision_id : d.id)}" data-kind="${d.reviewKind}"><strong>第 ${d.seq} 章 · ${h(chapterDisplayTitle(d))}</strong><span>${d.reviewKind === 'saved' ? publicationBadge(d, 'chapter') : publicationBadge(d)}${d.reviewKind === 'draft' && d.draft_variant_count > 1 ? `<small>${h(candidateLabel(d))}</small>` : ''}</span><small>${h(volumeName(d.volume_id))} · ${num(d.chars)} 字</small></button>`).join('') || `<div class="review-list-empty">${G.reviewQuery ? '没有匹配的章节。' : G.reviewState === 'saved' ? '还没有已保存正文。' : '当前没有待处理稿件。'}<p>已保存正文可切换筛选查看。</p></div>`;
    if(list._reviewHTML!==listHTML){list.innerHTML=listHTML;list._reviewHTML=listHTML;}
    const count=$('#review-chapter-count'),label=`共 ${rows.length} 项`;
    if(count.textContent!==label)count.textContent=label;
    const pager=$('#review-chapter-pager'),pagerHTML = `${btn('上一页', 'review-page', 'small', `data-direction="-1" ${G.reviewListPage === 0 ? 'disabled' : ''}`)}<span>${G.reviewListPage + 1} / ${pages}</span>${btn('下一页', 'review-page', 'small', `data-direction="1" ${G.reviewListPage >= pages - 1 ? 'disabled' : ''}`)}`;
    if(pager._reviewHTML!==pagerHTML){pager.innerHTML=pagerHTML;pager._reviewHTML=pagerHTML;}
}
function reviewIsSaved(d) {
    if (!d)
        return false;
    const current = G.snap.drafts.find(x => x.id === d.id);
    return G.reviewKind === 'saved' && G.reviewSelection?.kind === 'saved' && G.reviewSelection.id === d.revision_id || d.status === 'accepted' ||
        !(d.has_review_session || current?.has_review_session || d.is_processing) && (current?.has_unpublished_changes === false || !current && S().chapters.some(c => c.id === d.chapter_id));
}
function renderReviewContent() {
    const d = G.reviewDraft, r = d?.review, content = $('#review-content');
    if (!content)
        return;
    G.reviewContentKey=reviewContentKey();
    if (!d) {
        const clear = !reviewEntries().length && (!G.reviewState || G.reviewState === 'pending') && !G.reviewQuery;
        const syncing=G.reviewSyncState==='loading', failed=G.reviewSyncState==='error';
        content.innerHTML = `<section class="card card-pad review-quiet"><span class="writing-orb">${icon(clear&&!syncing&&!failed ? 'check' : 'review', 22)}</span><h2>${syncing?'正在读取审核记录':failed?'暂时无法同步审核记录':clear ? '当前没有待处理稿件' : '选择需要查看的章节'}</h2><p>${syncing?'正在读取后台写作和审核保存的最新结果。':failed?'可点击“刷新审核记录”重试，已有稿件和审核意见仍保存在本地。':clear ? '已保存正文不会重复列入审核待办。' : '可按章号、标题、所属卷和状态查找。已保存正文已从待处理列表移出。'}</p></section>`;
        return;
    }
    if (reviewIsSaved(d)) {
        const formal = S().chapters.find(c => c.id === d.chapter_id || c.revision_id === d.revision_id), rid = formal?.revision_id || d.revision_id;
        const pending = G.snap.drafts.filter(item => item.chapter_id === formal?.id && reviewPendingDraft(item));
        const current = formal?.revision_id === rid;
        content.innerHTML = `<section class="card card-pad review-quiet">${publicationBadge(d, 'chapter')}<h2 class="mt">第 ${formal?.seq || d.seq} 章 · ${h(chapterDisplayTitle(d))}</h2><p>${d.rewrite_proposals?.length ? '候选修订待你确认。' : '正文已保存。'}可重新审核本章，或填写要求让 AI 修改。修改结果由你决定何时保存。${h(savedReviewLabel(d))}</p>${rid ? `<div class="row wrap mt">${current ? btn('重新审核', 'review-saved-chapter', 'primary', `data-id="${h(rid)}"`) + btn('AI 修改', 'modify-saved-chapter', '', `data-id="${h(rid)}"`) : ''}${btn('查看已保存正文', 'view-saved-chapter', '', `data-id="${h(rid)}"`)}</div>` : ''}${pending.length ? `<div class="mt"><p class="source-line">本章另有 ${pending.length} 份未保存的审校或修订，可以继续处理：</p><div class="row wrap mt8">${pending.map(item => btn('继续审校修订稿' + (pending.length > 1 ? ' · ' + candidateLabel(item) : ''), 'open-review-report', '', `data-id="${h(item.id)}"`)).join('')}</div></div>` : ''}</section>${rewriteProposalsHTML(d)}`;
        return;
    }
    const state = chapterPublicationState(d);
    content.innerHTML = `<section class="card card-pad mb"><div class="spread wrap"><h2>第 ${d.seq} 章 · ${h(chapterDisplayTitle(d))}</h2>${publicationBadge(d)}</div>${d.draft_variant_count > 1 ? `<p class="source-line mt8">${h(candidateLabel(d))}</p>` : ''}<p class="mt">${h(state.detail)}</p><p class="source-line mt8">${num(wordStatus(d).count)} / ${num(wordTarget(d))} 字</p><div class="progress mt"><span style="width:${wordStatus(d).percent}%"></span></div><div class="row wrap mt">${state.key === 'candidate' ? btn('作为本章修订', 'revise-candidate', 'primary', `data-id="${h(d.id)}"`) : `${btn('审核', 'review-selected', '', state.busy ? 'disabled' : '')}${btn('AI 修改', 'rewrite-reviewed', '', state.busy ? 'disabled' : '')}${editHistoryButton(d)}${btn('保存正文', 'publish-reviewed', 'primary', state.busy ? 'disabled' : '')}`}${btn('打开草稿', 'open-draft', '', `data-id="${h(d.id)}"`)}</div></section>`;
    if (d.paused_task && !state.busy) {
        const task = d.paused_task;
        content.innerHTML += `<section class="card card-pad mb">${notice('写作任务已暂停：' + h(task.error.message), 'orange')}<div class="row wrap mt8">${btn('调整次数并恢复任务', 'writer-control-run', 'primary', `data-id="${h(task.run_id)}" data-control="resume"`)}</div></section>`;
    }
    content.innerHTML += rewriteProposalsHTML(d);
    if (!r || state.key === 'saved-copy' || state.busy)return;
    if(r.model_requirements_current===false)content.innerHTML+=notice('以下为恢复的旧审核意见；当前新增要求尚未核对。','orange');
    content.innerHTML+=editorialLayerCards(r);
    content.innerHTML += `<section class="card card-pad review-report-summary"><div class="spread wrap"><h3>最近审核结果</h3><span class="source-line">${r.created_at?fmtTime(r.created_at):''} · ${(r.issues||[]).length} 条意见</span></div>${r.model_summary?`<p class="mt8">${h(r.model_summary)}</p>`:''}</section>`;
    if(r.model_checked&&!r.model_layers)content.innerHTML+='<p class="source-line mb">此为旧版综合审核；下一次模型审核将分别给出三层结论。</p>';
    content.innerHTML += `<div class="tabs">${[['all', '全部待处理意见'], ...Object.entries(SEVERITY)].map(([k, t]) => `<button class="tab ${G.reviewFilter === k ? 'active' : ''}" data-action="review-filter" data-id="${k}">${t}</button>`).join('')}</div>`+editorialIssuesHTML(r);
}
async function chooseReviewChapter(id, kind, preserveFilter=false) {
    const owner = scope(), ticket = G.reviewRequest = (G.reviewRequest || 0) + 1;
    G.reviewSelection = { id, kind };
    renderReviewList();
    const d = await api(kind === 'saved' ? 'revision' : 'draft', null, { ...owner, id });
    if (!sameScope(owner) || G.page !== 'review' || G.reviewRequest !== ticket)
        return;
    G.reviewDraft = d;
    G.reviewKind = kind;
    if(!preserveFilter){G.reviewFilter = 'all';G.reviewLayerFilter='all';}
    if (d.status === 'accepted' || d.has_unpublished_changes === false) {
        await refresh();
        if (!sameScope(owner) || G.page !== 'review' || G.reviewRequest !== ticket)
            return;
        renderReviewList();
    }
    renderReviewContent();
}
async function viewSavedChapter(id) {
    const chapter = S().chapters.find(c => c.id === id || c.revision_id === id);
    return loadEditor(chapter?.revision_id || id, 'revision');
}
async function reviseCandidate(id) {
    const owner = scope();
    await saveEditor();
    const d = await api('draft', null, { ...owner, id });
    if (!sameScope(owner))
        return;
    openModal('作为本章修订', `<p>保留这份候选稿的内容，将它作为第 ${d.seq} 章的修订稿。点击“保存正文”后更新正式正文。</p><p class="source-line mt8">${h(chapterDisplayTitle(d))} · ${num(chars(d.text))} 字</p>`, async () => {
        const updated = await api('draft/revise-candidate', { id, version: d.version, expected_head: head() });
        if (!sameScope(owner))
            return;
        G.reviewDraft = updated;
        G.reviewKind = 'draft';
        G.reviewSelection = { id, kind: 'draft' };
        await refresh();
        if (G.page === 'review')
            renderShell();
        else
            await loadEditor(id, 'draft');
        toast('已作为本章修订，点击“保存正文”后更新正式正文。');
    }, '作为修订稿');
}
function updatePublicationUI() {
    const d = G.editor;
    if (!d || G.page !== 'writer')
        return;
    const summary = G.snap.drafts.find(x => x.id === d.id);
    if (summary)
        for (const key of ['seq', 'chapter_group_id', 'draft_variant_index', 'draft_variant_count', 'formal_chapter_id', 'has_unpublished_changes', 'saved_revision_id', 'is_processing', 'processing_phase'])
            if (key in summary)
                d[key] = summary[key];
    const state = chapterPublicationState(d, G.editorKind, G.dirty), panel = $('#chapter-publication');
    if (panel)
        panel.innerHTML = publicationPanelHTML(d, G.editorKind, G.dirty);
    const publishing=G.publishing?.id===d.id;
    const title = $('#chapter-title'), body = $('#chapter-body'), editable = G.editorKind === 'draft' && !state.busy && !publishing && d.status !== 'accepted';
    if (title)
        title.readOnly = !editable;
    if (body)
        body.readOnly = !editable;
    for (const action of ['rewrite-current', 'repair-current', 'review-current', 'accept-draft'])
        for (const b of $$(`[data-action="${action}"]`))
            b.disabled = state.busy || publishing || state.key === 'candidate';
    if ($('#save-status') && G.editorKind === 'draft' && !G.saving)
        $('#save-status').textContent = publishing?'正在保存正文…':draftStorageLabel(d, G.dirty);
}
function prosePolicyLabel(policy,dirty=false) {
    return dirty?'待保存':!policy.enabled?'已关闭':!policy.prompt?.trim()?'空白 · 不追加规则':policy.using_default?'默认 · 已启用':'已启用';
}
const AUTHOR_PROMPTS={
    prose:{title:'去 AI 味提示词',help:'完整的创作规范，贯穿构思、规划、写作与修改；审核对照同一套当前要求。覆盖具体人物与因果、核心场景、自然表达、对白、心理情感、阅读缓冲、视角及读者体验，与下方语言和人物情感提示词共同使用。',placeholder:'填写具体的创作方法、叙述取向与希望避免的机械写法。',saved:'已保存，后续创作与审核将使用当前要求。',rows:18},
    language:{title:'语言提示词',help:'贯穿构思、规划、写作、修改与审核。设置自然白话、词语搭配、句式、代词、对白、视角和阅读停留等语言要求；审核检查正文是否符合。',placeholder:'填写希望全过程遵循的语言规范。',saved:'已保存，后续构思、规划、写作、修改与审核将使用当前语言要求。',rows:16},
    planning:{title:'规划提示词',help:'用于一键规划、全书、卷、章段与章节规划，以及单章和批量写作前的自动规划。安排故事容量、人物成长、题材体验、伏笔和节奏；语言、去 AI 味和人物情感要求同时参与。',placeholder:'填写整体结构、各卷故事、主角发展、人物登场、伏笔与节奏要求。',saved:'已保存，将用于后续规划任务与新章节的自动规划。',rows:10},
    emotion:{title:'人物情感描写提示词',help:'贯穿构思、规划、写作、修改与审核。建立人物期待、判断、选择、关系和后果；审核对照同一要求，区分表达不足与结构问题。',placeholder:'填写人物在乎什么、心理过程、关系变化与情绪节奏的要求。',saved:'已保存，后续创作与审核将使用当前人物情感要求。',rows:16},
    review:{title:'审核提示词',help:'仅用于审核：对照当前语言、去 AI 味、人物情感及作者要求，先查语言，再查人物场景与事实衔接，规定问题证据、分级和反馈方式。此项不发送给规划任务。',placeholder:'填写检查重点、判断依据和反馈要求。',saved:'已保存，将用于后续审核；原报告保留，可重新审核生成新报告。',rows:14},
    memory:{title:'记忆提示词',help:'用于写作、整章修改和审核返回后的摘要与状态整理。保留影响后文的事实、成长、人物认知、关系和伏笔；随原有模型响应生成，沿用当前记忆容量。',placeholder:'填写摘要取舍、状态变化、人物认知与伏笔记录要求。',saved:'已保存，将用于后续正文生成、修订和审核中的记忆整理。',rows:12},
    revision:{title:'修改提示词',help:'仅用于 AI 修改与重写：对照选中的问题及作者要求修正正文，核对是否解决问题、是否引入新矛盾，并遵守已授权的修改范围。',placeholder:'填写按问题修改、保留内容与修改后自查的要求。',saved:'已保存，将用于后续 AI 修改、定点修正与重写。',rows:12}
};
function proseSettingsCardHTML() { return authorPromptSettingsCardHTML('prose'); }
function planningSettingsCardHTML() { return authorPromptSettingsCardHTML('planning'); }
function emotionSettingsCardHTML() { return authorPromptSettingsCardHTML('emotion'); }
function authorPromptSettingsCardHTML(kind) {
    const config=AUTHOR_PROMPTS[kind],policy=G.snap[kind+'_policy'];
    if(!policy)return `<section class="card settings-card"><h2>${config.title}</h2><p>重启应用后可编辑本项提示词。正在执行的任务可先继续完成。</p></section>`;
    const buffer=G['authorPrompt_'+kind+'Draft'],draft=buffer&&sameScope(buffer)?buffer:policy,dirty=draft.prompt!==policy.prompt||draft.enabled!==policy.enabled;
    return `<section class="card settings-card prose-settings"><div class="spread"><h2>${config.title}</h2><span class="tag ${dirty?'orange':''}" id="${kind}-policy-badge">${prosePolicyLabel(policy,dirty)}</span></div><p id="${kind}-policy-help">${config.help}</p><form id="${kind}-policy-form"><label class="checkbox-row"><input type="checkbox" id="${kind}-enabled" name="enabled" ${draft.enabled?'checked':''}>启用本项提示词</label><label class="prose-prompt-label" for="${kind}-prompt">完整提示词</label><p class="source-line" id="${kind}-prompt-count">${num(Array.from(draft.prompt||'').length)} 字符 · 可在文本框内滚动阅读全部内容</p><textarea class="field prose-prompt" id="${kind}-prompt" name="prompt" rows="${config.rows}" spellcheck="false" aria-describedby="${kind}-policy-help ${kind}-prompt-count" placeholder="${config.placeholder}">${h(draft.prompt)}</textarea><div class="row wrap mt">${btn('恢复默认','reset-'+kind+'-prompt')}<button class="btn primary" id="${kind}-policy-save" type="submit">保存提示词</button></div><p id="${kind}-policy-status" class="prose-policy-status ${dirty?'unsaved':''}" role="status" aria-live="polite">${dirty?'尚未保存，模型仍使用上次保存的版本。':kind==='planning'?'保存后用于新发起的规划任务和后续新章节的自动规划。':'修改后点击保存，用于接下来的模型调用。'}</p></form></section>`;
}
function markProsePromptDirty() { markAuthorPromptDirty('prose'); }
function markAuthorPromptDirty(kind) {
    if(G.page!=='settings'||!$('#'+kind+'-prompt'))return;
    const epochKey='authorPrompt_'+kind+'EditEpoch',draftKey='authorPrompt_'+kind+'Draft';
    G[epochKey]=(G[epochKey]||0)+1;
    G[draftKey]={...scope(),prompt:$('#'+kind+'-prompt').value,enabled:$('#'+kind+'-enabled').checked};
    const count=$('#'+kind+'-prompt-count');if(count)count.textContent=num(Array.from(G[draftKey].prompt).length)+' 字符 · 可在文本框内滚动阅读全部内容';
    const policy=G.snap[kind+'_policy']||{},dirty=G[draftKey].prompt!==policy.prompt||G[draftKey].enabled!==policy.enabled;
    const status=$('#'+kind+'-policy-status');
    if(status){status.textContent=dirty?'尚未保存，模型仍使用上次保存的版本。':'当前内容与已保存版本一致。';status.className='prose-policy-status'+(dirty?' unsaved':'');}
    const badge=$('#'+kind+'-policy-badge');if(badge){badge.textContent=prosePolicyLabel(policy,dirty);badge.className='tag'+(dirty?' orange':'');}
}
function resetProsePrompt() { resetAuthorPrompt('prose'); }
function resetAuthorPrompt(kind) {
    if(G.page!=='settings'||!G.snap[kind+'_policy'])throw new Error('请刷新设置页，读取默认提示词。');
    $('#'+kind+'-prompt').value=G.snap[kind+'_policy'].default_prompt;
    $('#'+kind+'-enabled').checked=true;
    markAuthorPromptDirty(kind);
    $('#'+kind+'-policy-status').textContent='已填入默认提示词，点击保存后生效。';
}
async function saveProsePrompt(form) { return saveAuthorPrompt('prose',form); }
async function saveAuthorPrompt(kind,form) {
    const epochKey='authorPrompt_'+kind+'EditEpoch',draftKey='authorPrompt_'+kind+'Draft',policyKey=kind+'_policy';
    const owner=scope(),base=head(),epoch=G[epochKey]||0,values=new FormData(form),data={prompt:String(values.get('prompt')??''),enabled:values.has('enabled')};
    const button=$('#'+kind+'-policy-save'),status=$('#'+kind+'-policy-status');
    if(button)button.disabled=true;
    if(status){status.textContent='正在保存提示词…';status.className='prose-policy-status';}
    try {
        await api('mutate',{...owner,op:policyKey,data,expected_head:base});
        if(!sameScope(owner))return;
        await refresh();if(!sameScope(owner))return;
        const edited=(G[epochKey]||0)!==epoch&&G[draftKey]&&sameScope(G[draftKey])&&(G[draftKey].prompt!==data.prompt||G[draftKey].enabled!==data.enabled);
        if(!edited)G[draftKey]=null;
        if(G.page==='settings') {
            const current=$('#'+kind+'-policy-status');
            if(current){current.textContent=edited?'刚才提交的内容已保存；当前还有未保存的修改。':!data.enabled?'已保存，'+AUTHOR_PROMPTS[kind].title+'已关闭。':!data.prompt.trim()?'已保存，当前为空白，不追加本项规范。':AUTHOR_PROMPTS[kind].saved;current.className='prose-policy-status'+(edited?' unsaved':'');}
            const badge=$('#'+kind+'-policy-badge');if(badge){badge.textContent=prosePolicyLabel(G.snap[policyKey],edited);badge.className='tag'+(edited?' orange':'');}
        }
    } catch(error) {
        if(sameScope(owner)&&G.page==='settings') {
            const current=$('#'+kind+'-policy-status');if(current){current.textContent=error.message;current.className='prose-policy-status error';}
        }
    } finally {
        if(button?.isConnected)button.disabled=false;
    }
}
function reviewRecordKey(d) {
    return JSON.stringify([d?.id,d?.revision_id,d?.version,d?.review?.id,d?.review?.created_at,d?.is_processing,d?.processing_phase,d?.paused_task,d?.has_unpublished_changes,d?.has_review_session,d?.saved_revision_id,d?.rewrite_proposals]);
}
function reviewContentKey() {
    const d=G.reviewDraft;
    return JSON.stringify([G.project,G.branch,head(),S()?.plan_version,S()?.style_version,reviewRecordKey(d),d?.status,d?.seq,d?.title,G.reviewKind,G.reviewFilter,G.reviewLayerFilter,G.reviewState,G.reviewQuery,G.reviewVolume,d?null:G.reviewSyncState]);
}
function setReviewSyncStatus(message,error=false) {
    const node=$('#review-sync-status');if(!node)return;
    const className='review-sync-status'+(error?' error':'');
    if(node.textContent!==message)node.textContent=message;
    if(node.className!==className)node.className=className;
}
function reviewSyncMessage() {
    const pending=G.snap.drafts.filter(reviewPendingDraft),reports=pending.filter(d=>d.review);
    return `已同步 · ${pending.length} 份待处理稿件，${reports.length} 份已有审核意见 · 自动更新`;
}
async function updateReviewCenter(ticket=G.reviewSyncTicket,owner=scope(),manual=false) {
    const active=()=>G.page==='review'&&sameScope(owner)&&G.reviewSyncTicket===ticket;
    if(!active())return;
    clearTimeout(pollTimer);
    const request=G.reviewSyncRequest=(G.reviewSyncRequest||0)+1,selection=G.reviewRequest||0;
    const current=()=>active()&&G.reviewSyncRequest===request;
    if(manual)G.reviewSyncState='loading';
    if(G.reviewSyncState==='loading')setReviewSyncStatus('正在同步审核记录…');
    try {
        if(!await refresh()||!current())return;
        G.reviewSyncState='ready';
        renderReviewList();
        setReviewSyncStatus(reviewSyncMessage());
        // A selection made while the snapshot was loading owns the detail pane.
        if((G.reviewRequest||0)!==selection)return;
        const rows=reviewEntries(),selected=G.reviewSelection||(G.reviewDraft?{id:G.reviewKind==='saved'?G.reviewDraft.revision_id:G.reviewDraft.id,kind:G.reviewKind||'draft'}:null);
        let row=rows.find(d=>(d.reviewKind==='saved'?d.revision_id:d.id)===selected?.id&&d.reviewKind===selected?.kind);
        if(!row)row=[...rows].sort((a,b)=>Number(!!b.review)-Number(!!a.review)||String(b.updated_at||'').localeCompare(String(a.updated_at||''))||a.seq-b.seq)[0];
        if(!row){
            G.reviewDraft=null;G.reviewSelection=null;
            if(G.reviewContentKey!==reviewContentKey())renderReviewContent();
        }else {
            const id=row.reviewKind==='saved'?row.revision_id:row.id,unchanged=G.reviewDraft&&G.reviewKind===row.reviewKind&&reviewRecordKey(G.reviewDraft)===reviewRecordKey(row);
            if(!unchanged)await chooseReviewChapter(id,row.reviewKind,G.reviewDraft?.id===row.id);
            else if(G.reviewContentKey!==reviewContentKey())renderReviewContent();
        }
        if(!current())return;
        setReviewSyncStatus(reviewSyncMessage());
    }catch(error){
        if(!current())return;
        G.reviewSyncState='error';
        setReviewSyncStatus('审核记录暂未同步：'+error.message,true);
        if(!G.reviewDraft)renderReviewContent();
    }finally {
        if(current())pollTimer=setTimeout(()=>updateReviewCenter(ticket,owner),2000);
    }
}
async function openReviewReport(id) {
    const owner=scope(),navigation=G.navigationRequest||0,ticket=G.reviewOpenRequest=(G.reviewOpenRequest||0)+1;
    await saveEditor();
    if(!sameScope(owner)||G.reviewOpenRequest!==ticket||(G.navigationRequest||0)!==navigation)return;
    const draft=await api('draft',null,{...owner,id});
    if(!sameScope(owner)||G.reviewOpenRequest!==ticket||(G.navigationRequest||0)!==navigation)return;
    G.reviewDraft=draft;G.reviewKind='draft';G.reviewSelection={id,kind:'draft'};
    G.reviewQuery='';G.reviewVolume='';G.reviewState=reviewPendingDraft(draft)?'pending':'all';G.reviewFilter='all';G.reviewListPage=0;
    return navigate('review');
}

const EDITORIAL_LAYERS=[['language','语言表达'],['narrative','人物与场景'],['continuity','事实与衔接']];
function editorialLayer(issue){return ['language','style','repetition'].includes(issue.category)?'language':['character','structure','narrative'].includes(issue.category)?'narrative':'continuity';}
function editorialLayers(report){
    return EDITORIAL_LAYERS.map(([id,label],index)=>{
        const rows=(report.issues||[]).filter(i=>editorialLayer(i)===id&&i.resolution==='open'),saved=report.layers?.find(l=>l.id===id);
        return {id,label,priority:index+1,checked:!!saved?.checked,passed:saved?.passed??null,summary:saved?.summary||'本报告未单列本层模型结论。',issue_count:rows.length,must_fix_count:rows.filter(i=>i.severity==='must_fix').length,review_count:rows.filter(i=>i.severity==='review').length,optional_count:rows.filter(i=>i.severity==='optional').length};
    });
}
function editorialLayerCards(report){
    return `<div class="editorial-layers" aria-label="分层审核结果">${editorialLayers(report).map(l=>`<button type="button" class="card editorial-layer ${l.id==='language'?'language-first':''} ${G.reviewLayerFilter===l.id?'selected':''}" data-action="review-layer-filter" data-id="${l.id}" aria-pressed="${G.reviewLayerFilter===l.id}"><span class="spread"><strong>${l.priority}. ${l.label}</strong>${l.id==='language'?tag('第一优先'):''}</span><span class="editorial-result ${l.must_fix_count?'needs-fix':''}">${l.must_fix_count?'有 '+l.must_fix_count+' 处必改':!l.checked?'未单列结论':l.passed?'通过':'需修改'}</span><span class="editorial-summary">${h(l.summary)}</span><small>${l.review_count} 项待复核 · ${l.optional_count} 项可选建议</small></button>`).join('')}</div>`;
}
function editorialIssuesHTML(report){
    const selected=G.reviewLayerFilter||'all',rows=(report.issues||[]).filter(i=>i.resolution==='open'&&(G.reviewFilter==='all'||i.severity===G.reviewFilter));
    const tabs=`<div class="tabs editorial-tabs">${[['all','全部层次'],...EDITORIAL_LAYERS].map(([id,label])=>`<button class="tab ${selected===id?'active':''}" data-action="review-layer-filter" data-id="${id}">${label}</button>`).join('')}</div>`;
    const groups=EDITORIAL_LAYERS.filter(([id])=>selected==='all'||selected===id).map(([id,label])=>{
        const issues=rows.filter(i=>editorialLayer(i)===id);
        return `<section class="editorial-issue-group"><div class="spread editorial-group-title"><h3>${label}${id==='language'?' · 优先处理':''}</h3><span class="source-line">${issues.length} 条</span></div>${issues.map(issueHTML).join('')||'<p class="editorial-empty">本层当前分类没有待处理意见。</p>'}</section>`;
    }).join('');
    return `${rows.length?`<div class="row wrap mb">${btn('按审核意见修改','repair-reviewed','primary')}<span class="source-line">选择问题并补充要求，修改后自行决定是否再审核</span></div>`:''}`+tabs+groups;
}
function languageRuleHTML(rule){
    const title=String(rule.description||'').split('\n').find(line=>line.trim())?.replace(/^#+\s*/,'')||'语言规则';
    return `<div class="rule-item"><div class="spread">${tag(rule.scope,'gray')}${btn('编辑','edit-style','small ghost',`data-id="${h(rule.id)}"`)}</div><h3>${h(title)}</h3><p>${SEVERITY[rule.priority]}${rule.exceptions?' · '+h(rule.exceptions):''}</p><details><summary>查看完整审核标准</summary><div class="rule-description">${h(rule.description)}</div>${rule.term?`<p><strong>精确词项：</strong>${h(rule.term)}</p>`:''}</details></div>`;
}

function rewriteProposalsHTML(d) {
    const rows=d?.rewrite_proposals||[];
    if(!rows.length)return '';
    return `<section class="card card-pad rewrite-proposals mb"><h3>本章候选修订</h3><p class="source-line mt8">原稿已保留。对照两稿后，再决定是否采用。</p>${rows.map(p=>`<div class="spread wrap mt"><div><strong>${h(p.title)}</strong><p class="source-line">${fmtTime(p.created_at)} · ${num(p.chars)} 字 · ${p.processing?'正在审校':p.passed?'候选审核通过':p.reviewed?'候选有审核意见':'候选尚未完成审核'}</p></div>${btn('对照两稿','view-rewrite-proposal','small',`data-id="${h(p.id)}"`)}</div>`).join('')}</section>`;
}
function savedReviewLabel(d) {
    const status=d?.save_info?.review_status;
    return status?'保存时审核状态：'+({passed:'已通过',issues:'有审核意见',not_reviewed:'未审核',stale:'报告对应旧版本'}[status]||'未记录')+'。':'';
}
function rewriteComparisonText(text, other) {
    const known=new Set(String(other||'').split(/\n+/).filter(Boolean));
    return String(text||'').split(/\n+/).filter(Boolean).map(p=>`<p class="${known.has(p)?'':'changed'}">${h(p)}</p>`).join('');
}
async function viewRewriteProposal(id) {
    const owner=scope(), navigation=G.navigationRequest||0, ticket=G.proposalRequest=(G.proposalRequest||0)+1;
    await saveEditor();
    if(!sameScope(owner))return;
    const data=await api('rewrite-proposal',null,{...owner,id});
    if(!sameScope(owner)||(G.navigationRequest||0)!==navigation||G.proposalRequest!==ticket)return;
    const p=data.proposal,d=data.source,r=p.review;
    const review=r?`<details class="mt"><summary>候选修订审核意见 · ${(r.issues||[]).length} 条</summary><p class="mt8">${h(r.model_summary||'本地检查已完成。')}</p>${(r.issues||[]).map(i=>`<div class="mt8"><strong>${h(SEVERITY[i.severity]||i.severity)}</strong> ${h(i.explanation)}${issueQuote(i)?`<blockquote>${h(issueQuote(i))}</blockquote>`:''}</div>`).join('')}</details>`:'<p class="source-line mt8">这份候选尚未完成审核，采用后可单独审核或保存正文。</p>';
    const checks=p.model_review?.repair_checks||[],targets=p.repair_targets||[];
    const checklist=targets.length?`<section class="card card-pad mt"><h3>原审核问题 · 已解决 ${checks.filter(c=>c.resolved).length} / ${targets.length}</h3>${targets.map(i=>{const c=checks.find(c=>c.issue_id===i.issue_id);return `<article class="planning-unit">${tag(c?.resolved?'已解决':c?'仍需修改':'待复核',c?.resolved?'':'orange')}<p>${h(i.explanation)}</p>${issueQuote(i)?`<blockquote>原句：${h(issueQuote(i))}</blockquote>`:''}${c?`<p>${h(c.explanation)}</p>${c.quote?`<blockquote>当前：${h(c.quote)}</blockquote>`:''}`:''}</article>`;}).join('')}</section>`:'';
    const edits=(p.repair_history||[]).length?`<details class="mt"><summary>逐处查看修改记录 · ${p.repair_history.length} 轮</summary>${p.repair_history.map((round,i)=>`<h4 class="mt">第 ${i+1} 轮</h4>${round.edits.map(edit=>`<article class="planning-unit"><p>${h(edit.explanation||'按审核意见修改')}</p><div class="revision-comparison"><blockquote>${h(edit.before)}</blockquote><blockquote>${h(edit.after||'已删除')}</blockquote></div></article>`).join('')}`).join('')}</details>`:'';
    const controls=data.can_apply&&repairIssues(p).length?btn('继续修改未解决问题','repair-proposal','primary',`data-id="${h(id)}"`):'';
    const body=`<p>第 ${d.seq} 章的两份版本。采用后更新编辑稿，之后可继续编辑或保存为正文。</p>${data.reason?notice(h(data.reason),'orange'):''}<div class="row wrap mt">${controls}</div>${checklist}${edits}<p class="source-line mt8">与另一稿不同的段落以浅色标出。</p><div class="revision-comparison mt"><section class="revision-version"><h3>当前原稿 · ${num(chars(d.text))} 字</h3><h4>${h(d.title)}</h4><div class="revision-prose">${rewriteComparisonText(d.text,p.text)}</div></section><section class="revision-version"><h3>候选修订 · ${num(chars(p.text))} 字</h3><h4>${h(p.title)}</h4><div class="revision-prose">${rewriteComparisonText(p.text,d.text)}</div></section></div>${review}${p.status==='rewrite_proposal'&&!data.processing?`<div class="row wrap mt">${btn('保留原稿，收起此修订','discard-rewrite-proposal','',`data-id="${h(id)}" data-version="${p.version}"`)}${!data.can_apply?btn('从当前原稿生成新候选','new-rewrite-candidate','small'):''}</div>`:''}`;
    openModal('本章修订对照',body,data.can_apply?async()=>{
        if(!sameScope(owner))return;
        await saveEditor();
        if(!sameScope(owner))return;
        const updated=await api('rewrite-proposal/apply',{id,proposal_version:p.version,source_version:d.version,expected_head:head()},owner);
        if(!sameScope(owner))return;
        await showProposalResolution(updated);
        toast('修订已写入编辑稿，原稿已保留在修改历史中。');
    }:null,data.can_apply?'采用此修订':null,true);
}
async function showProposalResolution(draft) {
    if(G.editor?.id===draft.id){G.editor=draft;G.editorKind='draft';}
    if(G.reviewDraft?.id===draft.id)G.reviewDraft=draft;
    await refresh();
    renderShell();
}
async function discardRewriteProposal(id,version) {
    const owner=scope();
    const updated=await api('rewrite-proposal/discard',{id,proposal_version:version},owner);
    if(!sameScope(owner))return;
    $('#modal').close();
    // Discard never changes the editor text; keep any unsaved typing intact.
    if(!G.dirty&&!G.saving)await showProposalResolution(updated);
    else {await refresh();if(G.page==='review')renderReviewContent();}
    toast('已保留原稿。');
}

function orderedChapterPlans(volumeId) {
    return S().plans.map((p,i)=>({...p,_order:p.order??i+1})).filter(p=>p.volume_id===volumeId).sort((a,b)=>a._order-b._order);
}
function planningText(label,value) {
    return `<div class="planning-point"><span class="source-line">${h(label)}</span><p>${h(value||'待补充')}</p></div>`;
}
function chapterPacingHTML(plan) {
    if (!plan?.pacing) return '';
    const receipt=plan.preparation?.reference_status;
    return `<details class="mt" open><summary>本章张弛安排 · ${h(plan.tension_curve||'')}</summary><div class="planning-points">${[['节奏职责','pacing'],['缓冲与余波','release'],['本章兑现','payoff'],['前后章衔接','next_rhythm']].map(([label,key])=>planningText(label,plan[key])).join('')}</div>${receipt?`<p class="source-line">规划时已读取 ${receipt.chapters} 章正文、${receipt.facts} 条自动记忆 · ${num(receipt.text_chars)} 字正文</p>`:''}</details>`;
}
function plannerEntries() {
    if(G.snap.chapter_planning)return G.snap.chapter_planning;
    const entries=S().chapters.map(c=>({key:'chapter:'+c.id,chapter_id:c.id,seq:c.seq,title:c.title,volume_id:c.volume_id,status:'saved',revision_id:c.revision_id,
        plan:byId(S().plans,c.plan_id)||{...c,id:c.plan_id||'plan_chapter_'+c.id,chapter_id:c.id,scenes:c.scenes||[]},plan_id:c.plan_id,stored:!!byId(S().plans,c.plan_id),source:'chapter'}));
    for(const d of G.snap.drafts||[]){
        if(d.preferred_draft_id&&d.preferred_draft_id!==d.id)continue;
        const e=entries.find(x=>x.chapter_id===d.chapter_id);
        if(e){e.draft_id=d.id;continue;}
        entries.push({key:'chapter:'+d.chapter_id,chapter_id:d.chapter_id,seq:d.seq,title:d.title,volume_id:d.volume_id,status:'draft',draft_id:d.id,
            plan:byId(S().plans,d.plan_id)||{...d,id:d.plan_id||'plan_chapter_'+d.chapter_id,scenes:d.scenes||[]},plan_id:d.plan_id,stored:!!byId(S().plans,d.plan_id),source:'chapter'});
    }
    for(const p of S().plans)if(!entries.some(e=>e.plan.id===p.id))entries.push({key:'plan:'+p.id,plan_id:p.id,title:p.title,seq:p.preparation?.chapter_seq,volume_id:p.volume_id,plan:p,status:'planned',stored:true,source:'current'});
    return entries.sort((a,b)=>(a.seq||Infinity)-(b.seq||Infinity));
}
function plannerEntryTitle(e) { return (e.seq?(e.estimated_seq?'预计第 ':'第 ')+e.seq+' 章 · ':'待写计划 · ')+chapterDisplayTitle({title:e.title,seq:e.seq})+(e.plan.title&&e.plan.title!==e.title?'（规划：'+e.plan.title+'）':''); }
function plannerChapterWorkspace(volumeId) {
    const entries=plannerEntries().filter(e=>e.volume_id===volumeId),query=(G.planQuery||'').trim().toLowerCase(),number=query.match(/^(?:第\s*)?(\d+)\s*(?:章)?$/u);
    const filtered=entries.filter(e=>(!query||(number?e.seq===Number(number[1]):[e.title,e.plan.goal,e.plan.bridge_from,e.plan.result,e.plan.next_hook].join(' ').toLowerCase().includes(query)))&&(!G.planPendingOnly||!['saved','editing'].includes(e.status)));
    const chosen=filtered.find(e=>e.key===G.plannerChapterKey)||filtered.find(e=>e.status==='draft')||filtered[0];
    G.plannerChapterKey=chosen?.key||null;
    const names={saved:'已保存正文',editing:'正文修订中',draft:'编辑稿',planned:'待写计划'},index=filtered.indexOf(chosen);
    let detail=empty(query?'没有匹配的章节或计划。':'本卷还没有章节计划。',query?'':'edit-plan',query?'':'添加章节计划');
    if(chosen){
        const p=chosen.plan,before=entries[entries.indexOf(chosen)-1],after=entries[entries.indexOf(chosen)+1];
        detail=`<article class="card plan-card" id="selected-chapter-plan"><div class="spread wrap"><h3>${h(plannerEntryTitle(chosen))}</h3>${tag(names[chosen.status],chosen.status==='saved'?'':'gray')}</div><p class="source-line mt8">${h({current:'当前章节规划',history:'已找回本章留存的细纲',chapter:'本章已记录的目标与场景，可继续补充规划'}[chosen.source])} · ${h(characterName(p.pov))} · ${h(storyTimeRange(p.world_start??0,p.world_end??0))}</p><div class="planning-points">${planningText('承接'+(before?'《'+before.title+'》':'本卷开局'),p.bridge_from)}${planningText('本章行动与目标',p.goal)}${planningText('关键转折',p.turning_point)}${planningText('本章结果',p.result)}${planningText('交给'+(after?'《'+after.title+'》':'后续章节'),p.next_hook)}</div>${chapterPacingHTML(p)}<details class="mt" open><summary>${(p.scenes||[]).length} 个场景</summary>${(p.scenes||[]).map((scene,i)=>`<div class="scene-card"><strong>${i+1}. ${h(scene.title)}</strong><p>${h(scene.purpose)} · ${h(scene.setting)}</p></div>`).join('')}</details><div class="row wrap mt">${btn('编辑规划 / 逐项 AI 生成','edit-selected-plan','small primary',`data-id="${h(chosen.key)}"`)}${chosen.stored?planningAIButton('chapter',p.id):''}${chosen.stored?btn('查看 AI 将读取什么','preview-plan-context','small',`data-id="${h(p.id)}"`):''}${chosen.revision_id?btn('打开正文','view-saved-chapter','small',`data-id="${h(chosen.revision_id)}"`):''}${chosen.draft_id?btn('打开编辑稿','open-draft','small',`data-id="${h(chosen.draft_id)}"`):''}${chosen.status==='planned'?btn('按计划生成','generate','small',`data-plan="${h(p.id)}"`):''}</div></article>`;
    }
    return `<div class="spread mb"><h2>章节如何一步步推进</h2><span class="source-line">${entries.length} 项章节与计划</span></div><div class="filter-bar"><input class="field" id="plan-search" placeholder="输入章号、标题或情节搜索" value="${h(G.planQuery||'')}"><label class="checkbox-row"><input type="checkbox" id="plan-pending-only" ${G.planPendingOnly?'checked':''}>只看待写 / 编辑稿</label></div><section class="card card-pad mb"><div class="spread wrap"><label for="planner-chapter-select">选择章节</label><div class="row wrap">${btn('新建未写章节规划','edit-plan','small primary')}${btn('批量新建','add-chapter-plans','small')}</div></div><select class="field mt8" id="planner-chapter-select" ${filtered.length?'':'disabled'}>${filtered.length?filtered.map(e=>`<option value="${h(e.key)}" ${e.key===chosen?.key?'selected':''}>${h(plannerEntryTitle(e))} · ${names[e.status]}</option>`).join(''):'<option>没有匹配的章节</option>'}</select><div class="row wrap mt">${btn('上一章','select-planning-chapter','small',`data-id="${h(filtered[index-1]?.key||'')}" ${index<=0?'disabled':''}`)}${btn('下一章','select-planning-chapter','small',`data-id="${h(filtered[index+1]?.key||'')}" ${index+1>=filtered.length?'disabled':''}`)}<span class="source-line">${filtered.length?index+1:0} / ${filtered.length}</span></div></section>${detail}`;
}
function chapterSegmentsHTML(volume,units,chapters) {
    const total=volume.chapter_count_estimate||Math.max(chapters.length,Math.ceil(volume.target_chars/Math.max(1,S().contract.chapter_target||2600)));
    let end=0,gaps=false;
    for(const u of units){if(u.range_scope!=='volume'||u.chapter_start!==end+1||u.chapter_end<u.chapter_start){gaps=true;continue;}end=u.chapter_end;}
    const complete=units.length&&!gaps&&end===total;
    return `<section class="card card-pad mb chapter-segments"><div class="spread wrap"><div><h2>本卷章段安排</h2><p class="source-line mt8">剧情单元 · 预计 ${num(total)} 章 · 已保存 ${num(chapters.length)} 章</p></div><div class="row wrap">${btn('AI 安排章段','story-segments','primary',`data-id="${h(volume.id)}"`)}${btn('添加章段','edit-unit')}</div></div><p class="subtle mt8">按一段连续章节安排主要故事、关键转折、阶段结果与张弛，逐章细纲在写作前生成。以下章号均为本卷内章号。</p>${complete?'':`<p class="notice mt">${units.length?'现有剧情单元尚未覆盖本卷的预计章数，可以补充范围或用 AI 生成章段预览。':'先安排本卷各阶段的故事与篇幅，再逐章写作。'}</p>`}<div class="chapter-segment-list">${units.map(u=>{
        const ranged=u.range_scope==='volume'&&u.chapter_start>0&&u.chapter_end>=u.chapter_start;
        const written=ranged?Math.max(0,Math.min(chapters.length,u.chapter_end)-u.chapter_start+1):chapters.filter(c=>c.unit_id===u.id).length;
        return `<article class="chapter-segment"><div class="spread wrap"><div><span class="source-line">${ranged?'本卷第 '+num(u.chapter_start)+'—'+num(u.chapter_end)+' 章':h(u.chapter_range||'章节范围待安排')} · 已保存 ${num(written)} 章</span><h3 class="mt8">${h(u.title||'未命名章段')}</h3></div><div class="row wrap">${tag(u.status||'候选','gray')}${btn('编辑章段','edit-unit','small',`data-id="${h(u.id)}"`)}</div></div><div class="planning-points">${planningText('主要故事与人物目标',u.goal)}${planningText('关键转折',u.turning_point)}${planningText('阶段结果',u.end_state)}${planningText('张弛与余波',u.pacing)}</div><details class="mt"><summary>成长、伏笔与前后承接</summary><div class="planning-points">${planningText('起因与动机',u.causal_reason)}${planningText('开始时的局面',u.start_state)}${planningText('成长与新行动条件',u.growth_plan)}${planningText('时期与时间跨度',u.time_span)}${planningText('阶段完成条件',u.completion_criteria)}${planningText('引向下段',u.handoff)}</div>${planningAIButton('unit',u.id)}</details></article>`;
    }).join('')}</div></section>`;
}
function renderPlanner(el) {
    const s=S(),vol=currentVolume();G.volume=vol.id;
    const volumes=[...s.volumes].sort((a,b)=>a.seq-b.seq),index=volumes.findIndex(v=>v.id===vol.id),previous=volumes[index-1],next=volumes[index+1];
    const plans=orderedChapterPlans(vol.id),units=s.units.filter(u=>u.volume_id===vol.id).sort((a,b)=>(a.seq||0)-(b.seq||0)),events=s.milestones.filter(m=>m.volume_id===vol.id);
    const chapters=s.chapters.filter(c=>c.volume_id===vol.id),done=chapters.reduce((n,c)=>n+c.chars,0);
    el.innerHTML=pageHeading(planningAIButton('all')+btn('全书规划','edit-book-plan')+btn('添加卷','edit-volume')+btn('批量添加章计划','add-chapter-plans')+btn('写完本卷','generate-volume','',`data-volume="${h(vol.id)}"`)+btn('新建未写章节规划','edit-plan','primary'))+
      `<section class="card card-pad mb"><div class="spread"><h2>全书走向</h2><div class="row wrap">${planningAIButton('book')}${btn('编辑','edit-book-plan','small')}</div></div><div class="planning-points">${planningText('主题与核心冲突',[s.contract.theme,s.contract.conflict].filter(Boolean).join('\n'))}${planningText('故事主线',s.contract.story_outline)}${planningText('全书终点',s.contract.ending)}</div></section><div class="section-label">卷与卷的承接</div><div class="planning-volume-strip">${volumes.map(v=>`<button class="card planning-volume ${v.id===vol.id?'active':''}" data-action="select-volume" data-id="${h(v.id)}"><span class="source-line">第 ${v.seq} 卷 · ${num(v.target_chars)} 字</span><strong>${h(v.title)}</strong><span>${h(v.summary||s.milestones.find(m=>m.volume_id===v.id)?.core_event||'补充本卷主线')}</span><small>交给下一卷：${h(v.handoff||'待补充')}</small></button>`).join('')}</div><section class="card card-pad mt mb"><div class="spread wrap"><div><h2>${h(volumeName(vol.id))}</h2><p class="source-line mt8">已写 ${chapters.length} 章 · ${num(done)} / ${num(vol.target_chars)} 字 · 规划版本 v${s.plan_version}</p></div><div class="row wrap">${planningAIButton('volume',vol.id)}${btn('编辑本卷整体规划','edit-volume','primary',`data-id="${h(vol.id)}"`)}${btn('预览 AI 规划资料','preview-plan-context','',`data-volume="${h(vol.id)}"`)}</div></div><div class="planning-points">${planningText(previous?'承接上一卷《'+previous.title+'》':'故事开局',vol.opening||previous?.handoff)}${planningText('本卷主线',vol.summary||events[0]?.core_event)}${planningText('关键转折',vol.turning_point)}${planningText('人物变化',vol.character_arc)}${planningText('成长与新行动条件',vol.growth_plan)}${planningText('时期与时间跨度',vol.time_span)}${planningText('阶段完成条件',vol.completion_criteria)}${planningText('本卷结局',vol.ending||events[0]?.outcome)}${planningText(next?'引向下一卷《'+next.title+'》':'全书收束',vol.handoff)}</div><div class="row wrap mt">${events.map(m=>routeButton('主要事件：'+h(m.title),'edit-milestone',`data-id="${h(m.id)}"`)).join('')}</div></section>${chapterSegmentsHTML(vol,units,chapters)}<section class="note-card mb"><h3>规划会怎样传给 AI</h3><p>写作前按本章的卷内章号读取对应章段、前后段结果和近期记忆，再生成这一章的细纲。章段范围用于分配篇幅，实际推进结合已写结果与本卷剩余字数。</p></section><div>${plannerChapterWorkspace(vol.id)}</div>`;
    el.innerHTML += '<section id="planning-jobs" class="card card-pad mt"></section>';
    G.planningJobsSignature=null;G.planningPollTicket=(G.planningPollTicket||0)+1;
    pollPlanningJobs(scope(),G.planningPollTicket);
}
function editBookPlan() {
    const owner=scope(),expected=head(),c=S().contract;
    openModal('全书规划',`<p class="modal-description">规划全书主线及终点；每卷和每章围绕它逐步推进。</p><div class="form-grid">${planningField('故事主线与阶段推进','story_outline',c.story_outline||'',{area:true,full:true})}${planningField('全书结局与最终变化','ending',c.ending||'',{area:true,full:true})}</div>${planningFormTools()}`,async f=>{await savePlanningEdit('book_plan',Object.fromEntries(f),owner,expected);toast('全书规划已保存，后续写作会读取。');},'保存全书规划',true);
    setupPlanningForm('book','',owner,expected);
}
function editVolume(id) {
    const owner=scope(),expected=head();
    const v=byId(S().volumes,id)||{title:'',seq:Math.max(...S().volumes.map(v=>v.seq))+1,target_chars:currentVolume().target_chars};
    openModal(id?'本卷整体规划':'添加新卷',`<div class="form-grid">${planningField('卷名','title',v.title,{required:true,full:true})}${planningField('目标字数','target_chars',v.target_chars,{type:'number',min:1,full:true})}${field('本卷预计章数（可调整）','chapter_count_estimate',v.chapter_count_estimate||Math.max(1,S().chapters.filter(c=>c.volume_id===v.id).length,Math.ceil(v.target_chars/Math.max(1,S().contract.chapter_target||2600))),{type:'number',min:1,required:true,full:true})}${[['本卷主线','summary'],['开局与上一卷的承接','opening'],['关键转折','turning_point'],['人物变化','character_arc'],['本卷结局','ending'],['交给下一卷的局面与线索','handoff'],['成长与新行动条件','growth_plan'],['时期与时间跨度','time_span'],['阶段完成条件','completion_criteria']].map(([label,key])=>planningField(label,key,v[key]||'',{area:true,full:true})).join('')}</div>${planningFormTools()}`,async f=>{await savePlanningEdit('volume',{...v,...Object.fromEntries(f),target_chars:Number(f.get('target_chars')),chapter_count_estimate:Number(f.get('chapter_count_estimate'))},owner,expected);if(sameScope(owner)){G.volume=byId(S().volumes,id)?.id||S().volumes.find(x=>x.seq===v.seq)?.id||G.volume;renderShell();}toast('本卷规划已保存，后续写作会读取。');},'保存本卷规划',true);
    setupPlanningForm('volume',id,owner,expected);
}
function editUnit(id) {
    const owner=scope(),expected=head();
    const u=byId(S().units,id)||{volume_id:currentVolume().id,title:'',status:'候选',seq:S().units.filter(x=>x.volume_id===currentVolume().id).length+1};
    openModal('章段安排',`<p class="modal-description">用本卷内起止章号分配故事篇幅，例如第 1—12 章。每段记录一个有阶段结果的故事。</p><div class="form-grid">${planningField('单元名称','title',u.title,{required:true,full:true})}${selectField('所属卷','volume_id',volumeOptions(u.volume_id))}${planningField('卷内顺序','seq',u.seq||1,{type:'number',min:1})}${field('起始章（卷内）','chapter_start',u.range_scope==='volume'?u.chapter_start:'',{type:'number',min:1})}${field('结束章（卷内）','chapter_end',u.range_scope==='volume'?u.chapter_end:'',{type:'number',min:1})}${u.chapter_range&&u.range_scope!=='volume'?`<p class="source-line form-full">原范围：${h(u.chapter_range)}；填写起止章号后更新。</p>`:''}${[['主要故事与人物目标','goal'],['关键转折','turning_point'],['张弛与余波','pacing'],['人物为何此时行动','causal_reason'],['开始时的局面','start_state'],['结束时的变化','end_state'],['交给下个单元的线索','handoff'],['成长与新行动条件','growth_plan'],['时期与时间跨度','time_span'],['阶段完成条件','completion_criteria']].map(([label,key])=>planningField(label,key,u[key]||'',{area:true,full:true})).join('')}${selectField('状态','status',options(['候选','进行中','待重规划','已结束'],u.status))}</div>${planningFormTools()}`,async f=>{await savePlanningEdit('unit',{...u,...Object.fromEntries(f),seq:Number(f.get('seq')),chapter_start:f.get('chapter_start')?Number(f.get('chapter_start')):null,chapter_end:f.get('chapter_end')?Number(f.get('chapter_end')):null,chapter_range:f.get('chapter_start')?u.chapter_range||'':''},owner,expected);toast('章段安排已保存。');},'保存章段',true);
    setupPlanningForm('unit',id,owner,expected);
}
function planUnitOptions(volumeId,selected='') {
    return '<option value="">暂未归入</option>'+S().units.filter(u=>u.volume_id===volumeId).map(u=>`<option value="${h(u.id)}" ${u.id===selected?'selected':''}>${h(u.title)}</option>`).join('');
}
function editPlan(id,entryKey='') {
    const owner=scope(),expected=head();
    const entry=entryKey?plannerEntries().find(x=>x.key===entryKey):null;
    const creating=!entry&&!byId(S().plans,id);
    const p=entry?.plan||byId(S().plans,id)||{id:'plan_'+crypto.randomUUID().replace(/-/g,''),title:'未命名章节',volume_id:currentVolume().id,unit_id:'',goal:'',pov:S().contract.protagonist_id,world_start:S().world_day,world_end:S().world_day,scenes:[]};
    const order=p.order??orderedChapterPlans(p.volume_id).findIndex(x=>x.id===p.id)+1;
    openModal(creating?'新建未写章节规划':'章节与场景计划',`${creating?'<p class="modal-description">先安排目标、场景和张弛，再决定何时写正文。各项均可使用 AI 根据现有资料生成。</p>':''}${p.chapter_id?`<input type="hidden" name="chapter_id" value="${h(p.chapter_id)}">`:''}<div class="form-grid">${planningField('章节标题','title',p.title,{required:true,full:true})}${selectField('所属卷','volume_id',volumeOptions(p.volume_id)).replace('<select','<select id="plan-volume-select"')}${selectField('剧情单元','unit_id',planUnitOptions(p.volume_id,p.unit_id)).replace('<select','<select id="plan-unit-select"')}${planningField('卷内计划顺序','order',order||orderedChapterPlans(p.volume_id).length+1,{type:'number',min:1})}${selectField('视角人物','pov',characterOptions(p.pov))}${planningField('开始时间（'+storyTimeUnit()[0]+'）','world_start',storyTimeValue(p.world_start),{type:'number',min:0})}${planningField('结束时间（'+storyTimeUnit()[0]+'）','world_end',storyTimeValue(p.world_end),{type:'number',min:0})}${[['承接上一章的行动与线索','bridge_from'],['本章目标与人物动机','goal'],['关键转折','turning_point'],['本章结束时形成的结果','result'],['留给下一章的行动与悬念','next_hook'],['本章节奏职责','pacing'],['紧张度变化：1 舒缓—5 紧张，例如 2→4→2','tension_curve'],['缓冲与余波','release'],['本章兑现','payoff'],['前后章节奏衔接','next_rhythm']].map(([label,key])=>planningField(label,key,p[key]||'',{area:true,full:true})).join('')}${planningField('场景：每行「名称 | 目的 | 地点 | 参与人物」','scene_lines',(p.scenes||[]).map(x=>[x.title,x.purpose,x.setting,(x.participants||[]).map(characterName).join('、')].join(' | ')).join('\n'),{area:true,full:true,help:'参与人物填写已有人物姓名，多人用顿号分隔。'})}</div>${planningFormTools()}`,async f=>{
        const data={...p,...Object.fromEntries(f),order:Number(f.get('order')),world_start:storyTimeCoordinate(f.get('world_start')),world_end:storyTimeCoordinate(f.get('world_end'))};
        data.scenes=data.scene_lines.split('\n').filter(x=>x.trim()).map((line,i)=>{const a=line.split('|').map(x=>x.trim());const participants=(a[3]||'').split(/[、,，]/).map(x=>x.trim()).filter(Boolean).map(name=>{const c=S().characters.find(x=>x.name===name||x.id===name);if(!c)throw new Error('人物“'+name+'”尚未建立，请先添加人物。');return c.id;});return {...(p.scenes[i]?.id?{id:p.scenes[i].id}:{}),title:a[0],purpose:a[1]||'',setting:a[2]||'',participants};});
        delete data.scene_lines;await savePlanningEdit('plan',data,owner,expected);
        if(sameScope(owner)&&G.page==='planner'){
            G.volume=data.volume_id;G.planQuery='';G.planPendingOnly=false;G.plannerChapterKey=entry?.key||'plan:'+data.id;renderPage();
        }
        toast(creating?'未写章节规划已创建，可以继续完善或按计划写作。':'章节计划已保存，后续写作按当前顺序读取。');
    },creating?'保存未写章节规划':'保存计划',true);
    setupPlanningForm('chapter',byId(S().plans,id)?id:'',owner,expected);
}
function planningPackageHTML(p) {
    if(!p)return '<p class="subtle">这份稿件尚未记录完整规划资料。</p>';
    return `<p class="source-line">规划版本 v${p.plan_version}</p><details open class="mt"><summary>全书方向与各卷安排</summary>${planningText('故事主线',p.book?.story_outline||p.book?.conflict)}${planningText('全书终点',p.book?.ending)}${(p.volume_sequence||[]).map(v=>`<div class="planning-unit"><h3>第 ${v.seq} 卷 · ${h(v.title)}</h3>${planningText('主线',v.summary)}${planningText('开局 → 结局',[v.opening,v.ending].filter(Boolean).join(' → '))}${planningText('跨卷承接',v.handoff)}</div>`).join('')}</details><details open class="mt"><summary>本卷、剧情单元与本章</summary>${planningText('本卷',p.current_volume?.title)}${planningText('本卷转折',p.current_volume?.turning_point)}${planningText('当前剧情单元',p.current_unit?[p.current_unit.title,p.current_unit.goal,p.current_unit.causal_reason,p.current_unit.end_state,p.current_unit.handoff].filter(Boolean).join('\n'):'暂未划分')}${planningText('本章计划',p.current_chapter_plan?.title)}${planningText('目标',p.current_chapter_plan?.goal)}${planningText('承接前章',p.current_chapter_plan?.bridge_from)}${planningText('本章结果',p.current_chapter_plan?.result)}${planningText('引向后章',p.current_chapter_plan?.next_hook)}${chapterPacingHTML(p.current_chapter_plan)}${(p.current_chapter_plan?.scenes||[]).map(x=>planningText(x.title,[x.purpose,x.setting].filter(Boolean).join(' · '))).join('')}</details><details class="mt"><summary>本卷章节顺序 · ${(p.chapter_sequence||[]).length} 项</summary>${(p.chapter_sequence||[]).map((x,i)=>planningText((i+1)+'. '+x.title,[x.bridge_from,x.goal,x.result,x.next_hook].filter(Boolean).join('\n'))).join('')}</details><details class="mt"><summary>查看完整规划资料</summary><pre class="planning-json">${h(JSON.stringify(p,null,2))}</pre></details>`;
}
async function previewPlanningContext(planId='',volumeId='') {
    const owner=scope(),ticket=G.contextRequest=(G.contextRequest||0)+1,page=G.page;
    const data=await api('context',null,{...owner,...(planId?{plan_id:planId}:{volume_id:volumeId||currentVolume().id})});
    if(!sameScope(owner)||G.contextRequest!==ticket||G.page!==page)return;
    openModal('下一次写作将读取的规划',`<p class="modal-description">根据当前已保存设置组装。点击“按计划生成”后会把这份分层规划发送给模型。</p>${planningPackageHTML(data.story_planning)}${memoryReceiptHTML(data.manifest,data.memory_retrieval)}`,null,null,true);
}
async function savedPlanningContext(id) {
    const owner=scope(),page=G.page,ticket=G.contextRequest=(G.contextRequest||0)+1;
    const rev=await api('revision',null,{...owner,id});
    if(!sameScope(owner)||G.page!==page||G.contextRequest!==ticket)return;
    openModal('正文生成时使用的资料',planningPackageHTML(rev.planning_context)+memoryReceiptHTML(rev.context_manifest,rev.memory_retrieval),null,null,true);
}

function renderMemory(el) {
    const s=S(),status=G.snap.memory_status||{},all=G.memoryResults?.results||[...s.facts,...(G.snap.automatic_memories||[])];
    const results=all.filter(f=>(G.memoryTab==='all'||(G.memoryTab==='automatic'?f.automatic:f.kind===G.memoryTab))&&(!G.memoryPOV||(f.known_by||[]).includes(G.memoryPOV)));G.visibleMemoryResults=results;
    el.innerHTML=pageHeading(btn('读取设置','memory-settings')+btn('补充作者设定','edit-fact','primary'))+`<section class="card card-pad mb"><div class="spread"><h2>自动记忆已开启</h2>${tag('随正文同步')}</div><p class="mt8">已整理 ${num(status.chapters||0)} 章 · ${num(status.passages||0)} 段原文 · ${num(status.facts||0)} 条自动提取的信息。</p><p class="subtle mt8">保存正文时自动更新记忆；修改、恢复或切换分支后读取对应版本。模型按容量选取章节摘要、人物状态、相关事实与伏笔。历史原文用于本地查证，审核和修改另带当前章。</p></section><div class="filter-bar"><div class="search-wrap">${icon('search',15)}<input class="field" id="memory-search" placeholder="搜索人物、物件、线索或原句…" value="${h(G.memoryQuery)}"></div><select class="input" id="memory-pov"><option value="">作者视图 · 全部</option>${characterOptions(G.memoryPOV,false)}</select>${btn('检索','search-memory')}</div><div class="tabs">${[['all','全部记忆'],['automatic','自动记录'],['world','正文事实'],['author','作者设定'],['belief','人物信念'],['reader','读者披露']].map(([id,label])=>`<button class="tab ${G.memoryTab===id?'active':''}" data-action="memory-tab" data-id="${id}">${label}</button>`).join('')}</div><div class="memory-layout"><div><p class="source-line mb">${G.memoryResults?'找到 '+G.memoryResults.total+' 条相关记录':'最近自动记录与作者设定'} · 每次展示最多 40 条自动记录，搜索可查找更早章节。</p>${results.map(f=>`<article class="card fact-card"><div class="spread"><div class="row">${factKindTag(f.kind)}${f.automatic?tag('自动记录','gray'):''}</div><span class="source-line">${f.world_day==null?'':storyTime(f.world_day)}</span></div><p>${h(f.text)}</p><p class="source-line">${h(f.chapter_title?'第 '+f.chapter_seq+' 章 · '+f.chapter_title:sourceLabel(f.source))}</p>${f.source?.quote&&f.source.quote!==f.text?`<blockquote>${h(f.source.quote)}</blockquote>`:''}<div class="spread mt8"><span class="source-line">${(f.known_by||[]).length?'获知：'+h(f.known_by.map(characterName).join('、')):f.kind==='passage'?'原文记忆':'未指定获知人物'}</span>${f.source?.revision_id?btn('定位原文','view-source','small',`data-id="${h(f.source.revision_id)}" data-quote="${h(f.source.quote||'')}"`):''}${!f.automatic&&f.id?btn('编辑','edit-fact','small',`data-id="${h(f.id)}"`):''}</div></article>`).join('')||`<section class="card">${empty('保存章节后会自动建立记忆；也可以搜索其他线索。')}</section>`}</div><aside class="stack"><section class="card card-pad"><div class="spread"><h2>伏笔与叙事承诺</h2>${btn('添加','edit-promise','small')}</div>${s.promises.map(p=>`<article class="planning-unit"><div class="spread">${tag(p.status)}${btn('编辑','edit-promise','small',`data-id="${h(p.id)}"`)}</div><h3>${h(p.title)}</h3><p>${h(p.note)}</p></article>`).join('')||'<p class="subtle mt">记录想让读者期待的回应，写作时会一并读取。</p>'}</section></aside></div>`;
}
function memorySettingsDialog() {
    const cfg={recent_chapters:3,passage_limit:12,fact_limit:60,context_chars:18000,...G.snap.memory_status?.settings},owner=scope();
    openModal('自动记忆读取设置',`<p class="modal-description">历史正文保存在本地，每次模型调用只读取限定容量的摘要、人物状态、事实与伏笔。审核和修改会额外读取正在处理的这一章。</p><div class="form-grid">${[['最近章节摘要数量','recent_chapters'],['自动人物记忆条数','fact_limit'],['每次记忆字符预算','context_chars']].map(([label,key])=>field(label,key,cfg[key],{type:'number',min:0})).join('')}</div>`,async f=>{if(!sameScope(owner))return;await mutate('memory_settings',Object.fromEntries(Object.keys(cfg).map(k=>[k,Number(f.get(k))])));toast('读取设置已保存。');},'保存读取设置');
}
function memoryReceiptHTML(manifest=[],stats=null) {
    const entries=(manifest||[]).filter(x=>['retrieved_passage','automatic_fact','reader_history','character_knowledge'].includes(x.type));
    const bounded=(manifest||[]).find(x=>x.type==='bounded_memory');
    if(bounded)return '<details open class="mt"><summary>本次读取故事记忆</summary><p class="mt8">'+num(bounded.selected_chars)+' / '+num(bounded.budget_chars)+' 字符 · '+bounded.selected_chapters+' 份章节摘要</p><p class="subtle mt8">读取相关事实、人物状态、伏笔和当前规划；未发送历史章节正文。</p></details>';
    const complete=(manifest||[]).find(x=>x.type==='complete_reference');
    if(complete)return `<details open class="mt"><summary>本次读取全部作品资料</summary><p class="mt8">${complete.chapters} 章完整正文 · ${complete.facts} 条自动记忆 · ${num(complete.text_chars)} 字正文</p><p class="subtle mt8">同时读取人物档案、作者设定、全部规划、伏笔、语言与风格要求。资料来自本次任务开始时的当前分支。</p></details>`;
    return `<details open class="mt"><summary>本次记忆资料 · ${entries.length} 项</summary>${stats?`<p class="source-line mt8">自动读取 ${stats.selected_passages} 段旧文、${stats.selected_facts} 条人物记忆；额外资料 ${num(stats.chars)} 字符。</p>`:''}${entries.map(x=>`<div class="planning-unit"><p>${h(x.chapter_title?'第 '+x.chapter_seq+' 章 · '+x.chapter_title:x.type==='reader_history'?'近期完整正文':x.type==='character_knowledge'?'已确认人物记忆':'自动记忆')}</p>${x.text?`<blockquote>${h(x.text)}</blockquote>`:''}${x.revision_id||x.source?.revision_id?btn('查看来源','evidence-open','small',`data-id="${h(x.revision_id||x.source.revision_id)}" data-quote="${h(x.quote||x.source?.quote||'')}"`):''}</div>`).join('')||'<p class="subtle mt8">这份稿件尚无模型读取记录。</p>'}</details>`;
}
async function contextEvidence() {
    const d=G.editor;
    openModal('本章实际使用的规划与记忆',`<p class="modal-description">以下保留本次生成或修改时的资料版本。</p>${planningPackageHTML(d?.planning_context)}${memoryReceiptHTML(d?.context_manifest,d?.memory_retrieval)}`,null,null,true);
}

async function startEditorModification(options = {}) {
    const owner = scope(), editorId = G.editor?.id, ticket = G.editorRequest;
    const isCurrentEditor = () => sameScope(owner) && G.editor?.id === editorId && G.editorRequest === ticket;
    await saveEditor();
    if (!isCurrentEditor()) return;
    if (G.editorKind !== 'draft' || !G.editor) throw new Error('请先打开要修改的编辑稿。');
    if (!taskConfigured('rewriting')) return openModelManager();
    await refresh();
    if (!isCurrentEditor()) return;
    let d = G.editor;
    if (d.base_commit !== head()) {
        const current = S().chapters.find(c => c.id === d.chapter_id);
        if (current && d.origin_revision_id && current.revision_id !== d.origin_revision_id) throw new Error('正文已有新版本，请先打开最新正文的编辑稿。');
        const epoch=G.editEpoch,rebased = await api('draft/rebase', {id:d.id, expected_head:head()}, owner);
        if (!isCurrentEditor() || !applyEditorActionResult(rebased, owner, d.id, epoch)) return;
        d = G.editor;
    }
    const issues = repairIssues(d), requestKey = crypto.randomUUID(), expected = head();
    const checklist = issues.length ? `<div class="repair-selection mb"><h3>选择本次要修改的问题</h3>${issues.map(i => `<label class="repair-item"><input type="checkbox" name="issue_ids" value="${h(i.issue_id)}" ${!options.issueId || options.issueId === i.issue_id ? 'checked' : ''}><span><strong>${h(SEVERITY[i.severity] || '建议')}</strong> ${h(i.explanation)}${issueQuote(i) ? `<blockquote>${h(issueQuote(i))}</blockquote>` : ''}</span></label>`).join('')}</div>` : '<p class="subtle mb">可以先审核获取建议，也可以直接填写你想改动或补充的内容。</p>';
    openModal('AI 修改当前编辑稿', `<h3>第 ${d.seq} 章 · ${h(d.title)}</h3><p class="modal-description">按你选择的问题和补充要求修改一次，结果直接更新编辑稿。完成后可再审核、继续修改或保存正文。修改前的文字保留在“修改记录”。</p>${checklist}${field('补充修改要求', 'rewrite_note', '', {area:true, full:true, placeholder:'例如：保留这段对话，增加主角发现信封被拆过的细节；删掉结尾的总结。'})}${field('本次修改预算', 'budget', 1, {type:'number', min:0.000001})}`, async f => {
        if (!sameScope(owner) || G.editor?.id !== d.id) throw new Error('当前章节已切换，请重新打开修改。');
        const selected = f.getAll('issue_ids'), note = String(f.get('rewrite_note') || '').trim();
        if (!selected.length && !note) throw new Error('请选择审核问题，或填写修改要求。');
        await saveEditor();
        if (!sameScope(owner) || G.editor?.id !== d.id) return;
        if (G.editor.version !== d.version) throw new Error('编辑稿已更新，请重新选择问题或填写要求。');
        const run = await api('runs', {idempotency_key:requestKey, expected_head:expected, engine:'api', operation:'rewrite', delivery:'editor', draft_id:d.id, draft_version:d.version, mode:'collaborative', max_chapters:1, budget:Number(f.get('budget')), rewrite_note:note, ...(selected.length ? {rewrite_mode:'issues', issue_ids:selected} : {})}, owner);
        if (!sameScope(owner) || G.editor?.id !== d.id) return;
        G.qualityRun = {id:run.run_id, draftId:d.id};
        if (G.reviewDraft?.id === d.id) G.reviewDraft = {...G.reviewDraft, is_processing:true, processing_phase:'queued'};
        G.writerFollowRun = run.run_id; G.writerPinnedRun = false;
        watchQuality(run.run_id, d.id, false, owner); renderShell();
        toast('开始修改当前编辑稿，完成后由你决定下一步。');
    }, '修改当前编辑稿', true);
}
function editHistoryButton(d) {
    return d?.rewrite_history?.length ? btn('修改记录', 'edit-history', 'small') : '';
}
async function showEditHistory() {
    const owner = scope();
    await saveEditor();
    if (!sameScope(owner)) return;
    const d = G.editor, previous = d?.rewrite_history?.at(-1), expected = head();
    if (!previous) throw new Error('当前编辑稿没有可撤回的 AI 修改。');
    openModal('最近一次修改', `<p>恢复后更新当前编辑稿，已保存正文保留。</p><div class="revision-comparison mt"><section><h3>修改前</h3><div class="revision-prose">${rewriteComparisonText(previous.text,d.text)}</div></section><section><h3>当前编辑稿</h3><div class="revision-prose">${rewriteComparisonText(d.text,previous.text)}</div></section></div>`, async () => {
        if (!sameScope(owner) || G.editor?.id !== d.id) return;
        const updated = await api('draft/undo-ai', {id:d.id, version:d.version, expected_head:expected}, owner);
        if (!sameScope(owner) || G.editor?.id !== d.id) return;
        G.editor = updated; G.dirty = false;
        if (G.reviewDraft?.id === d.id) G.reviewDraft = updated;
        await refresh(); if (!sameScope(owner)) return;
        renderShell(); toast('已恢复到这次修改前。');
    }, '恢复到修改前', true);
}

function planningAIButton(kind, id = '') {
    return btn('AI 补全空项', 'complete-planning', 'small', `data-kind="${h(kind)}" data-id="${h(id)}"`);
}
async function savePlanningEdit(op, data, owner, expected) {
    if (!sameScope(owner)) throw new Error('作品或分支已切换，请重新打开规划。');
    delete data.ai_budget; delete data.ai_notes;
    await api('mutate', {op, data, expected_head:expected}, owner);
    if (!sameScope(owner)) return;
    await refresh(); if (sameScope(owner)) renderShell();
}
async function startPlanningCompletion(kind, id = '') {
    const owner = scope(), ticket = G.planningPreviewTicket = (G.planningPreviewTicket || 0) + 1;
    const modalEpoch = G.modalEpoch;
    const preview = await api('planning/preview', null, {...owner, scope:kind, target_id:id, volume_id:currentVolume().id, expected_head:head()});
    if (!sameScope(owner) || ticket !== G.planningPreviewTicket || G.page !== 'planner' || modalEpoch !== G.modalEpoch) return;
    if (!preview.targets.length) return toast('这个范围的规划已经填齐。');
    if (!taskConfigured('planning')) return openModelManager();
    const key = crypto.randomUUID();
    openModal('AI 补全规划 · ' + preview.target_title, `<p class="modal-description">补全${h(preview.scope_label)}中现有的 ${preview.targets.length} 个空项。AI 会读取作品设定、已保存正文、记忆和上下层规划，已有内容会保留。</p><details class="mb"><summary>查看要补充的 ${preview.targets.length} 项</summary>${preview.targets.map(t => `<p class="mt8">${h(t.owner_title)} · ${h(t.label)}</p>`).join('')}</details><details class="mb"><summary>查看本次读取资料</summary>${planningPackageHTML(preview.context.story_planning)}${memoryReceiptHTML(preview.context.manifest,preview.context.memory_retrieval)}<p>另读取全部已有规划、人物、已确认事实，以及所选已写章节的正文。</p></details>${field('补充要求', 'notes', '', {area:true, full:true, placeholder:'例如：第一卷先突出宗门内部矛盾，结局留下灵脉失窃线索。'})}${field('本次预算', 'budget', Math.max(1, Math.ceil((preview.reserved_cost || 0)*100)/100), {type:'number',min:0.000001})}<p class="source-line mt8">单次模型调用 · 输出上限 ${num(preview.output_tokens_limit)} token（使用模型设置中的规划额度）</p><label class="checkbox-row mt"><input type="checkbox" name="auto_apply" checked>完成后自动填入空项</label>`, async f => {
        if (!sameScope(owner)) throw new Error('作品或分支已切换，请重新打开补全规划。');
        await api('planning/completions', {scope:kind, target_id:id, volume_id:preview.volume_id, expected_head:preview.base_head, notes:f.get('notes') || '', budget:Number(f.get('budget')), auto_apply:f.has('auto_apply'), idempotency_key:key}, owner);
        if (!sameScope(owner)) return;
        renderShell(); toast('正在读取资料并补全规划，进度显示在规划页。');
    }, '开始补全', true);
}
async function pollPlanningJobs(owner = scope(), ticket = G.planningPollTicket) {
    if (!sameScope(owner) || G.page !== 'planner' || ticket !== G.planningPollTicket) return;
    try {
        const data = await api('planning/completions', null, owner);
        if (!sameScope(owner) || G.page !== 'planner' || ticket !== G.planningPollTicket) return;
        const rows = data.jobs || [], panel = $('#planning-jobs'), signature = JSON.stringify(rows);
        if (panel && signature !== G.planningJobsSignature) {
            const names = {running:'正在读取资料并补全', applied:'已填入规划', completed:'已生成 · 等待填入', needs_review:'资料已变化 · 查看结果', failed:'未完成', result_unknown:'调用结果待核对'};
            panel.innerHTML = rows.length ? `<h2>AI 补全记录</h2>${rows.map(j => `<article class="planning-unit"><div class="spread wrap"><div><strong>${h(j.target_title)} · ${h(names[j.status] || j.status)}</strong><p class="source-line mt8">${h(j.scope_label)} · ${j.target_count} 项 · ${fmtTime(j.created_at)}</p></div>${btn('查看详情', 'view-planning-completion', 'small', `data-id="${h(j.id)}"`)}</div>${j.error ? `<p class="subtle mt8">${h(j.error.message)}</p>` : ''}</article>`).join('')}` : '';
            panel.hidden = !rows.length;
            G.planningJobsSignature = signature;
        }
        const latest = await api('state',null,owner);
        if (!sameScope(owner) || G.page !== 'planner' || ticket !== G.planningPollTicket) return;
        if ((latest.branch.head !== head() || JSON.stringify(latest.chapter_planning)!==JSON.stringify(G.snap.chapter_planning)) && !$('#modal').open) {
            G.snap=latest; renderShell(); return;
        }
        const applied = rows.find(j => j.status === 'applied');
        if (applied && applied.applied_head !== head() && !$('#modal').open && G.planningSeenHead !== applied.applied_head) {
            G.planningSeenHead = applied.applied_head;
            await refresh();
            if (sameScope(owner) && G.page === 'planner' && ticket === G.planningPollTicket) renderShell();
            return;
        }
    } catch (error) {
        if (sameScope(owner) && G.page === 'planner' && ticket === G.planningPollTicket) $('#planning-jobs').innerHTML = notice(h(error.message),'orange');
    }
    if (sameScope(owner) && G.page === 'planner' && ticket === G.planningPollTicket) pollTimer = setTimeout(() => pollPlanningJobs(owner,ticket),2000);
}
async function viewPlanningCompletion(id) {
    const owner=scope(),page=G.page,epoch=G.modalEpoch,job=await api('planning/completions',null,{...owner,id});
    if(!sameScope(owner)||G.page!==page||G.modalEpoch!==epoch||!['planner','tasks'].includes(page))return;
    const stale = job.base_head !== head(), ready = !job.field_mode && ['completed','needs_review'].includes(job.status) && !stale;
    const fills = new Map((job.output?.fills || []).map(f => [f.key,f]));
    const body = `${job.output?.summary ? `<p>${h(job.output.summary)}</p>` : notice(job.status === 'running' ? '正在读取资料并补全规划。' : h(job.error?.message || '本次尚无可填入的结果。'))}${job.status === 'applied' ? notice('已填入 '+job.applied_count+' 项，后续写作会读取这些规划。') : stale ? notice('生成时的资料已有更新。结果保留在这里，可对照查看，再按最新资料补全。','orange') : ''}${job.targets.map(t => {const f=fills.get(t.key); return f ? `<article class="planning-unit"><h3>${h(t.owner_title)} · ${h(t.label)}</h3><p class="planning-value mt8">${h(f.value)}</p><p class="source-line mt8">${h(f.reason || '')}</p></article>` : '';}).join('')}${job.usage ? `<p class="source-line mt">用量：${num(job.usage.input_tokens || 0)} 输入 / ${num(job.usage.output_tokens || 0)} 输出 token</p>` : ''}`;
    const restore=job.field_mode&&job.output&&!stale?btn('恢复到规划编辑表单','task-planning-restore','primary',`data-id="${h(id)}"`):'';
    openModal('规划补全详情',taskBudgetHTML({kind:'planning',id,budget:job.budget_info})+body+restore,ready ? async () => {
        if (!sameScope(owner)) return;
        await api('planning/completions/apply',{id,expected_head:job.base_head},owner);
        if (!sameScope(owner)) return;
        await refresh(); if (sameScope(owner)) renderShell();
        toast('已填入规划，后续写作会读取。');
    } : null, ready ? '填入这些空项' : null, true);
}

async function restorePlanningTask(id) {
    const owner=scope(),epoch=G.modalEpoch,page=G.page;
    const job=await api('planning/completions',null,{...owner,id});
    if(!sameScope(owner)||G.modalEpoch!==epoch||G.page!==page)return;
    if(!job.field_mode||!job.output||job.base_head!==head())throw new Error('作品资料已变化，请先对照生成结果，再按最新资料编辑。');
    const edit=job.context?.planning_edit;
    if(!edit)throw new Error('这项任务未保存表单资料，可以在详情中查看生成内容。');
    const open={book:editBookPlan,volume:editVolume,unit:editUnit,chapter:editPlan}[edit.kind];
    if(!open)return;
    open(edit.target_id||'');
    for(const [key,value] of Object.entries(edit.form||{})){
        const input=$('#f-'+key);if(input&&typeof value!=='object')input.value=String(['world_start','world_end'].includes(key)?storyTimeValue(value):value);
    }
    const fill=job.output.fills.find(f=>f.key===job.targets[0]?.key);
    if(fill){G.planningFieldResult={form:G.planningForm,field:edit.field,value:fill.value,reason:fill.reason};planningFieldResult(G.planningFieldResult,true);}
}

function planningField(label, name, value = '', options = {}) {
    const html = field(label,name,value,options);
    return options.type === 'number' ? html : html.replace('</label>', `</label>${btn(icon('spark',11)+'AI 生成','planning-field','small ghost',`data-field="${h(name)}"`)}`);
}
function planningFormTools() {
    return `<details class="mt"><summary>单项 AI 生成设置与资料来源</summary><p class="subtle mt8">每次只生成你点选的项目。读取当前表单、全书方向和按容量选取的章节摘要、人物状态、相关事件与伏笔。历史正文保存在本地。</p>${field('单次生成预算','ai_budget',1,{type:'number',min:0.000001})}${field('本次补充要求','ai_notes','',{area:true,placeholder:'例如：延续修仙主线；让下一卷承接这次宗门变故。'})}<p class="source-line mt8">输出额度使用模型设置中的“剧情规划与续写细纲”。</p></details><div id="planning-field-status" class="mt" role="status"></div>`;
}
function setupPlanningForm(kind, id, owner, expected) {
    G.planningForm = {kind,id:id||'',owner,expected,token:crypto.randomUUID()};
    $('#modal').dataset.kind = 'planning';
}
function planningFormValues() {return Object.fromEntries(new FormData($('#modal-form')));}
function samePlanningForm(form) {return sameScope(form.owner) && $('#modal').open && $('#modal').dataset.kind === 'planning' && G.planningForm?.token === form.token;}
function planningFieldResult(result, apply = false) {
    if (!result || !samePlanningForm(result.form)) return;
    const target = $('#f-'+result.field);
    if (apply) target.value = result.value;
    $('#planning-field-status').innerHTML = `${notice(apply ? '已填入本项，保存规划后用于写作。' : '生成期间表单有修改，结果已保留。你可以对照后填入本项。',apply?'':'orange')}<details class="mt8" ${apply?'':'open'}><summary>查看本项结果与依据</summary><p class="planning-value mt8">${h(result.value)}</p><p class="source-line mt8">${h(result.reason || '')}</p>${apply?'':btn('将结果填入本项','use-planning-field','small primary')}</details>`;
}
async function generatePlanningField(fieldName) {
    const form = G.planningForm;
    if (!form || !samePlanningForm(form)) return;
    if (G.planningFieldActive) return toast('当前项目正在生成，完成后可以生成下一项。');
    if (!taskConfigured('planning')) throw new Error('请先在模型管理中配置大纲与章节规划的 API。');
    const values = planningFormValues(), signature = JSON.stringify(values), requestKey=crypto.randomUUID();
    const body = {scope:form.kind,target_id:form.id,field:fieldName,form:{...values,...(values.world_start!=null?{world_start:storyTimeCoordinate(values.world_start),world_end:storyTimeCoordinate(values.world_end)}:{})},volume_id:values.volume_id || currentVolume().id,
                  expected_head:form.expected,notes:values.ai_notes || '',budget:Number(values.ai_budget || 1),auto_apply:false,idempotency_key:requestKey};
    const active = G.planningFieldActive = {token:requestKey,formToken:form.token};
    try {
        $('#planning-field-status').innerHTML=notice('正在读取人物、剧情与全部已保存记忆…');
        const preview = await api('planning/preview',body,form.owner);
        if (!samePlanningForm(form)) return;
        const memory = preview.context.planning_memory_status;
        $('#planning-field-status').innerHTML=notice(`正在生成本项 · 读取 ${memory.chapters} 章正文、${memory.facts} 条自动记忆 · ${num(memory.text_chars)} 字正文`);
        const task = await api('planning/completions',body,form.owner);
        while (samePlanningForm(form)) {
            const job = await api('planning/completions',null,{...form.owner,id:task.id});
            if (!samePlanningForm(form)) return;
            if (job.status !== 'running') {
                if (!job.output) throw new Error(job.error?.message || '本项未完成生成，已有内容已保留。');
                const fill=job.output.fills[0];
                const result=G.planningFieldResult={form,field:fieldName,value:fill.value,reason:fill.reason};
                planningFieldResult(result,JSON.stringify(planningFormValues()) === signature);
                return;
            }
            await new Promise(resolve => setTimeout(resolve,1500));
        }
    } catch (error) {
        if(samePlanningForm(form))$('#planning-field-status').innerHTML=notice(h(error.message),'orange');
        throw error;
    } finally {if (G.planningFieldActive === active) G.planningFieldActive = null;}
}
function addChapterPlans() {
    const owner=scope(),expected=head(),volume=currentVolume();
    const existingIds=new Set(S().plans.map(p=>p.id));
    openModal('批量添加章节计划',`<p class="modal-description">为《${h(volume.title)}》增加章节计划位置。添加后可逐项编辑、单项 AI 生成，或让 AI 补齐本卷空项。</p>${field('添加多少章计划','count',10,{type:'number',min:1,required:true})}`,async f=>{
        const count=Number(f.get('count'));
        if(!Number.isSafeInteger(count)||count<1)throw new Error('请填写正整数。');
        await savePlanningEdit('plan_batch',{volume_id:volume.id,count},owner,expected);
        if(sameScope(owner)&&G.page==='planner'){
            const first=orderedChapterPlans(volume.id).find(p=>!existingIds.has(p.id));
            G.volume=volume.id;G.planQuery='';G.planPendingOnly=false;G.plannerChapterKey=first?'plan:'+first.id:null;renderPage();
        }
        toast('已添加 '+count+' 章计划。');
    },'添加章节计划');
}

const { connectCodex, MODEL_TASKS, taskConnection, taskConfigured, modelRouteSummary, openModelManager, renderModels, saveModelRoutes, editModelProfile, setDefaultModel, deleteModelProfile, providerFields, modelSettings, acceptModelConfig, returnToBook } = createModelUI({ G, $, h, num, byId, options, field, selectField, pageHeading, btn, icon, tag, empty, toast, openModal, closeModal, navigate, api, renderShell, newProject, renderIdeaPreview, updateIdeaPreviewValidity });
const storyUI = createStoryUI({G, $, h, num, btn, tag, field, selectField, openModal, closeModal, api, toast, scope, sameScope, S, head, refresh, renderShell, saveEditor, switchProject, updateURL, renderCharacters, updateSamples, taskBudgetHTML});
bootstrap();
