// API connection management and task assignments.
export function createModelUI({ G, $, h, num, byId, options, field, selectField, pageHeading, btn, icon, tag, empty, toast, openModal, closeModal, navigate, api, renderShell, newProject, renderIdeaPreview, updateIdeaPreviewValidity }) {
const MODEL_TASKS = {
    writing: ['正文写作', '按章节规划写出正文。'],
    model_review: ['正文审核', '检查语言、人物场景和事实衔接。'],
    rewriting: ['AI 修改与重写', '按审核意见修改，或补足章节篇幅。'],
    planning: ['大纲与章节规划', '全书、分卷、剧情单元和每章细纲。'],
    book_idea: ['整套构思', '新建作品时构思人物、世界和剧情。'],
    book_field: ['单项构思', '单独生成书名、题材、主题或冲突。'],
    style_learning: ['风格学习', '从上传样本提炼写作方法。']
};
let bookToReturn = null;
function returnToBook() {
    const saved = bookToReturn; if (!saved) return;
    bookToReturn = null;
    newProject();
    for (const [key, value] of Object.entries(saved.fields)) {
        const input = $('#f-' + key); if (input) input.value = value;
    }
    G.idea = saved.idea;
    if (G.idea) { renderIdeaPreview(); updateIdeaPreviewValidity(); }
}
function modelProfiles() {
    return G.provider.profiles || [{ ...G.provider, id: 'default', name: '默认连接' }];
}
function taskConnection(task) {
    return G.provider.tasks?.[task] || { profile_name: G.provider.name || '默认连接', model: G.provider.model || '', configured: G.provider.configured };
}
function taskConfigured(task) { return !!taskConnection(task).configured; }
function acceptModelConfig(data) {
    if (Number.isInteger(data.revision) && Number.isInteger(G.provider.revision) && data.revision < G.provider.revision) return false;
    G.provider = data;
    return true;
}
function modelRouteSummary(tasks, bindings = null) {
    return `<div class="model-summary">${tasks.map(task => { const p = bindings?.[task] || taskConnection(task); return `<span><strong>${h(MODEL_TASKS[task][0])}</strong> ${h(p.profile_name || '默认连接')} · ${h(p.model || '待连接')}</span>`; }).join('')}</div>`;
}
async function openModelManager() {
    closeModal();
    await navigate('models');
    const data = await api('models');
    if (G.page !== 'models') return;
    acceptModelConfig(data);
    renderModels($('#main'));
}
function renderModels(el) {
    const p = G.provider, profiles = modelProfiles(), defaultId = p.default_profile_id ?? profiles[0]?.id ?? '';
    const profileOptions = selected => options(profiles.map(x => [x.id, `${x.name} · ${x.model || '待连接'}`]), selected);
    el.innerHTML = pageHeading((bookToReturn ? btn('返回新建作品', 'model-return-book') : '') + btn('连接本机 Codex', 'model-connect-codex') + btn(icon('plus', 14) + '添加 API', 'model-add', 'primary')) +
        `<section class="card settings-card model-routing"><div class="spread"><div><h2>工作分工</h2><p>为每一步选择合适的模型；沿用默认的项目可一起切换。</p></div>${tag(num(profiles.length) + ' 组连接', 'gray')}</div><form id="model-routing-form" data-revision="${p.revision ?? 0}"><div class="model-default">${selectField('默认 API', 'default_profile_id', profileOptions(defaultId))}</div><div class="model-route-grid">${Object.entries(MODEL_TASKS).map(([task, [title, description]]) => `<div class="model-route"><div><h3>${h(title)}</h3><p>${h(description)}</p></div>${selectField('使用的 API', 'route_' + task, '<option value="">沿用默认 API</option>' + profileOptions(p.routes?.[task] || ''))}<small>当前：${h(taskConnection(task).profile_name)} · ${h(taskConnection(task).model || '待连接')}</small></div>`).join('')}</div><div class="model-save-row"><p class="subtle">保存后用于新任务。已开始的任务保留原连接；恢复暂停任务时可改用当前分工。</p><button type="submit" class="btn primary" ${profiles.length ? '' : 'disabled'}>保存模型分工</button></div></form></section>` +
        `<div class="spread mt"><h2>模型连接</h2><span class="subtle">API 接口或本机 Codex</span></div><div class="model-profile-grid mt">${profiles.map(profile => {
            const used = Object.entries(MODEL_TASKS).filter(([task]) => (p.routes?.[task] || defaultId) === profile.id).map(([, [label]]) => label);
            return `<article class="card settings-card model-profile"><div class="spread"><h2>${h(profile.name)}</h2>${tag(profile.id === defaultId ? '默认' : profile.configured ? '已连接' : '待完善', profile.configured ? '' : 'orange')}</div><p class="model-name">${h(profile.model || '未填写模型名称')}</p><p class="source-line model-endpoint">${h(profile.base_url || '未填写 API 地址')}</p>${profile.transport === 'codex_cli' ? '<p>使用 Codex 账户用量</p><p class="source-line">记录 token；输出额度由 Codex 管理</p>' : `<p>默认输出 ${num(profile.max_output_tokens)} token</p><p class="source-line">输入 ${profile.input_price ?? '待填写'} / 输出 ${profile.output_price ?? '待填写'} · 每百万 token</p>`}<div class="technique-tags mt8">${used.map(label => tag(h(label), 'gray')).join('') || '<small class="subtle">尚未分配工作</small>'}</div><footer class="row wrap mt">${btn('编辑连接', 'model-edit', 'small', `data-id="${h(profile.id)}"`)}${profile.id !== defaultId ? btn('设为默认', 'model-default', 'small', `data-id="${h(profile.id)}"`) : ''}${btn('复制配置', 'model-copy', 'small', `data-id="${h(profile.id)}"`)}${btn('删除', 'model-delete', 'small danger-ghost', `data-id="${h(profile.id)}"`)}</footer></article>`;
        }).join('') || `<section class="card">${empty('添加第一组 API，然后为各项工作分配模型。', 'model-add', '添加 API')}</section>`}</div><p class="footer-note">密钥只保存在本项目的本机配置中。各连接单价使用同一种币种，任务预算累计所有步骤的调用费用。</p>`;
}
async function saveModelRoutes(form) {
    const data = new FormData(form), button = $('button[type=submit]', form);
    if (button) button.disabled = true;
    try {
        const result = await api('models', { action: 'set_routes', expected_revision: Number(form.dataset.revision), default_profile_id: data.get('default_profile_id'), routes: Object.fromEntries(Object.keys(MODEL_TASKS).map(task => [task, data.get('route_' + task) || null])) });
        acceptModelConfig(result);
        if (G.page === 'models') renderModels($('#main'));
        toast('模型分工已保存，新任务将按此调用。');
    } catch (error) { toast(error.message, true); }
    finally { if (button?.isConnected) button.disabled = false; }
}
function editModelProfile(id = null, copy = false) {
    const original = id ? byId(modelProfiles(), id) : null;
    if (id && !original) return;
    const p = original || { max_output_tokens: 6000 }, revision = G.provider.revision ?? 0;
    const editing = copy ? { ...p, has_key: false } : p;
    openModal(copy ? '复制 API 配置' : id ? '编辑 API 连接' : '添加 API 连接', field('连接名称', 'name', copy ? p.name + ' · 副本' : p.name || '', { required: true, full: true, placeholder: '例如：正文模型、审稿模型' }) + providerFields(editing), async f => {
        const result = await api('models', { action: 'save_profile', id: copy ? null : id, expected_revision: revision, profile: { ...Object.fromEntries(f), clear_key: f.has('clear_key') } });
        acceptModelConfig(result);
        if (G.page === 'models') renderModels($('#main'));
        toast('API 连接已保存。');
    }, '保存连接', true, copy ? '复制地址、模型、单价与额度；为新连接填写密钥后使用。' : '每组连接独立保存地址、密钥、模型、单价和输出额度。');
}
async function setDefaultModel(id) {
    const result = await api('models', { action: 'set_routes', expected_revision: G.provider.revision ?? 0, default_profile_id: id, routes: G.provider.routes || {} });
    acceptModelConfig(result);
    if (G.page === 'models') renderModels($('#main'));
    toast('默认 API 已切换，单独指定的工作保持原分配。');
}
function deleteModelProfile(id) {
    const p = byId(modelProfiles(), id); if (!p) return;
    const others = modelProfiles().filter(p => p.id !== id), revision = G.provider.revision ?? 0;
    openModal('删除 API 连接', `<p>删除「${h(p.name)}」。已有正文与调用记录保留。</p>${others.length ? selectField('由哪个 API 接替它的工作', 'replacement_id', options(others.map(x => [x.id, x.name]), others[0].id)) : '<p class="mt subtle">删除后可重新添加 API。</p>'}`, async f => {
        acceptModelConfig(await api('models', { action: 'delete_profile', id, expected_revision: revision, replacement_id: f.get('replacement_id') }));
        if (G.page === 'models') renderModels($('#main'));
        toast('API 连接已删除。');
    }, '删除连接');
}
async function connectCodex() {
    const result = await api('models', {action:'connect_codex', expected_revision:G.provider.revision ?? 0});
    acceptModelConfig(result);
    if (G.page === 'models') renderModels($('#main'));
    toast('Codex 已连接，可设为默认或分配到指定工作。');
}
function providerFields(p = G.provider) {
    if (p.transport === 'codex_cli') return `<input type="hidden" name="transport" value="codex_cli"><p class="source-line">使用本机 Codex 的 ChatGPT 登录。调用计入账户用量，App 记录 token；输出额度由 Codex 管理。</p><div class="form-grid">${field('模型名称','model',p.model||'',{required:true})}${selectField('思考强度','reasoning_effort',options([['low','低'],['medium','中'],['high','高'],['xhigh','更高']],p.reasoning_effort||'high'))}${field('等待时间（秒）','request_timeout_seconds',p.request_timeout_seconds||1800,{type:'number',min:1,required:true})}${field('网络重试次数','network_retry_limit',p.network_retry_limit??3,{type:'number',min:0,step:1})}${field('审核重试次数','review_retry_limit',p.review_retry_limit??3,{type:'number',min:0,step:1})}${field('修改重试次数','repair_retry_limit',p.repair_retry_limit??3,{type:'number',min:0,step:1})}${field('格式重试次数','output_retry_limit',p.output_retry_limit??3,{type:'number',min:0,step:1})}</div>`;

    const taskTokens = [
        ['planning_max_output_tokens', '剧情规划与续写细纲'], ['writing_max_output_tokens', '章节写作'], ['rewriting_max_output_tokens', '章节重写'],
        ['review_max_output_tokens', '模型审核'], ['idea_max_output_tokens', '整套构思'],
        ['field_max_output_tokens', '单项构思（书名、题材、主题、冲突）'], ['analysis_max_output_tokens', '样本学习']
    ];
    const parameterField = selectField('输出额度参数', 'output_token_parameter', options([['auto', '自动（按服务地址选择）'], ['max_completion_tokens', 'max_completion_tokens（OpenAI 新接口）'], ['max_tokens', 'max_tokens（传统兼容接口）']], p.output_token_parameter || 'auto'), true);
    return `<div class="form-grid">${field('API 基础地址', 'base_url', p.base_url || '', { required: true, full: true, placeholder: 'https://服务商地址/v1' })}${field('模型名称', 'model', p.model || '', { required: true })}${field('API 密钥', 'api_key', '', { type: 'password', placeholder: p.has_key ? '已保存，留空沿用' : '填写服务商密钥' })}${parameterField}<p class="source-line full-width">自动模式下，OpenAI 官方地址使用 max_completion_tokens；其他兼容服务使用 max_tokens。可按服务商要求手动选择。</p>${field('输入单价 / 百万 token', 'input_price', p.input_price ?? '', { type: 'number', min: 0 })}${field('缓存输入单价 / 百万 token', 'cached_input_price', p.cached_input_price ?? '', { type: 'number', min: 0, help: '留空时，缓存输入按普通输入单价保守估算；填写后按缓存单价计费。' })}${field('输出单价 / 百万 token', 'output_price', p.output_price ?? '', { type: 'number', min: 0 })}${field('审核自动重试次数（引用 / 格式 / 分类 / 结论）', 'review_retry_limit', p.review_retry_limit ?? 2, { type: 'number', min: 0, step: 1, required: true, help: '引用、格式、问题分类或结论矛盾无法本地修复时，保留正文并重新审核。0 为关闭，重审调用计入原批次预算。' })}${field('修改结果自动重试次数', 'repair_retry_limit', p.repair_retry_limit ?? 3, { type: 'number', min: 0, step: 1, required: true, help: '修改结果的原句定位、问题覆盖或 JSON 格式有误时，保留原稿并重试本轮修改。默认 3 次，0 为关闭；所有尝试计入原任务预算。' })}${field('生成格式自动重试次数（正文 / 章节规划 / 整章重写）', 'output_retry_limit', p.output_retry_limit ?? 3, { type: 'number', min: 0, step: 1, required: true, help: '先尝试恢复完整响应；无法恢复时带着错误重试当前步骤。默认 3 次，0 为关闭；次数可自行设定，所有尝试计入原任务预算。' })}${field('请求等待时间（秒）', 'request_timeout_seconds', p.request_timeout_seconds ?? 600, { type: 'number', min: 0.1, step: 'any', required: true, help: '默认 600 秒（10 分钟），用于本连接所有任务的连接与响应读取。生成较慢时可调长。' })}${field('网络自动重试次数', 'network_retry_limit', p.network_retry_limit ?? 2, { type: 'number', min: 0, step: 1, required: true, help: '连接中断、超时或服务暂时不可用时，重试当前章节步骤或新建作品的同一次构思。0 为关闭；未返回用量的请求按预算预留暂记为估算费用。' })}${field('网络重试间隔（秒）', 'network_retry_delay', p.network_retry_delay ?? 3, { type: 'number', min: 0, step: 'any', required: true, help: '每次重试都检查本次任务的剩余预算；章节任务在等待期间可暂停或取消。' })}${field('连接默认最大输出 token', 'max_output_tokens', p.max_output_tokens ?? 6000, { type: 'number', min: 1, step: 1, required: true, full: true, help: '按服务商支持的输出额度填写正整数；应用不设固定上限。实际用量在任务结束后记录。' })}<div class="full-width"><h3>各任务的输出 token</h3><p class="subtle mt8 mb">可以分别填写；留空时沿用本连接默认值。单独设置可高于或低于本连接默认值。</p><div class="form-grid">${taskTokens.map(([key, label]) => field(label, key, p[key] ?? '', { type: 'number', min: 1, step: 1, placeholder: '沿用连接 ' + num(p.max_output_tokens ?? 6000) })).join('')}</div></div><div class="form-field full-width"><label class="checkbox-row"><input type="checkbox" name="clear_key">清除已保存的密钥</label></div></div>`;
}
function modelSettings(returnTo = null) {
    // Keep any typed book settings while the connection dialog is open.
    const saved = returnTo === 'new-project' ? Object.fromEntries(new FormData($('#modal-form'))) : null;
    const savedIdea = returnTo === 'new-project' ? G.idea : null;
    if (saved) bookToReturn = { fields: saved, idea: savedIdea };
    const revision = G.provider.revision;
    openModal('编辑默认 API', field('连接名称', 'name', G.provider.name || '默认连接', { required: true }) + providerFields() + '<div class="mt">' + btn('管理全部 API 与任务分工', 'model-manager') + '</div>', async (f) => {
        acceptModelConfig(await api('provider', { ...Object.fromEntries(f), clear_key: f.has('clear_key'), ...(revision == null ? {} : { expected_revision: revision }) }));
        toast('模型配置已保存。');
        if (returnTo === 'new-project') {
            returnToBook();
            return false;
        }
        renderShell();
    }, '保存模型配置', false, '填写支持 Chat Completions 的服务地址、模型和单价。任务未单独分配时沿用默认连接。各连接单价请使用同一种币种。');
}
return { connectCodex, MODEL_TASKS, taskConnection, taskConfigured, modelRouteSummary, openModelManager, renderModels, saveModelRoutes, editModelProfile, setDefaultModel, deleteModelProfile, providerFields, modelSettings, acceptModelConfig, returnToBook };
}
