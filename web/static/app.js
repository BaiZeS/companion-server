'use strict';

/* ======================= 基础 ======================= */
const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];
let token = localStorage.getItem('companion_token') || '';
const state = { cards: [], answered: 0, today: null, directions: [] };

const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

async function api(path, opts = {}) {
  const res = await fetch(path, {
    ...opts,
    headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token, ...(opts.headers || {}) },
  });
  const text = await res.text();
  let data = {};
  try { data = text ? JSON.parse(text) : {}; } catch { data = { raw: text }; }
  if (!res.ok) throw new Error(data.error || ('HTTP ' + res.status));
  return data;
}

function logEvent(kind, detail, chars) {
  api('/api/v1/behavior', { method: 'POST', body: JSON.stringify({ kind, detail, chars }) }).catch(() => {});
}

/* ======================= 名字 ======================= */
function applyName() {
  const n = localStorage.getItem('mentor_name') || '知夏';
  $$('[data-name]').forEach(el => el.textContent = n);
  $$('[data-name-say]').forEach(el => el.textContent = n + '说');
  $$('[data-initial]').forEach(el => el.textContent = n.slice(0, 1));
  const row = $('#nameRow'); if (row) row.textContent = '现在叫：' + n;
  document.title = n + ' · 成长学姐';
}
async function renameMentor() {
  const cur = localStorage.getItem('mentor_name') || '知夏';
  const v = prompt('你想叫她什么？', cur);
  if (v === null) return;
  const n = v.trim().slice(0, 6) || '知夏';
  localStorage.setItem('mentor_name', n);
  applyName();
  logEvent('rename', '称呼：' + cur + ' → ' + n);
}

/* ======================= 路由 ======================= */
function go(name) {
  ['today','plan','research','chat','profile','behavior','more'].forEach(id => {
    const el = document.getElementById(id); if (el) el.hidden = id !== name;
  });
  $$('[data-go]').forEach(el => el.classList.toggle('on', el.dataset.go === name));
  window.scrollTo({ top: 0 });
  if (name === 'today') loadToday();
  if (name === 'plan') loadPlan();
  if (name === 'research') { loadDaily(); loadResearch(); loadPending(); loadSources(); }
  if (name === 'chat' && !state.started) startChat();
  if (name === 'profile') loadProfile();
  if (name === 'behavior') loadBehavior();
}
$$('[data-go]').forEach(el => el.addEventListener('click', () => go(el.dataset.go)));

/* ======================= 启动 ======================= */
async function boot() {
  applyName();
  if (!token) { $('#gate').hidden = false; $('#app').hidden = true; return; }
  try {
    const st = await api('/api/v1/state');
    $('#gate').hidden = true; $('#app').hidden = false;
    greet(st);
    await loadSettings();
    if (st.onboarded) { go('today'); await loadToday(); }
    else { go('chat'); }
  } catch (e) {
    localStorage.removeItem('companion_token');
    token = '';
    $('#gate').hidden = false; $('#app').hidden = true;
    $('#gateMsg').textContent = '邀请码无效，请重新输入。';
  }
}

let gateMode = 'login';
const GATE_TEXT = {
  login: { btn: '进来', msg: '用户名或密码不对。', ph: '密码' },
  register: { btn: '注册并进来', msg: '注册失败：', ph: '密码（至少 8 位）' }
};

$$('.gtab').forEach(b => b.onclick = () => {
  gateMode = b.dataset.tab;
  $$('.gtab').forEach(x => x.classList.toggle('on', x === b));
  $('#gateBtn').textContent = GATE_TEXT[gateMode].btn;
  $('#password').placeholder = GATE_TEXT[gateMode].ph;
  $('#password').autocomplete = gateMode === 'login' ? 'current-password' : 'new-password';
  $('#gateMsg').textContent = '';
});

$('#gateForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  const username = $('#username').value.trim();
  const password = $('#password').value;
  if (!username || !password) { $('#gateMsg').textContent = '两项都要填。'; return; }
  const url = gateMode === 'login' ? '/api/v1/auth/login' : '/api/v1/auth/register';
  try {
    const r = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password })
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || d.message || GATE_TEXT[gateMode].msg);
    token = d.token;
    localStorage.setItem('companion_token', token);
    localStorage.setItem('companion_user', d.user_id || username);
    await boot();
  } catch (err) {
    $('#gateMsg').textContent = String(err.message || GATE_TEXT[gateMode].msg);
  }
});

function greet(st) {
  const h = (st && typeof st.hour === 'number') ? st.hour : new Date().getHours();
  $('#greetTitle').textContent = h < 6 ? '还没睡' : h < 11 ? '早上好' : h < 14 ? '中午好' : h < 18 ? '下午好' : '晚上好';
  const d = new Date();
  $('#todayDate').textContent = (st && st.date_label)
    || `${d.getMonth()+1} 月 ${d.getDate()} 日 · 周${'日一二三四五六'[d.getDay()]}`;
}

/* ======================= 今天 ======================= */
async function loadToday() {
  try {
    const d = await api('/api/v1/today');
    state.today = d.current;
    state.week = d.week || [];
    renderTask(d.current, d.candidates || []);
    renderWeek(state.week);
    renderFacts();
    loadReviews();
  } catch (e) { $('#taskTitle').textContent = '读取失败：' + e.message; }
}

function renderTask(cur, cands) {
  const hero = $('#hero');
  hero.classList.remove('done', 'rest');
  if (cur) {
    $('#taskTitle').textContent = cur.title;
    $('#taskWhy').textContent = cur.why || '';
    $('#taskCost').textContent = cur.cost || '—';
    $('#taskVerify').textContent = cur.verify_by || '—';
    $('#taskDue').textContent = cur.due ? ' · 截止：' + cur.due : '';
    const chip = $('#taskChip');
    chip.textContent = cur.source === 'own' ? '你自己写的' : '我建议的';
    chip.className = 'chip ' + (cur.source === 'own' ? 'mine' : 'rec');
    renderBasis(cur.basis);
    if (cur.status === 'done') hero.classList.add('done');
    if (cur.status === 'rest') hero.classList.add('rest');
  } else if (cands.length) {
    const t = cands[0];
    $('#taskTitle').textContent = t.title;
    $('#taskWhy').textContent = t.why;
    $('#taskCost').textContent = t.cost;
    $('#taskVerify').textContent = t.verify;
    $('#taskDue').textContent = ' · 截止：' + t.due;
    $('#taskChip').textContent = '我建议的';
  }
  $('#swapList').innerHTML = cands.map(c => `
    <button class="swap-item" data-pick="${esc(c.id)}">
      <div class="t"><b>${esc(c.title)}</b><span>${esc(c.cost)} · 完成定义：${esc(c.done_def || '')}</span></div>
      <span class="go">选这件</span>
    </button>`).join('');
  $$('#swapList [data-pick]').forEach(b => b.addEventListener('click', () => pickTask(b.dataset.pick)));
}

function renderBasis(basis) {
  const box = $('#taskBasis');
  if (!box) return;
  if (!basis || !basis.claim) { box.hidden = true; box.textContent = ''; return; }
  const when = basis.valid_from ? '（' + basis.valid_from + '）' : '';
  box.hidden = false;
  box.textContent = '依据：' + basis.claim + when;
}

function renderFacts(cands) {
  api('/api/v1/profile/entries').then(d => {
    const rows = (d.entries || []).filter(e => e.value && e.value !== '未填').slice(0, 4);
    $('#facts').innerHTML = rows.map(e => `<div class="fact"><span>${esc(e.label)}</span><b>${esc(e.value)}</b></div>`).join('')
      || '<p class="empty">还没有档案，先聊八题。</p>';
    state.entries = d.entries || [];
  }).catch(() => {});
}

function openSwap() { $('#swap').hidden = false; }
function closeSwap() { $('#swap').hidden = true; }

async function pickTask(taskId) {
  try {
    const r = await api('/api/v1/today/pick', { method: 'POST', body: JSON.stringify({ task_id: taskId }) });
    closeSwap();
    logEvent('pick_task', r.task.title);
    await loadToday();
    botSay('好，那就这件。这是你挑的，我不劝。做完跟我说说管不管用。');
  } catch (e) { alert(e.message); }
}

async function pickOwn() {
  const v = $('#ownTask').value.trim();
  if (!v) return;
  try {
    const r = await api('/api/v1/today/pick', { method: 'POST', body: JSON.stringify({ own_text: v }) });
    $('#ownTask').value = '';
    closeSwap();
    logEvent('pick_task', '自己写：' + r.task.title);
    await loadToday();
    botSay('记下了。这件你自己定，截止日我给了 7 天。');
  } catch (e) { alert(e.message); }
}

async function markDone() { await setTaskStatus('done', 'task_done'); }
async function markRest() { await setTaskStatus('rest', 'task_rest'); }

async function setTaskStatus(status, kind) {
  if (!state.today) { await loadToday(); }
  const cur = state.today;
  if (cur) {
    try {
      await api('/api/v1/today/status', { method: 'POST', body: JSON.stringify({ task_id: cur.id, status }) });
      logEvent(kind, cur.title);
    } catch (e) {
      toast('这次没存上：' + e.message + '，再点一次');
      return;
    }
  }
  $('#hero').classList.add(status === 'done' ? 'done' : 'rest');
  setTimeout(loadToday, 600);
  toast(status === 'done'
    ? '做完了，明天换一件新的'
    : '挪到明天了，不催你');
}

function quickSend() {
  const el = $('#quickInput'); const v = el.value.trim();
  if (!v) return; el.value = '';
  go('chat');
  setTimeout(() => { meSay(v); sendToMentor(v); }, 300);
}

/* ======================= 背景调研 ======================= */
async function loadResearch() {
  const box = $('#rthemes');
  if (!box) return;
  try {
    const d = await api('/api/v1/research');
    renderResearch(d);
  } catch (e) {
    $('#rsum').innerHTML = `<div class="rstat"><b>—</b><span>${esc(e.message)}</span></div>`;
  }
}

async function loadPending() {
  const box = $('#pendingList');
  if (!box) return;
  try {
    const d = await api('/api/v1/ingest/pending');
    const items = d.items || [];
    if (!items.length) {
      box.innerHTML = '<div class="pscore">没有待核的条目。</div>';
      return;
    }
    box.innerHTML = items.map(it => `
      <div class="pend">
        <div class="ptitle">${esc(it.title)}
          <div class="pscore">两次评分 ${it.score1} / ${it.score2}（均分 ${it.score_avg}，线 ${d.keep_score}）</div>
        </div>
        <div class="sops">
          <button class="mini" onclick="resolvePending('${esc(it.fp)}', true)">留下</button>
          <button class="mini" onclick="resolvePending('${esc(it.fp)}', false)">丢掉</button>
        </div>
      </div>`).join('');
  } catch (e) {
    box.innerHTML = `<div class="pscore">读取失败：${esc(e.message)}</div>`;
  }
}

async function resolvePending(fp, keep) {
  try {
    await api('/api/v1/ingest/pending', { method: 'POST', body: JSON.stringify({ fp, keep }) });
    await loadPending();
    await loadResearch();
    await loadDaily();
  } catch (e) { alert(e.message); }
}

async function loadSources() {
  const box = $('#srcList');
  if (!box) return;
  try {
    const d = await api('/api/v1/sources');
    box.innerHTML = `<div class="srcbox">${(d.sources || []).map(s => `
      <div class="srcline ${s.enabled ? '' : 'off'}">
        <div>
          <div class="sname">${esc(s.name)} <span class="rmeta">${esc(s.kind === 'rss' ? 'RSS' : '列表页')} · ${esc(s.level)}${s.builtin ? ' · 内置' : ''}</span></div>
          <div class="surl">${esc(s.url)}${s.last_error ? ' · 上次失败：' + esc(s.last_error.slice(0, 30)) : ''}</div>
        </div>
        <div class="sops">
          <button class="mini" onclick="testSource('${esc(s.id)}')">试抓</button>
          <button class="mini" onclick="toggleSource('${esc(s.id)}', ${s.enabled ? 'false' : 'true'})">${s.enabled ? '停用' : '启用'}</button>
          ${s.builtin ? '' : `<button class="mini" onclick="removeSource('${esc(s.id)}')">删除</button>`}
        </div>
      </div>`).join('') || '<div class="surl">还没有订阅源</div>'}</div>`;
  } catch (e) {
    box.innerHTML = `<div class="surl">读取失败：${esc(e.message)}</div>`;
  }
}

function srcCollect() {
  const kind = $('#srcKind').value;
  const focus = $('#srcFocus').value.split(/[,，\s]+/).filter(Boolean);
  return {
    name: $('#srcName').value.trim(),
    url: $('#srcUrl').value.trim(),
    kind,
    level: $('#srcLevel').value,
    focus_kw: focus,
    link_re: kind === 'list' ? $('#srcRule').value.trim() : ''
  };
}

async function testSourceDraft() {
  const p = srcCollect();
  $('#srcMsg').textContent = '正在试抓…';
  try {
    const r = await api('/api/v1/sources', { method: 'POST', body: JSON.stringify({ action: 'test', ...p }) });
    $('#srcMsg').textContent = r.ok
      ? `抓到 ${r.items} 条，例如：${(r.sample || []).slice(0, 2).join(' / ')}`
      : `没抓到内容：${r.error}`;
  } catch (e) { $('#srcMsg').textContent = e.message; }
}

async function addSource() {
  const p = srcCollect();
  if (!p.name || !p.url) { $('#srcMsg').textContent = '名字和链接都要填。'; return; }
  try {
    await api('/api/v1/sources', { method: 'POST', body: JSON.stringify({ action: 'add', ...p }) });
    $('#srcMsg').textContent = '加好了，下次采集就会带上。';
    $('#srcName').value = ''; $('#srcUrl').value = ''; $('#srcFocus').value = '';
    await loadSources();
  } catch (e) { $('#srcMsg').textContent = e.message; }
}

async function testSource(id) {
  try {
    const r = await api('/api/v1/sources', { method: 'POST', body: JSON.stringify({ action: 'test', id }) });
    alert(r.ok ? `抓到 ${r.items} 条：\n${(r.sample || []).join('\n')}` : `抓取失败：${r.error}`);
  } catch (e) { alert(e.message); }
}

async function toggleSource(id, enable) {
  try {
    await api('/api/v1/sources', { method: 'POST', body: JSON.stringify({ action: enable ? 'enable' : 'disable', id }) });
    await loadSources();
  } catch (e) { alert(e.message); }
}

async function removeSource(id) {
  if (!confirm('删掉这个订阅源？')) return;
  try {
    await api('/api/v1/sources', { method: 'POST', body: JSON.stringify({ action: 'delete', id }) });
    await loadSources();
  } catch (e) { alert(e.message); }
}

async function loadDaily() {
  const box = $('#rdaily');
  if (!box) return;
  try {
    const d = await api('/api/v1/ingest/status');
    renderDaily(d);
  } catch (e) {
    box.innerHTML = `<div class="rd-line">今日更新读取失败：${esc(e.message)}</div>`;
  }
}

function renderDaily(d) {
  const box = $('#rdaily');
  const t = d.today || {};
  const b = d.budget || {};
  const cards = d.today_cards || [];
  const last = d.last_run ? d.last_run.slice(5, 16).replace('T', ' ') : '还没跑过';
  box.innerHTML = `
    <div class="rd-head">
      <b>今日更新</b>
      <span>上次采集 ${esc(last)}</span>
    </div>
    <div class="rd-line">
      新入库 ${t.kept || 0} 条，未过线 ${t.dropped || 0} 条；今天还能入库 ${b.cards_left ?? '—'} 条。
      ${t.kept ? '' : '（今天没有够格的新信息，这一栏空着是正常的）'}
    </div>
    ${cards.length ? `<ul class="rd-new">${cards.map(c => `
      <li><span class="rlvl ${esc(c.level || 'E3')}">${esc(c.level || '—')}</span>${esc(c.claim)}
        <span class="rmeta">评分 ${c.score_avg}</span></li>`).join('')}</ul>` : ''}
    <div class="rd-act">
      <button class="mini" onclick="runIngest()">现在采一次</button>
      <button class="mini" onclick="feedOne()">投一条给我</button>
    </div>`;
}

async function runIngest() {
  const box = $('#rdaily');
  box.querySelector('.rd-act').innerHTML = '<span class="rd-line">正在抓取和评分，可能要一两分钟…</span>';
  try {
    const r = await api('/api/v1/ingest/run', { method: 'POST', body: '{}' });
    if (r.error) throw new Error(r.error);
    await loadDaily();
    await loadResearch();
  } catch (e) {
    alert(e.message);
    await loadDaily();
  }
}

async function feedOne() {
  const url = prompt('粘一个链接（或直接点取消，改为贴文字）：');
  let payload = {};
  if (url && url.trim()) {
    payload = { url: url.trim() };
  } else {
    const text = prompt('把信息正文贴进来：');
    if (!text) return;
    payload = { text };
  }
  try {
    const r = await api('/api/v1/ingest/feed', { method: 'POST', body: JSON.stringify(payload) });
    if (r.status === 'kept') alert(`已入库（评分 ${r.score}）：\n${r.claim}`);
    else if (r.status === 'dup') alert('这条已经收过了。');
    else if (r.status === 'budget') alert('今天的入库额度用完了。');
    else alert(`没到入库线（评分 ${r.score}），已记下但不展示。`);
    await loadDaily();
    await loadResearch();
  } catch (e) { alert(e.message); }
}

function renderResearch(d) {
  const c = d.coverage || {};
  $('#rsum').innerHTML = [
    ['证据条目', c.cards ?? '—', '知识库里已核验的卡片'],
    ['来源', c.sources ?? '—', '原始出处数量'],
    ['官方一级', (c.by_level && c.by_level.E1) ?? 0, 'E1：官方或原始数据'],
  ].map(([label, n, note]) =>
    `<div class="rstat"><b>${n}</b><span>${esc(label)} · ${esc(note)}</span></div>`).join('');

  $('#rthemes').innerHTML = (d.themes || []).map(t => `
    <div class="rtheme">
      <h3>${esc(t.name)}</h3>
      <p class="rdesc">${esc(t.desc)}</p>
      <ul class="rlist">${t.cards.map(card => {
        const src = (card.sources || [])[0];
        const srcTxt = src && src.name ? `· ${esc(src.name)}` : '';
        return `<li><span class="rlvl ${esc(card.evidence_level)}">${esc(card.evidence_level)}</span>${esc(card.claim)}
          <span class="rmeta">${esc(card.valid_from || '')} ${srcTxt}</span></li>`;
      }).join('')}</ul>
    </div>`).join('') || '<div class="rtheme"><p class="rdesc">还没有可展示的背景数据。</p></div>';

  const evs = d.evidence || [];
  $('#revList').innerHTML = evs.length ? evs.map(e => `
    <div class="rev">
      <h4>${esc(e.name)}</h4>
      <p class="rfit">${esc(e.fit || '')}</p>
      ${(e.evidence || []).length
        ? `<ul>${e.evidence.map(x =>
            `<li><span class="rlvl ${esc(x.level || 'E4')}">${esc(x.level || '—')}</span>${esc(x.claim)}
             <span class="rmeta">${esc(x.valid_from || '')}</span></li>`).join('')}</ul>`
        : '<p class="none">这条方向目前没有直接证据，属于结构性判断。我在发展规划里也标了「证据不足」。</p>'}
    </div>`).join('') : '<p class="none">还没有生成方向，先在「聊聊」里建档。</p>';

  const lv = c.level_note || {};
  $('#rmethod').innerHTML = `
    <div class="rmethod">
      <table>
        <tr><th>等级</th><th>含义</th><th>条数</th></tr>
        ${Object.keys(lv).map(k => `<tr><td>${esc(k)}</td><td>${esc(lv[k])}</td><td>${(c.by_level || {})[k] || 0}</td></tr>`).join('')}
      </table>
      <p>过期卡片已剔除；单来源的条目在卡片里保留原文，不合并、不推断。这一页只读，不改任何数据。</p>
    </div>`;
}

document.addEventListener('change', (e) => {
  if (e.target && e.target.id === 'srcKind') {
    const isList = e.target.value === 'list';
    const rule = $('#srcRule');
    if (rule) rule.hidden = !isList;
  }
});

/* ======================= 复盘 ======================= */
let currentReview = null;

async function loadReviews() {
  try {
    const d = await api('/api/v1/reviews');
    state.reviews = d;
    const due = (d.due || [])[0];
    const soon = (d.upcoming || [])[0];
    const bar = $('#reviewBar');
    if (due) {
      currentReview = due;
      $('#rbTitle').textContent = `${due.label} · 到日子了`;
      $('#rbIntro').textContent = due.intro || '';
      bar.hidden = false;
    } else {
      currentReview = null;
      bar.hidden = true;
    }
    const rail = $('#facts');
    if (soon && rail && !document.getElementById('nextReview')) {
      const div = document.createElement('div');
      div.className = 'fact'; div.id = 'nextReview';
      div.innerHTML = `<span>下次复盘</span><b>${esc(soon.due_at.slice(5))}</b>`;
      rail.appendChild(div);
    }
  } catch (e) { /* 忽略 */ }
}

function openReview() {
  if (!currentReview) return;
  const r = currentReview;
  $('#rvTitle').textContent = r.label;
  $('#rvIntro').textContent = r.intro || '';
  $('#rvQuestions').innerHTML = (r.questions || []).map(q => {
    if (q.type === 'text') {
      return `<div class="rv-q" data-q="${esc(q.id)}">
        <h4>${esc(q.title)}</h4><p>${esc(q.hint || '')}</p>
        <textarea placeholder="${esc(q.placeholder || '')}"></textarea></div>`;
    }
    return `<div class="rv-q" data-q="${esc(q.id)}">
      <h4>${esc(q.title)}</h4><p>${esc(q.hint || '')}</p>
      <div class="rv-opts">${q.options.map(o =>
        `<button class="rv-opt" data-v="${esc(o.v)}">${esc(o.label)}</button>`).join('')}</div></div>`;
  }).join('');
  $$('#rvQuestions .rv-opt').forEach(b => b.onclick = () => {
    b.parentElement.querySelectorAll('.rv-opt').forEach(x => x.classList.remove('on'));
    b.classList.add('on');
  });
  $('#rvPanel').hidden = false;
  $('#rvPanel').scrollIntoView({ block: 'center' });
}

function closeReview() { $('#rvPanel').hidden = true; }

async function submitReview() {
  if (!currentReview) return;
  const answers = {};
  for (const box of $$('#rvQuestions .rv-q')) {
    const qid = box.dataset.q;
    const ta = box.querySelector('textarea');
    if (ta) { answers[qid] = ta.value.trim(); continue; }
    const on = box.querySelector('.rv-opt.on');
    answers[qid] = on ? on.dataset.v : '';
  }
  try {
    const r = await api(`/api/v1/reviews/${currentReview.id}/complete`,
      { method: 'POST', body: JSON.stringify({ answers }) });
    closeReview();
    $('#reviewBar').hidden = true;
    currentReview = null;
    botSay(describeEffects(r));
    await loadToday();
  } catch (e) { alert(e.message); }
}

function describeEffects(r) {
  const e = r.effects || {};
  const bits = [];
  if (e.replanned) bits.push('上周完成不到两件，这周我重新排过了');
  if (e.block) bits.push(`卡点记下了：${e.block}`);
  if (e.focus) bits.push(`下周重心：${e.focus}`);
  if (e.risk) bits.push('风险区间按这一个月的情况改过了');
  if (e.time) bits.push('时间偏好也调了一档');
  if (e.change) bits.push('你说的变化我记进档案了');
  if (e.rewrite) bits.push('方向重写记下了，三条路重新开放');
  if (e.next) bits.push(`接下来三个月：${e.next}`);
  return '复盘记下了。' + (bits.length ? '<br>' + bits.join('。<br>') + '。' : '');
}

async function skipReview() {
  if (!currentReview) return;
  try {
    await api(`/api/v1/reviews/${currentReview.id}/skip`, { method: 'POST', body: '{}' });
    $('#reviewBar').hidden = true;
    currentReview = null;
  } catch (e) { alert(e.message); }
}

/* ======================= 发展规划 ======================= */
async function loadPlan() {
  try {
    const d = await api('/api/v1/directions');
    state.directions = d.directions || [];
    renderPlan();
  } catch (e) { $('#planList').innerHTML = `<p class="empty">${esc(e.message)}</p>`; }
}

const STATUS_TEXT = { open: ['还在考虑','open'], kept: ['就选这条','keep'], dropped: ['先放下了','drop'], adjusted: ['想调整','tune'] };

function renderPlan() {
  if (!state.directions.length) {
    $('#planList').innerHTML = '<p class="empty">还没有方向。先去「聊聊」答完八题。</p>';
    return;
  }
  $('#planList').innerHTML = state.directions.map((p, i) => {
    const [label, cls] = STATUS_TEXT[p.status] || STATUS_TEXT.open;
    return `
    <article class="pcard" id="card-${esc(p.id)}">
      <button class="pcard-head" onclick="togglePlan('${esc(p.id)}')">
        <span class="idx">${i + 1}</span>
        <span class="t"><h3>${esc(p.name)}</h3><p>${esc(p.fit || '')}</p></span>
        <span class="pill ${cls}">${label}</span>
      </button>
      <div class="pcard-body">
        <dl class="facts">
          <div><dt>适合谁</dt><dd>${esc(p.fit || '—')}</dd></div>
          <div><dt>第一步</dt><dd>${esc(p.first_step || '—')}</dd></div>
          <div><dt>时间窗</dt><dd>${esc(p.window || '—')}</dd></div>
          <div><dt>代价</dt><dd>${esc(p.cost || '—')}</dd></div>
          <div><dt>能退回来吗</dt><dd>${esc(p.reversible || '—')}</dd></div>
          <div><dt>什么时候该放弃</dt><dd>${esc(p.exit_rule || '—')}</dd></div>
        </dl>
        <div class="basis"><h4>依据</h4><ul>${(p.evidence || []).length
          ? p.evidence.map(e => `<li>${esc(e.claim || '')}<em>${esc(e.evidence_level || '')} · ${esc(e.valid_from || '')}</em></li>`).join('')
          : '<li>这条暂无知识库证据支撑，属于结构性判断。<em>证据不足</em></li>'}</ul></div>
        <div class="pcard-actions">
          <button class="btn btn-green btn-sm" onclick="setPlanStatus('${esc(p.id)}','kept')">就选这条</button>
          <button class="btn btn-sm" onclick="setPlanStatus('${esc(p.id)}','adjusted')">想调整</button>
          <button class="btn btn-sm" onclick="setPlanStatus('${esc(p.id)}','dropped')">先放下</button>
        </div>
      </div>
    </article>`;
  }).join('');
}

function togglePlan(id) { document.getElementById('card-' + id).classList.toggle('open'); }

async function setPlanStatus(id, status) {
  const labels = { kept: '就选这条', adjusted: '想调整', dropped: '先放下' };
  if (status !== 'kept') {
    const note = prompt('写一句理由（会进档案）');
    if (note === null) return;
    try {
      await api(`/api/v1/directions/${id}/status`, { method: 'POST', body: JSON.stringify({ status, note }) });
    } catch (e) { alert(e.message); return; }
  } else {
    try {
      await api(`/api/v1/directions/${id}/status`, { method: 'POST', body: JSON.stringify({ status }) });
    } catch (e) { alert(e.message); return; }
  }
  await loadPlan();
  document.getElementById('card-' + id)?.classList.add('open');
  toast({ kept: '已定为主线，排进这周',
          adjusted: '标成想调整了',
          dropped: '已放下' }[status]);
}

/* ======================= 聊聊：八张卡 ======================= */
const log = $('#log');
const avatar = () => `<div class="ava" data-initial>${(localStorage.getItem('mentor_name') || '知夏').slice(0,1)}</div>`;

// 屏幕级提示：3 秒消失，不进聊天记录
function toast(text) {
  let box = document.getElementById('toastBox');
  if (!box) {
    box = document.createElement('div');
    box.id = 'toastBox';
    document.body.appendChild(box);
  }
  const w = document.createElement('div');
  w.className = 'toastmsg';
  w.innerHTML = avatar() + `<span>${esc(text)}</span>`;
  box.appendChild(w);
  setTimeout(() => { w.classList.add('out'); setTimeout(() => w.remove(), 320); }, 3000);
}

function botSay(html) {
  const w = document.createElement('div');
  w.className = 'msg bot';
  w.innerHTML = avatar() + `<div class="bub"><div class="warm">${html}</div></div>`;
  log.appendChild(w); log.scrollTop = log.scrollHeight;
}
function meSay(t) {
  const w = document.createElement('div');
  w.className = 'msg me';
  w.innerHTML = `<div class="bub">${esc(t)}</div>`;
  log.appendChild(w); log.scrollTop = log.scrollHeight;
}
function think(fn, ms) {
  const w = document.createElement('div');
  w.className = 'msg bot';
  w.innerHTML = avatar() + `<div class="bub"><div class="typing"><i></i><i></i><i></i></div></div>`;
  log.appendChild(w); log.scrollTop = log.scrollHeight;
  setTimeout(() => { w.remove(); fn(); }, ms || 700);
}

async function startChat() {
  if (state.started) return;
  state.started = true;
  startInboxPoll();
  try {
    const d = await api('/api/v1/cards');
    state.cards = d.cards || [];
  } catch (e) { botSay('读取问题失败：' + esc(e.message)); return; }
  // 读不到状态时不能当成"没建档"，否则一次网络抖动就会把用户打回八道题
  let st;
  try {
    st = await api('/api/v1/state');
  } catch (e) {
    state.started = false;
    botSay('连不上你之前的档案，先不重来。<button class="mini" id="retryState">重试</button>');
    const b = log.querySelector('#retryState');
    if (b) b.onclick = () => { b.closest('.msg').remove(); state.started = false; startChat(); };
    return;
  }
  if (st.onboarded) {
    await restoreChat();
    botSay('你来了。想聊什么直接说，或者我陪你把档案再对一遍。');
    return;
  }
  think(() => {
    botSay('来了。<br>问你八件事，两分钟。答完我大概就知道你卡在哪。<br>中间想停就停，答过的都留着。');
    setTimeout(() => nextCard(), 700);
  }, 500);
}

let lastTurnId = 0;
let inboxTimer = null;

function startInboxPoll() {
  if (inboxTimer) return;
  inboxTimer = setInterval(async () => {
    try {
      const d = await api('/api/v1/inbox?after_id=' + lastTurnId);
      (d.turns || []).forEach(t => {
        lastTurnId = Math.max(lastTurnId, t.id || 0);
        const w = document.createElement('div');
        w.className = 'msg bot';
        w.innerHTML = avatar() + '<div class="bub"><div class="warm">' + renderMentor(t.content) + '</div></div>';
        log.appendChild(w);
        log.scrollTop = log.scrollHeight;
      });
    } catch (e) { /* 网络抖动不打扰 */ }
  }, 15000);
}

async function restoreChat() {
  // 刷新一次不该等于重新认识一遍。历史接口早就有，之前前端从不调用。
  let turns = [];
  try {
    const d = await api('/api/v1/chat/history');
    turns = (d.turns || []).slice(-20);
  } catch (e) { return; }
  if (!turns.length) return;
  turns.forEach(t => { lastTurnId = Math.max(lastTurnId, t.id || 0); });
  turns.forEach(t => {
    if (t.role === 'mentor') {
      const w = document.createElement('div');
      w.className = 'msg bot';
      w.innerHTML = avatar() + '<div class="bub"><div class="warm">' + renderMentor(t.content) + '</div></div>';
      log.appendChild(w);
    } else {
      meSay(t.content);
    }
  });
  const note = document.createElement('div');
  note.className = 'restore-note';
  note.textContent = '以上是之前的对话';
  log.appendChild(note);
}

function nextCard() {
  if (state.answered >= state.cards.length) return finishCards();
  const c = state.cards[state.answered];
  const w = document.createElement('div');
  w.className = 'qcard';
  w.innerHTML = `
    <div class="qtop"><span class="qnum">${String(state.answered + 1).padStart(2,'0')} / ${String(state.cards.length).padStart(2,'0')}</span>
      <span class="qcat">${esc(c.label)}</span></div>
    <h4 class="qtitle">${esc(c.title)}</h4>
    <p class="qhint">${esc(c.hint)}</p>
    <div class="qopts">${c.options.map(o => `<button class="qopt" data-v="${esc(o.v)}"><span class="qradio"></span>${esc(o.label)}</button>`).join('')}</div>
    <button class="qwrite">以上都不准确，自己写</button>
    <div class="qown" hidden><input placeholder="用一句话写清楚" maxlength="40"><button class="btn btn-sm btn-dark">确认</button></div>`;
  log.appendChild(w); w.scrollTop = w.scrollHeight; log.scrollTop = log.scrollHeight;

  const finish = (val, own) => {
    state.cards[state.answered].value = val;
    const shown = own ? val : ((c.options.find(o => o.v === val) || {}).label || val);
    // 我的选择先出现在对话里，再接她的回应，避免只有她在说
    const mine = document.createElement('div');
    mine.className = 'msg me qpick';
    mine.innerHTML = `<div class="bub">${esc(shown)}</div>`;
    const done = document.createElement('div');
    done.className = 'qdone';
    done.innerHTML = `<span>${esc(c.label)}</span><b>${esc(shown)}</b><i>已记录</i>`;
    w.replaceWith(done);
    done.parentNode.insertBefore(mine, done);
    logEvent(own ? 'write' : 'pick', c.label + '：' + (own ? val : ((c.options.find(o => o.v === val) || {}).label || val)), own ? val.length : undefined);
    state.answered++;
    updateProgress();
    setTimeout(nextCard, own ? 400 : 260);
  };

  w.querySelectorAll('.qopt').forEach(b => b.onclick = () => {
    w.querySelectorAll('.qopt').forEach(x => x.classList.remove('on'));
    b.classList.add('on');
    setTimeout(() => finish(b.dataset.v, false), 150);
  });
  const own = w.querySelector('.qown');
  w.querySelector('.qwrite').onclick = () => { own.hidden = !own.hidden; if (!own.hidden) own.querySelector('input').focus(); };
  own.querySelector('button').onclick = () => {
    const v = own.querySelector('input').value.trim();
    if (!v) return own.querySelector('input').focus();
    finish(v, true);
  };
  own.querySelector('input').onkeydown = e => { if (e.key === 'Enter') own.querySelector('button').click(); };
}

function updateProgress() {
  const n = Math.min(state.answered, state.cards.length);
  $('#progText').textContent = `建档 ${n}/${state.cards.length}`;
  $('#progBar').style.width = (n / Math.max(1, state.cards.length) * 100) + '%';
}

async function finishCards() {
  $('#chatMeta').textContent = '都记下了，随时可以继续';
  const payload = {};
  state.cards.forEach(c => { if (c.value) payload[c.id] = c.value; });
  try {
    const r = await api('/api/v1/cards', { method: 'POST', body: JSON.stringify({ cards: payload }) });
    logEvent('intake_done', '八题完成');
    think(() => {
      botSay('八件都齐了。<br>三条路我放在「发展规划」，代价写清楚了，你自己看。<br>有一条我建议这周就动，明天出现在「今天」。');
      setTimeout(() => {
        const w = document.createElement('div');
        w.className = 'msg bot';
        w.innerHTML = avatar() + '<div class="bub"><div class="opts"><button class="opt" data-act="go">去看看</button><button class="opt" data-act="stay">再聊聊</button></div></div>';
        log.appendChild(w); log.scrollTop = log.scrollHeight;
        w.querySelectorAll('.opt').forEach(b => b.onclick = () => { w.remove(); if (b.dataset.act === 'go') go('plan'); });
      }, 800);
    }, 600);
    state.today = r.today;
  } catch (e) { botSay('建档保存失败：' + esc(e.message)); }
}

function sendChat() {
  const el = $('#chatInput'); const v = el.value.trim();
  if (!v) return; el.value = '';
  meSay(v);
  sendToMentor(v);
}

async function streamToMentor(text, w) {
  // 支持流式就用流式：首字 2 秒，而不是等十几秒一次吐出来。
  if (!window.fetch || !window.TextDecoder) return api('/api/v1/chat', { method: 'POST', body: JSON.stringify({ message: text }) });
  const res = await fetch('/api/v1/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token },
    body: JSON.stringify({ message: text, stream: true }),
  });
  const ctype = res.headers.get('content-type') || '';
  if (!res.ok || ctype.indexOf('text/event-stream') < 0 || !res.body) {
    const raw = await res.text();
    let data = {};
    try { data = raw ? JSON.parse(raw) : {}; } catch { data = { raw: raw }; }
    if (!res.ok) throw new Error(data.error || ('HTTP ' + res.status));
    return data;
  }
  w.innerHTML = avatar() + '<div class="bub"><div class="warm"></div></div>';
  const warm = w.querySelector('.warm');
  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = '', acc = '', meta = null;
  for (;;) {
    const step = await reader.read();
    if (step.done) break;
    buf += dec.decode(step.value, { stream: true });
    let idx;
    while ((idx = buf.indexOf('\n\n')) >= 0) {
      const frame = buf.slice(0, idx); buf = buf.slice(idx + 2);
      if (frame.indexOf('data:') !== 0) continue;
      let obj;
      try { obj = JSON.parse(frame.slice(5).trim()); } catch { continue; }
      if (obj.text !== undefined) { acc = obj.text; warm.innerHTML = renderMentor(acc); log.scrollTop = log.scrollHeight; }
      if (obj.done) meta = obj.meta || {};
    }
  }
  return meta || { reply: acc, mode: 'llm' };
}

async function sendToMentor(text) {
  const w = document.createElement('div');
  w.className = 'msg bot';
  w.innerHTML = avatar() + '<div class="bub"><div class="typing"><i></i><i></i><i></i></div></div>';
  log.appendChild(w); log.scrollTop = log.scrollHeight;
  try {
    const r = await streamToMentor(text, w);
    w.innerHTML = avatar() + `<div class="bub"><div class="warm">${renderMentor(r.reply)}</div></div>`;
    if (r.degraded) {
      const dn = document.createElement('div');
      dn.className = 'restore-note warn';
      dn.textContent = r.degraded;
      log.appendChild(dn);
    }
    logEvent('chat', text.slice(0, 40));
    if (r.answered_followup) {
      const a = r.answered_followup;
      const note = document.createElement('div');
      note.className = 'msg bot';
      note.innerHTML = avatar() + `<div class="bub ask"><div class="warm">${esc(a.label)}我记下了。</div></div>`;
      log.appendChild(note);
    }
    if (r.followup) {
      const q = document.createElement('div');
      q.className = 'msg bot';
      q.innerHTML = avatar() + `<div class="bub ask"><div class="warm">${esc(r.followup.question)}</div>
        <div class="askopts"><button class="mini skipq">以后再说</button></div></div>`;
      log.appendChild(q);
      q.querySelector('.skipq').onclick = () => {
        q.remove();
        meSay('（这个以后再说）');
      };
    }
  } catch (e) {
    w.innerHTML = avatar() + `<div class="bub"><div class="warm">出错了：${esc(e.message)}</div></div>`;
  }
  log.scrollTop = log.scrollHeight;
}

function renderMentor(text) {
  return String(text || '').split('\n').map(line => {
    const t = line.trim();
    if (!t) return '';
    const h = t.match(/^#{1,4}\s*(.+)$/);
    if (h) return `<h4>${esc(h[1])}</h4>`;
    const li = t.match(/^[-*]\s*(.+)$/);
    if (li) return `<p>· ${esc(li[1])}</p>`;
    return `<p>${esc(t)}</p>`;
  }).join('');
}

/* ======================= 我的档案 ======================= */
async function loadProfile() {
  const box = $('#profileList');
  box.innerHTML = '<p class="empty">读取中…</p>';
  try {
    const d = await api('/api/v1/profile/entries');
    const rows = (d.entries || []);
    if (!rows.length) {
      box.innerHTML = '<div class="empty-box">还没有记录。去「聊聊」答八件事。</div>';
      return;
    }
    box.innerHTML = '<div class="file-list">' + rows.map(r => `
      <div class="file-row">
        <span class="fl">${esc(r.label)}</span>
        <span class="fv">${esc(r.value)}</span>
        <span class="fs">选项</span>
        <span class="fr">
          <button class="mini" onclick="editEntry('${esc(r.card)}')">改</button>
          <button class="mini del" onclick="delEntry('${esc(r.card)}')">删</button>
        </span>
      </div>`).join('') + '</div>' +
      '<div class="file-note">删掉和改动都会被记录，用来调整我问你的方式。原文不会外传。</div>';
    state.entries = rows;
  } catch (e) { box.innerHTML = `<p class="empty">${esc(e.message)}</p>`; }
}

async function editEntry(cardId) {
  const card = state.cards.find(c => c.id === cardId);
  const cur = (state.entries || []).find(e => e.card === cardId);
  if (!card || !cur) return;
  const list = card.options.map((o, i) => `${i + 1}. ${o.label}`).join('\n');
  const ans = prompt(`${card.title}\n\n${list}\n\n输入序号，或直接写你的答案：`, '');
  if (ans === null) return;
  const idx = parseInt(ans, 10);
  const value = (!isNaN(idx) && card.options[idx - 1]) ? card.options[idx - 1].v : ans.trim();
  if (!value) return;
  try {
    await api('/api/v1/profile/entry/update', { method: 'POST', body: JSON.stringify({ card: cardId, value }) });
    await loadProfile(); renderFacts();
  } catch (e) { alert(e.message); }
}

async function delEntry(cardId) {
  const cur = (state.entries || []).find(e => e.card === cardId);
  if (!confirm(`删掉「${cur ? cur.label : cardId}」这条记录？`)) return;
  try {
    await api('/api/v1/profile/entry/delete', { method: 'POST', body: JSON.stringify({ card: cardId }) });
    await loadProfile(); renderFacts();
  } catch (e) { alert(e.message); }
}

/* ======================= 行为记录 ======================= */
const BEHAVIOR_LABEL = {
  pick: '选了选项', write: '自己写', skip: '跳过', revise: '改了答案',
  entry_edit: '改档案', entry_delete: '删档案', pick_task: '换任务',
  task_done: '做完', task_rest: '今天不动', rename: '改称呼',
  chat: '说话', intake_done: '建档完成',
};

async function loadBehavior() {
  const box = $('#behaviorList');
  box.innerHTML = '<p class="empty">读取中…</p>';
  try {
    const d = await api('/api/v1/behavior');
    const ev = (d.events || []).slice().reverse();
    if (!ev.length) { box.innerHTML = '<div class="empty-box">还没有行为记录。</div>'; return; }
    box.innerHTML = '<div class="file-list">' + ev.map(e => `
      <div class="file-row">
        <span class="fl">${esc(BEHAVIOR_LABEL[e.kind] || e.kind)}</span>
        <span class="fv">${esc(e.detail || '')}${e.chars ? `（${e.chars} 字）` : ''}</span>
        <span class="fs">${esc((e.created_at || '').slice(11, 16))}</span>
      </div>`).join('') + '</div>' +
      '<div class="file-add"><button class="btn btn-sm" onclick="clearBehavior()">清空行为记录</button></div>';
  } catch (e) { box.innerHTML = `<p class="empty">${esc(e.message)}</p>`; }
}

async function clearBehavior() {
  if (!confirm('清空全部行为记录？这个操作不能撤回。')) return;
  await api('/api/v1/behavior/clear', { method: 'POST', body: '{}' });
  await loadBehavior();
}

async function loadSettings() {
  try {
    const d = await api('/api/v1/settings');
    setBehaviorUI(!!d.behavior_log);
  } catch { setBehaviorUI(true); }
}

function setBehaviorUI(on) {
  const row = $('#behaviorRow'), st = $('#behaviorState');
  if (row) row.textContent = on ? '已开启：用来调整问你的方式' : '已关闭：不再记录新的操作';
  if (st) { st.textContent = on ? '开' : '关'; st.style.color = on ? '#1d6b5a' : '#a2968a'; }
  state.behaviorOn = on;
}

async function toggleBehavior() {
  const next = !state.behaviorOn;
  try {
    await api('/api/v1/settings', { method: 'POST', body: JSON.stringify({ behavior_log: next }) });
    setBehaviorUI(next);
    botSay(next ? '打开了。以后你改了什么、跳过什么我都记着，用来调整问法。'
                : '关了。从现在起不再记录新的操作，已经记下的保留着。');
  } catch (e) { alert(e.message); }
}

async function openSkillPanel() {
  try {
    const d = await api('/api/v1/skill_token');
    $('#skUrl').textContent = d.url || location.origin;
    $('#skKey').textContent = d.has_token ? `已生成（尾号 ${d.hint.replace('…','')}）` : '还没生成';
    $('#skillBox').hidden = false;
    $('#skillBox').scrollIntoView({ block: 'center' });
  } catch (e) { alert(e.message); }
}

function closeSkillPanel() { $('#skillBox').hidden = true; }

async function rotateSkillKey() {
  if (!confirm('换一个密钥？旧的会立刻失效，已经装好的 agent 要重新配置。')) return;
  try {
    const r = await api('/api/v1/skill_token/rotate', { method: 'POST', body: '{}' });
    $('#skKey').textContent = r.skill_token;
    alert('新密钥：\n\n' + r.skill_token + '\n\n只显示这一次，建议现在下载 skill 包。');
  } catch (e) { alert(e.message); }
}

async function downloadSkill() {
  try {
    const resp = await fetch('/api/v1/skill_package', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token },
      body: '{}'
    });
    if (!resp.ok) throw new Error('下载失败：' + resp.status);
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `companion-skill-${localStorage.getItem('companion_user') || 'me'}.zip`;
    a.click();
    URL.revokeObjectURL(url);
    $('#skKey').textContent = '已随包下发生效';
  } catch (e) { alert(e.message); }
}

async function openDoc(id) {
  try {
    const d = await api(`/api/v1/docs/${id}`);
    $('#dvTitle').textContent = d.title;
    $('#dvBody').innerHTML = miniMarkdown(d.markdown || '');
    $('#docView').hidden = false;
    $('#docView').scrollIntoView({ block: 'start' });
  } catch (e) { alert(e.message); }
}

function closeDoc() { $('#docView').hidden = true; }

// 够用的迷你 markdown：标题、列表、表格、引用、粗体
function miniMarkdown(md) {
  const lines = md.split('\n');
  let html = '', inTable = false, inList = false;
  const closeList = () => { if (inList) { html += '</ul>'; inList = false; } };
  const closeTable = () => { if (inTable) { html += '</tbody></table>'; inTable = false; } };
  for (let raw of lines) {
    const line = raw.replace(/\r$/, '');
    if (/^<!--/.test(line)) continue;
    if (/^\|/.test(line)) {
      const cells = line.split('|').slice(1, -1).map(c => c.trim());
      if (/^[-: ]+$/.test(cells.join(''))) continue;
      if (!inTable) { closeList(); html += '<table><tbody>'; inTable = true; }
      const isHead = !html.includes('</thead>') && inTable && !line.includes('---');
      html += '<tr>' + cells.map(c => `<td>${inline(c)}</td>`).join('') + '</tr>';
      continue;
    }
    closeTable();
    if (/^###\s/.test(line)) { closeList(); html += `<h3>${inline(line.slice(4))}</h3>`; continue; }
    if (/^##\s/.test(line)) { closeList(); html += `<h2>${inline(line.slice(3))}</h2>`; continue; }
    if (/^#\s/.test(line)) { closeList(); html += `<h1>${inline(line.slice(2))}</h1>`; continue; }
    if (/^>\s?/.test(line)) { closeList(); html += `<blockquote>${inline(line.replace(/^>\s?/, ''))}</blockquote>`; continue; }
    if (/^[-*]\s/.test(line)) {
      if (!inList) { html += '<ul>'; inList = true; }
      html += `<li>${inline(line.replace(/^[-*]\s/, ''))}</li>`;
      continue;
    }
    if (/^\d+\.\s/.test(line)) {
      if (!inList) { html += '<ul>'; inList = true; }
      html += `<li>${inline(line.replace(/^\d+\.\s/, ''))}</li>`;
      continue;
    }
    closeList();
    if (line.trim()) html += `<p>${inline(line)}</p>`;
  }
  closeList(); closeTable();
  return html;
}

function inline(t) {
  return esc(t)
    .replace(/\*\*(.+?)\*\*/g, '<b>$1</b>')
    .replace(/`(.+?)`/g, '<code>$1</code>');
}

async function deleteAllData() {
  if (!confirm('这一步不可撤销。档案、对话、记忆、行为记录会被全部清除。\n先导出一份再说？')) return;
  const typed = prompt('确认删除，请输入「删除」两个字：');
  if (typed !== '删除') { alert('没有输入「删除」，已取消。'); return; }
  try {
    const r = await api('/api/v1/data/delete', {
      method: 'POST', body: JSON.stringify({ confirm: '删除' })
    });
    const n = Object.values(r.deleted || {}).reduce((a, b) => a + b, 0);
    alert(`已删除 ${n} 条记录，wiki 里清掉了 ${r.wiki_removed || 0} 个目录。`);
    location.reload();
  } catch (e) { alert('删除失败：' + e.message); }
}

async function exportData() {
  try {
    const d = await api('/api/v1/export');
    const blob = new Blob([JSON.stringify(d, null, 2)], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'companion-export.json';
    a.click();
  } catch (e) { alert(e.message); }
}

/* ======================= 周进度（本地聚合） ======================= */
function renderWeek(items) {
  const list = (items || []).slice(0, 3);
  const total = list.length || 3;
  const done = list.filter(i => i.status === 'done').length;
  $('#weekNum').textContent = `${done}/${total}`;
  const left = total - done;
  $('#weekHint').textContent = left ? `还剩 ${left} 件` : '这周做完了';
  $('#weekRing').style.background =
    `conic-gradient(var(--green) 0deg ${done / total * 360}deg, #ebe5da ${done / total * 360}deg 360deg)`;
  $('#weekList').innerHTML = list.map(i => {
    const d = new Date(i.day_target + 'T00:00:00');
    const label = `${d.getMonth() + 1}/${d.getDate()}`;
    return `<li class="${i.status === 'done' ? 'done' : ''}"><span class="tick"></span>${esc(i.title)} <span class="wday">${label}</span></li>`;
  }).join('') || '<li><span class="tick"></span>还没有安排</li>';
}

async function replanWeek() {
  if (!confirm('按现在的条件重排这周？未完成的三件会重新生成。')) return;
  await api('/api/v1/week/plan', { method: 'POST', body: '{}' });
  await loadToday();
  botSay('这周重排好了，还是三件。');
}

boot();

