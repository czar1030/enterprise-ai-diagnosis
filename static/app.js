const state = {
  sessionId: null,
  currentQuestion: null,
  step: 0,
  startedAt: null,
  timer: null,
  samples: [],
  knowledge: [],
  knowledgeFilter: 'all',
  materials: [],
  selectedUploadAnswer: '',
};

const TOTAL_QUESTIONS = 10;

const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => [...document.querySelectorAll(selector)];

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>'"]/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;' }[char]));
}

const knowledgeCategoryById = {
  'mckinsey-genai-economic-2023': '经营价值与转型',
  'mckinsey-state-ai-2025': '规模化与组织',
  'wef-future-jobs-2025': '规模化与组织',
  'stanford-ai-index-2025': '经营价值与转型',
  'pwc-ai-jobs-barometer-2024': '规模化与组织',
  'microsoft-work-trend-index-2024': '规模化与组织',
  'deloitte-genai-enterprise-2024': '经营价值与转型',
  'ibm-ai-adoption-2023': '经营价值与转型',
  'accenture-genai-2023': '经营价值与转型',
  'state-council-ai-plan-2017': '战略与政策',
};

function sourceCategory(source) {
  return knowledgeCategoryById[source.id] || source.category || '治理与风险底座';
}

function icons() {
  if (window.lucide) window.lucide.createIcons({ attrs: { 'stroke-width': 1.8 } });
}

function toast(message) {
  const node = $('#toast');
  node.textContent = message;
  node.classList.add('show');
  window.clearTimeout(toast.timer);
  toast.timer = window.setTimeout(() => node.classList.remove('show'), 2800);
}

function setTheme(theme) {
  document.body.dataset.theme = theme;
  localStorage.setItem('diagnosis-theme', theme);
}

function addMessage(role, content, meta = '') {
  const row = document.createElement('div');
  row.className = `message-row ${role}`;
  row.innerHTML = `<div class="message-avatar"><i data-lucide="${role === 'assistant' ? 'sparkles' : 'user-round'}"></i></div><div class="message-bubble">${escapeHtml(content)}${meta ? `<span class="question-meta">${escapeHtml(meta)}</span>` : ''}</div>`;
  $('#chatMessages').appendChild(row);
  $('#chatMessages').scrollTop = $('#chatMessages').scrollHeight;
  icons();
}

function setProgress(step, done = false) {
  const current = done ? TOTAL_QUESTIONS : Math.min(TOTAL_QUESTIONS, step + 1);
  $('#progressText').textContent = `${current} / ${TOTAL_QUESTIONS}`;
  $('#progressValue').style.width = `${done ? 100 : Math.max(10, (current / TOTAL_QUESTIONS) * 100)}%`;
}

function formatBytes(bytes) {
  const size = Number(bytes || 0);
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / 1024 / 1024).toFixed(1)} MB`;
}

function materialRowHtml(material) {
  const href = `/api/sessions/${encodeURIComponent(state.sessionId)}/materials/${encodeURIComponent(material.id)}`;
  return `<div class="material-row"><div class="material-file"><i data-lucide="file-check-2"></i><span><strong>${escapeHtml(material.filename)}</strong><small>${formatBytes(material.size)} · 脱敏 ${escapeHtml(material.redaction_count)} 处</small></span></div><a href="${href}" download title="下载脱敏副本"><i data-lucide="download"></i><span>脱敏副本</span></a></div>`;
}

function renderMaterialStatus() {
  const list = $('#materialList');
  if (!list) return;
  list.innerHTML = state.materials.length ? state.materials.map(materialRowHtml).join('') : '<div class="material-empty">尚未添加资料，可直接继续回答。</div>';
  const count = $('#materialCount');
  if (count) count.textContent = state.materials.length ? `已处理 ${state.materials.length} 份` : '可选上传';
  icons();
}

async function uploadMaterials() {
  const input = $('#materialFiles');
  if (!input || !input.files.length || !state.sessionId) {
    toast('请选择 TXT、Markdown、CSV、JSON 或 DOCX 文件');
    return false;
  }
  const button = $('#uploadMaterials');
  if (button) { button.disabled = true; button.innerHTML = '<i data-lucide="loader-circle"></i>正在脱敏'; icons(); }
  const form = new FormData();
  [...input.files].forEach((file) => form.append('files', file));
  try {
    const response = await fetch(`/api/sessions/${state.sessionId}/materials`, { method: 'POST', body: form });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || '资料处理失败');
    state.materials = [...state.materials, ...(payload.materials || [])];
    input.value = '';
    renderMaterialStatus();
    toast(payload.message || '资料已完成脱敏');
    return true;
  } catch (error) {
    toast(error.message);
    return false;
  } finally {
    if (button) { button.disabled = false; button.innerHTML = '<i data-lucide="shield-check"></i>先脱敏资料'; icons(); }
  }
}

async function submitUploadAnswer() {
  if (!state.selectedUploadAnswer) {
    toast('请先选择这次项目的数据情况');
    return;
  }
  const input = $('#materialFiles');
  if (input?.files.length && !(await uploadMaterials())) return;
  submitAnswer(state.selectedUploadAnswer);
}

function renderUploadQuestion(question) {
  const control = $('#composerControl');
  const topic = question.data_topic || '本项目相关资料';
  control.innerHTML = `<div class="answer-options">${question.options.map((item) => `<button class="answer-option" data-answer="${escapeHtml(item)}" aria-pressed="false">${escapeHtml(item)}</button>`).join('')}</div><div class="material-upload"><div class="material-upload-head"><div><strong>本次项目数据：${escapeHtml(topic)}</strong><span>可上传一份已脱敏资料，帮助诊断智能体核对真实业务情况</span></div><span id="materialCount" class="material-count">可选上传</span></div><div class="material-upload-controls"><label class="material-picker"><i data-lucide="paperclip"></i><span>选择资料</span><input id="materialFiles" type="file" multiple accept=".txt,.md,.csv,.json,.docx"></label><button id="uploadMaterials" class="material-upload-button" type="button"><i data-lucide="shield-check"></i>先脱敏资料</button></div><div class="material-upload-note"><i data-lucide="info"></i><span>建议上传与本项目对应的工单、客流量、订单、报价、SOP或培训资料。脱敏规则不是法律合规保证，请下载副本人工核对。</span></div><div id="materialList" class="material-list"></div></div><button id="continueUploadAnswer" class="continue-answer" type="button">继续回答</button>`;
  state.selectedUploadAnswer = '';
  $$('.answer-option').forEach((button) => button.addEventListener('click', () => {
    state.selectedUploadAnswer = button.dataset.answer;
    $$('.answer-option').forEach((item) => { item.classList.toggle('selected', item === button); item.setAttribute('aria-pressed', item === button ? 'true' : 'false'); });
  }));
  $('#uploadMaterials').addEventListener('click', uploadMaterials);
  $('#continueUploadAnswer').addEventListener('click', submitUploadAnswer);
  renderMaterialStatus();
  icons();
}

function renderQuestion(question, step) {
  state.currentQuestion = question;
  state.step = step;
  setProgress(step);
  const control = $('#composerControl');
  if (question.type === 'choice_upload') {
    renderUploadQuestion(question);
  } else if (question.type === 'choice') {
    control.innerHTML = `<div class="answer-options">${question.options.map((item) => `<button class="answer-option" data-answer="${escapeHtml(item)}">${escapeHtml(item)}</button>`).join('')}</div>`;
    $$('.answer-option').forEach((button) => button.addEventListener('click', () => submitAnswer(button.dataset.answer)));
  } else {
    control.innerHTML = `<div class="answer-input-row"><input class="answer-input" id="answerInput" maxlength="120" placeholder="${escapeHtml(question.placeholder || '请输入')}" autocomplete="off"><button class="send-answer" id="sendAnswer" title="发送"><i data-lucide="arrow-up"></i></button></div>`;
    $('#sendAnswer').addEventListener('click', () => submitAnswer($('#answerInput').value));
    $('#answerInput').addEventListener('keydown', (event) => { if (event.key === 'Enter') submitAnswer(event.target.value); });
    window.setTimeout(() => $('#answerInput')?.focus(), 30);
  }
  icons();
}

async function submitAnswer(value) {
  const clean = String(value || '').trim();
  if (!clean || !state.currentQuestion || !state.sessionId) return;
  const question = state.currentQuestion;
  $$('.answer-option, #sendAnswer, #continueUploadAnswer').forEach((button) => { button.disabled = true; });
  addMessage('user', clean, `问题 ${String(state.step + 1).padStart(2, '0')}`);
  try {
    const response = await fetch(`/api/sessions/${state.sessionId}/answer`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ question_id: question.id, value: clean }) });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || '回答未保存');
    if (payload.done) {
      addMessage('assistant', '信息已收齐。我把现状、试点路径、工期与价格依据整理成一份报告。');
      setProgress(TOTAL_QUESTIONS, true);
      $('#reportStatus').textContent = '已生成 · 可下载';
      showReport(payload.report, $('#reportContent'));
      $('#reportEmpty').classList.add('hidden');
      $('#reportContent').classList.remove('hidden');
      $('#composer').innerHTML = `<div class="complete-composer"><span><i data-lucide="check-circle-2"></i> 诊断完成，建议带着报告和业务负责人一起评审。</span><button id="restartFromComplete">重新诊断</button></div>`;
      $('#restartFromComplete').addEventListener('click', startSession);
      icons();
      return;
    }
    addMessage('assistant', payload.question.label, payload.question.hint);
    renderQuestion(payload.question, payload.step);
  } catch (error) {
    toast(error.message);
    $$('.answer-option, #sendAnswer, #continueUploadAnswer').forEach((button) => { button.disabled = false; });
  }
}

function reportHtml(report, includeActions = true) {
  const recommendations = report.recommendations.map((item, index) => `<article class="rec-card"><div class="rec-title-row"><span class="rec-number">0${index + 1}</span><strong class="rec-title">${escapeHtml(item.title)}</strong><span class="value-chip">${escapeHtml(item.value_path || '价值待验证')}</span></div><div class="fit-line"><span>场景适配度</span><strong>${escapeHtml(item.fit_score || '待评估')}/100</strong><span>${escapeHtml(item.fit_reason || '')}</span></div>${item.data_basis ? `<div class="data-basis"><i data-lucide="database-zap"></i><span>${escapeHtml(item.data_basis)}</span></div>` : ''}<p>${escapeHtml(item.scenario)}</p><div class="value-box"><strong>价值假设</strong><span>${escapeHtml(item.value_hypothesis || '先用真实样本验证业务价值，再决定是否扩展。')}</span><strong>验收指标</strong><span>${escapeHtml((item.measures || []).join('、'))}</span></div><div class="rec-meta"><span>流程 ${escapeHtml(item.flow)}</span><span>牵头 ${escapeHtml(item.owner)}</span><span>工期 ${escapeHtml(item.duration)}</span><span class="price">${escapeHtml(item.price)}</span></div></article>`).join('');
  const timeline = report.timeline.map((item) => `<div class="timeline-row"><b>${escapeHtml(item.phase)}</b><span><strong>${escapeHtml(item.title)}</strong>${escapeHtml(item.detail)}</span></div>`).join('');
  const basis = (report.diagnosis_basis || []).map((item) => `<li>${escapeHtml(item)}</li>`).join('');
  const improvements = (report.improvement_areas || []).map((item) => `<li>${escapeHtml(item)}</li>`).join('');
  const valueCase = report.value_case || {};
  const sevenDayPlan = (report.seven_day_plan || []).map((item) => `<div class="validation-row"><b>${escapeHtml(item.day)}</b><span><strong>${escapeHtml(item.title)}</strong>${escapeHtml(item.detail)}</span></div>`).join('');
  const evidence = (report.evidence_to_collect || []).map((item) => `<li>${escapeHtml(item)}</li>`).join('');
  const pricingLogic = report.pricing_logic || [];
  const uploadedMaterials = report.uploaded_materials || [];
  const dataAnalysis = report.data_analysis || {};
  const dataAnalysisSection = `<div class="report-section"><div class="report-section-head"><h3>数据分析与引用</h3><span>08 / EVIDENCE</span></div>${dataAnalysis.record_count ? `<div class="data-analysis-summary"><strong>已分析 ${escapeHtml(dataAnalysis.files_analyzed || 0)} 份资料 · ${escapeHtml(dataAnalysis.record_count || 0)} 条结构化记录</strong><span>识别结果用于调整试点方向，引用仅用于定位样本，仍需业务负责人核对。</span></div>${(dataAnalysis.field_inventory || []).length ? `<div class="data-field-list"><div class="data-subhead">字段清单</div>${(dataAnalysis.field_inventory || []).map((item) => `<div class="data-field-row"><span>${escapeHtml(item.name)}</span><small>${escapeHtml(item.kind || 'text')} · 非空 ${escapeHtml(item.non_empty || 0)} · ${escapeHtml((item.files || []).join('、'))}</small></div>`).join('')}</div>` : ''}<div class="data-analysis-list">${(dataAnalysis.detected_types || []).map((item) => `<div class="data-analysis-row"><b>${escapeHtml(item.label)}</b><span>字段 ${escapeHtml((item.fields || []).join('、'))}</span><small>文件 ${escapeHtml((item.files || []).join('、'))}</small></div>`).join('')}</div>${(dataAnalysis.metrics || []).length ? `<div class="data-metric-list">${dataAnalysis.metrics.map((item) => `<div class="data-metric-row"><span>${escapeHtml(item.file)} / ${escapeHtml(item.field)}</span><b>平均 ${escapeHtml(item.average)} · 最小 ${escapeHtml(item.min)} · 最大 ${escapeHtml(item.max)}</b></div>`).join('')}</div>` : ''}<div class="data-citation-list">${(dataAnalysis.citations || []).slice(0, 12).map((item) => `<div class="data-citation-row"><span>${escapeHtml(item.file)} · 第 ${escapeHtml(item.record_number)} 条记录</span><b>${escapeHtml(item.field)}</b><small>${escapeHtml(item.value)}</small></div>`).join('')}</div>` : '<div class="material-report-empty">当前资料没有形成可解析的结构化记录，建议补充 CSV、JSON 或 Markdown 表格。</div>'}</div>`;
  const materialSection = `<div class="report-section"><div class="report-section-head"><h3>已上传资料</h3><span>07 / MATERIALS</span></div>${uploadedMaterials.length ? `<div class="material-report-note"><i data-lucide="shield-check"></i><span>以下资料已在本地完成脱敏并参与主题线索判断，原始文件未保存。请人工核对脱敏副本后再用于试点。</span></div><div class="material-report-list">${uploadedMaterials.map((material) => `<div class="material-report-row"><div><strong>${escapeHtml(material.filename)}</strong><span>${formatBytes(material.size)} · 脱敏 ${escapeHtml(material.redaction_count)} 处</span></div><a href="/api/sessions/${encodeURIComponent(report.session_id || state.sessionId)}/materials/${encodeURIComponent(material.id)}" download><i data-lucide="download"></i>下载脱敏副本</a></div>`).join('')}</div>` : '<div class="material-report-empty">本轮未上传企业资料，报告主要依据访谈回答和公开知识库。</div>'}</div>`;
  const actions = includeActions ? `<div class="report-actions"><a class="primary-button" href="/api/reports/${encodeURIComponent(report.id)}?download=1"><i data-lucide="download"></i>下载 Markdown</a><button class="secondary-button print-report"><i data-lucide="printer"></i>打印 / PDF</button></div>` : '';
  const sources = (report.sources || []).map((source) => `<li><a href="${escapeHtml(source.url)}" target="_blank" rel="noreferrer">${escapeHtml(source.title)}</a><span>${escapeHtml(source.issuer)} · ${escapeHtml(source.year)}</span></li>`).join('');
  return `<div class="report-topline"><div><div class="report-company">${escapeHtml(report.company_name)}</div><div class="report-industry">${escapeHtml(report.industry)}</div></div><div class="score-box"><strong>${escapeHtml(report.score)}</strong><span>诊断准备度 / 100</span></div></div><div class="readiness-chip"><i data-lucide="circle-check"></i>${escapeHtml(report.readiness)}</div><div class="decision-banner"><div><span>建议动作</span><strong>${escapeHtml(report.decision || '建议先补基础再试点')}</strong></div><div><span>依据可信度</span><strong>${escapeHtml(report.confidence || '中')}</strong></div><div><span>价值方向</span><strong>${escapeHtml(valueCase.path || '价值待验证')}</strong></div></div><div class="report-summary">${escapeHtml(report.summary)}</div><div class="report-section"><div class="report-section-head"><h3>现状判断</h3><span>01 / CURRENT</span></div><ul class="state-list">${report.current_state.map((item) => `<li>${escapeHtml(item)}</li>`).join('')}</ul></div><div class="report-section"><div class="report-section-head"><h3>判断依据与待加强</h3><span>02 / READINESS</span></div><div class="basis-grid"><div><strong>为什么这样判断</strong><ul class="state-list">${basis}</ul></div><div><strong>下一步先补什么</strong><ul class="state-list improvement-list">${improvements}</ul></div></div></div><div class="report-section"><div class="report-section-head"><h3>3 个可落地的智能体建议</h3><span>03 / AGENTS</span></div>${recommendations}</div><div class="report-section"><div class="report-section-head"><h3>7 天验证计划</h3><span>04 / VALIDATE</span></div><div class="validation-list">${sevenDayPlan}</div><div class="evidence-box"><strong>验证前需要准备</strong><ul class="state-list">${evidence}</ul></div></div><div class="report-section"><div class="report-section-head"><h3>工期与交付节奏</h3><span>05 / DELIVERY</span></div><div class="timeline-list">${timeline}</div></div><div class="report-section"><div class="report-section-head"><h3>价格依据与边界</h3><span>06 / BASIS</span></div><ul class="state-list">${report.pricing.concat(pricingLogic, report.guardrails).map((item) => `<li>${escapeHtml(item)}</li>`).join('')}</ul></div>${materialSection}${dataAnalysisSection}<div class="report-section"><div class="report-section-head"><h3>参考资料</h3><span>09 / SOURCES</span></div><ul class="source-list">${sources}</ul></div>${actions}`;
}

function showReport(report, target = $('#reportContent'), includeActions = true) {
  target.innerHTML = `<div class="report-content">${reportHtml(report, includeActions)}</div>`;
  target.querySelectorAll('.print-report').forEach((button) => button.addEventListener('click', () => window.print()));
  icons();
}

async function startSession() {
  state.materials = [];
  state.selectedUploadAnswer = '';
  $('#chatMessages').innerHTML = '';
  $('#reportEmpty').classList.remove('hidden');
  $('#reportContent').classList.add('hidden');
  $('#reportStatus').textContent = '等待对话完成';
  $('#composer').innerHTML = '<div class="composer-hint"><i data-lucide="lock-keyhole"></i>仅用于本次诊断，不上传外部服务</div><div class="composer-control" id="composerControl"></div>';
  addMessage('assistant', '你好，我是诊断台。接下来问你 10 个问题，覆盖业务、频次、资料、系统、风险、牵头人和 AI 采用情况。没有标准答案，按现场情况回答即可。');
  try {
    const response = await fetch('/api/sessions', { method: 'POST' });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || '无法创建诊断会话');
    state.sessionId = payload.session_id;
    state.startedAt = Date.now();
    window.clearInterval(state.timer);
    state.timer = window.setInterval(updateTimer, 1000);
    addMessage('assistant', payload.question.label, payload.question.hint);
    renderQuestion(payload.question, payload.step);
  } catch (error) {
    toast('请先启动本地服务：python server.py');
    addMessage('assistant', '暂时连不上本地服务。启动 server.py 后刷新页面即可开始诊断。');
  }
}

function updateTimer() {
  if (!state.startedAt) return;
  const seconds = Math.floor((Date.now() - state.startedAt) / 1000);
  const minutes = String(Math.floor(seconds / 60)).padStart(2, '0');
  $('#timer').textContent = `${minutes}:${String(seconds % 60).padStart(2, '0')}`;
}

function switchView(view) {
  $$('.nav-item').forEach((item) => item.classList.toggle('active', item.dataset.view === view));
  $$('.view').forEach((item) => item.classList.toggle('active', item.id === `view-${view}`));
  $('#crumbCurrent').textContent = view === 'diagnose' ? '快速诊断' : view === 'samples' ? '样例报告' : view === 'knowledge' ? '专业知识库' : '诊断方法';
  if (view === 'samples' && !state.samples.length) loadSamples();
  if (view === 'knowledge' && !state.knowledge.length) loadKnowledge();
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

async function loadSamples() {
  try {
    const response = await fetch('/api/samples');
    const payload = await response.json();
    state.samples = payload.reports || [];
    $('#sampleGrid').innerHTML = state.samples.map((report, index) => `<article class="sample-card"><div class="sample-card-top"><span class="sample-index">CASE / 0${index + 1}</span><span class="sample-score">${escapeHtml(report.score)}</span></div><h3>${escapeHtml(report.company_name)}</h3><div class="industry">${escapeHtml(report.industry)}</div><div class="sample-focus"><span>切入点</span><b>${escapeHtml(report.recommendations[0]?.title || '智能体试点')}</b></div><button class="sample-open" data-report-id="${escapeHtml(report.id)}">打开完整报告 <span>→</span></button></article>`).join('');
    $$('.sample-open').forEach((button) => button.addEventListener('click', () => openSample(button.dataset.reportId)));
    icons();
  } catch (error) { toast('样例报告加载失败'); }
}

function renderKnowledge() {
  const filtered = state.knowledgeFilter === 'all' ? state.knowledge : state.knowledge.filter((source) => sourceCategory(source) === state.knowledgeFilter);
  $('#knowledgeGrid').innerHTML = filtered.map((source) => `<article class="knowledge-card"><div class="knowledge-card-top"><span class="source-category">${escapeHtml(sourceCategory(source))}</span><span class="source-year">${escapeHtml(source.year)}</span></div><div class="source-tags">${source.tags.map((tag) => `<b>${escapeHtml(tag)}</b>`).join('')}</div><h3>${escapeHtml(source.title)}</h3><div class="source-issuer">${escapeHtml(source.issuer)} · ${escapeHtml(source.authority || '公开权威依据')}</div><p>${escapeHtml(source.scope)}</p><details class="knowledge-details"><summary>查看诊断用法</summary><div><strong>核心要求</strong><ul>${source.key_points.map((item) => `<li>${escapeHtml(item)}</li>`).join('')}</ul><strong>诊断核对</strong><ul>${source.diagnostic_checks.map((item) => `<li>${escapeHtml(item)}</li>`).join('')}</ul><strong>建议留存</strong><ul>${source.evidence.map((item) => `<li>${escapeHtml(item)}</li>`).join('')}</ul></div></details><a href="${escapeHtml(source.url)}" target="_blank" rel="noreferrer"><i data-lucide="external-link"></i>查看公开来源</a></article>`).join('');
  $$('.knowledge-filter').forEach((button) => button.classList.toggle('active', button.dataset.filter === state.knowledgeFilter));
  icons();
}

async function loadKnowledge() {
  try {
    const response = await fetch('/api/knowledge');
    const payload = await response.json();
    state.knowledge = payload.sources || [];
    renderKnowledge();
  } catch (error) { toast('专业知识库加载失败'); }
}

async function openSample(reportId) {
  const report = state.samples.find((item) => item.id === reportId);
  if (!report) return;
  const detail = $('#sampleDetail');
  detail.classList.remove('hidden');
  detail.innerHTML = `<div class="panel-header" style="margin: -25px -25px 20px;"><div class="panel-title"><div class="report-icon"><i data-lucide="file-chart-column"></i></div><div><strong>完整样例报告</strong><span>${escapeHtml(report.company_name)}</span></div></div><button class="icon-button subtle close-sample" title="关闭"><i data-lucide="x"></i></button></div>`;
  const holder = document.createElement('div');
  showReport(report, holder);
  detail.appendChild(holder);
  detail.querySelector('.close-sample').addEventListener('click', () => detail.classList.add('hidden'));
  detail.scrollIntoView({ behavior: 'smooth', block: 'start' });
  icons();
}

function initNav() {
  $$('.nav-item').forEach((button) => button.addEventListener('click', () => switchView(button.dataset.view)));
  $('#openMethod').addEventListener('click', () => switchView('method'));
  $('#themeToggle').addEventListener('click', () => setTheme(document.body.dataset.theme === 'dark' ? 'light' : 'dark'));
  $('#resetSession').addEventListener('click', startSession);
  $$('.knowledge-filter').forEach((button) => button.addEventListener('click', () => { state.knowledgeFilter = button.dataset.filter; renderKnowledge(); }));
}

document.addEventListener('DOMContentLoaded', () => {
  const params = new URLSearchParams(window.location.search);
  setTheme(params.get('theme') || localStorage.getItem('diagnosis-theme') || 'light');
  initNav();
  icons();
  startSession();
  const requestedView = params.get('view');
  if (requestedView === 'samples' || requestedView === 'knowledge' || requestedView === 'method') {
    window.setTimeout(() => switchView(requestedView), 250);
  }
  if (params.get('sample')) {
    window.setTimeout(async () => {
      switchView('samples');
      await loadSamples();
      openSample(params.get('sample'));
    }, 400);
  }
});
