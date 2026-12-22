'use strict';

/* ============================================================
   知夏 · 星野形态前端 — 核心（状态、请求、路由、外壳、认证）
   ============================================================ */

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const icon = (name, extra = '') => `<svg class="ic ${extra}" aria-hidden="true"><use href="#i-${name}"></use></svg>`;
const sleep = ms => new Promise(r => setTimeout(r, ms));
const clampInt = (n, lo, hi) => Math.max(lo, Math.min(hi, n));

const S = {
  token: localStorage.getItem('companion_token') || '',
  user: localStorage.getItem('companion_user') || '',
  prefs: null,
  state: null,
  today: null,
  week: null,
  directions: [],
  reviews: null,
  entries: [],
  memories: [],
  events: [],
  stars: [],
  commitments: [],
  knowledge: [],
  history: [],
  route: '',
  ui: {
    onboarding: null,
    createStep: 'look',
    memoryTab: 'stars',
    homeCat: 'all',
    discoverCat: 'all',
    chat: { sending: false, loaded: false, loading: false, lastMeta: null, prefill: '', call: null },
    review: null,
  },
};

const ACTIONS = {};
const FORMS = {};

/* ---------------- API ---------------- */
async function api(path, opts = {}) {
  const res = await fetch(path, {
    ...opts,
    headers: {
      ...(opts.body && !(opts.body instanceof FormData) ? { 'Content-Type': 'application/json' } : {}),
      Authorization: 'Bearer ' + S.token,
      ...(opts.headers || {}),
    },
  });
  const text = await res.text();
  let data = {};
  try { data = text ? JSON.parse(text) : {}; } catch { data = { raw: text }; }
  if (!res.ok) {
    const err = new Error(data.error || data.message || ('请求失败（' + res.status + '）'));
    err.status = res.status;
    if (res.status === 401) { clearSession(); showAuth('login'); }
    throw err;
  }
  return data;
}
function logEvent(kind, detail, chars) {
  if (!S.token) return;
  api('/api/v1/behavior', { method: 'POST', body: JSON.stringify({ kind, detail, chars }) }).catch(() => {});
}

/* ---------------- 基础 UI ---------------- */
function toast(msg, kind = '') {
  const root = $('#toastRoot');
  if (!root) return;
  const el = document.createElement('div');
  el.className = 'toast ' + kind;
  el.textContent = msg;
  root.appendChild(el);
  setTimeout(() => { el.classList.add('out'); setTimeout(() => el.remove(), 300); }, 2400);
}
function openSheet(inner, opts = {}) {
  const root = $('#sheetRoot');
  root.innerHTML = `
    <div class="sheet-mask" data-sheet-close>
      <section class="sheet ${opts.className || ''}" role="dialog" aria-modal="true">
        <div class="sheet-grip"></div>
        ${opts.closable === false ? '' : '<button class="sheet-x" data-sheet-close aria-label="关闭">' + icon('x') + '</button>'}
        ${opts.title ? '<header class="sheet-head"><h3>' + esc(opts.title) + '</h3>' + (opts.sub ? '<p>' + esc(opts.sub) + '</p>' : '') + '</header>' : ''}
        <div class="sheet-body">${inner}</div>
      </section>
    </div>`;
  const mask = $('.sheet-mask', root);
  if (opts.closable !== false) mask.addEventListener('click', e => { if (e.target === mask || e.target.closest('.sheet-x')) closeSheet(); });
  if (opts.onMount) opts.onMount(root);
  return root;
}
function closeSheet() { const root = $('#sheetRoot'); if (root) root.innerHTML = ''; }
function openModal(inner) {
  const root = $('#modalRoot');
  root.innerHTML = `<div class="modal-mask"><div class="modal">${inner}</div></div>`;
  root.querySelector('.modal-mask').addEventListener('click', e => { if (e.target.classList.contains('modal-mask')) closeModal(); });
}
function closeModal() { const root = $('#modalRoot'); if (root) root.innerHTML = ''; }
async function copyText(text) {
  try { await navigator.clipboard.writeText(text); toast('复制好了'); }
  catch { toast('复制失败，长按文字复制'); }
}

/* ---------------- 格式 ---------------- */
function mentorName() { return (S.prefs && S.prefs.mentor_name) || localStorage.getItem('mentor_name') || '知夏'; }
function userCall() { return (S.prefs && S.prefs.user_address) || ''; }
function fmtDate(iso, withTime = false) {
  if (!iso) return '';
  const d = new Date(iso);
  if (isNaN(d)) return '';
  const now = new Date();
  const sameDay = d.toDateString() === now.toDateString();
  const hm = String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
  if (sameDay) return withTime ? hm : hm;
  const md = (d.getMonth() + 1) + '月' + d.getDate() + '日';
  return withTime ? md + ' ' + hm : md;
}
function dayLabel(iso) {
  const d = new Date(iso);
  if (isNaN(d)) return '';
  const now = new Date();
  if (d.toDateString() === now.toDateString()) return '今天';
  const y = new Date(now.getTime() - 86400000);
  if (d.toDateString() === y.toDateString()) return '昨天';
  return (d.getMonth() + 1) + ' 月 ' + d.getDate() + ' 日';
}
function greetingWord() {
  const h = S.state && typeof S.state.hour === 'number' ? S.state.hour : new Date().getHours();
  return h < 6 ? '还没睡' : h < 11 ? '早上好' : h < 14 ? '中午好' : h < 18 ? '下午好' : '晚上好';
}
function todayLabel() {
  if (S.state && S.state.date_label) return S.state.date_label;
  const d = new Date();
  return (d.getMonth() + 1) + ' 月 ' + d.getDate() + ' 日 · 周' + '日一二三四五六'[d.getDay()];
}
function companionDays() {
  const times = [];
  (S.events || []).forEach(e => e.occurred_at && times.push(e.occurred_at));
  (S.history || []).forEach(t => t.created_at && times.push(t.created_at));
  if (!times.length) return 1;
  const first = new Date(Math.min(...times.map(t => new Date(t).getTime())));
  if (isNaN(first)) return 1;
  const n = Math.max(1, Math.floor((Date.now() - first.getTime()) / 86400000) + 1);
  return n;
}
function stageName(days) {
  if (days >= 90) return '一路同行';
  if (days >= 30) return '并肩';
  if (days >= 8) return '熟悉';
  return '初识';
}
function turnsCount() { return (S.history || []).filter(t => t.role === 'user').length; }
function statusText(st) {
  return ({ open: '还在考虑', kept: '就选这条', adjusted: '想调整', dropped: '先放下' }[st] || '还在考虑');
}
function statusClass(st) {
  return ({ open: 'open', kept: 'kept', adjusted: 'adjusted', dropped: 'dropped' }[st] || 'open');
}
function mentorIntroLine() {
  return '三十岁，做过六年招聘。毕业那年投过八十多份简历，也怕过、慌过。不哄你，但站你这边。';
}
function avatarUrl() { return '/static/assets/zhixia-avatar.jpg'; }
function heroUrl() { return '/static/assets/zhixia-hero.jpg'; }
function chatBgUrl() { return '/static/assets/zhixia-chat.jpg'; }

/* ---------------- 会话 / 认证 ---------------- */
function clearSession() {
  S.token = ''; S.user = '';
  localStorage.removeItem('companion_token');
  localStorage.removeItem('companion_user');
}
function applyPrefs() {
  const app = $('#app');
  if (!app) return;
  const p = S.prefs || {};
  app.dataset.avatar = p.avatar || 'warm';
  app.dataset.chatbg = p.chat_bg || 'gold';
  document.title = mentorName() + ' · 个人成长导师';
  if (p.mentor_name) localStorage.setItem('mentor_name', p.mentor_name);
}
function showAuth(mode = 'login') {
  $('#app').classList.add('hidden');
  const root = $('#auth');
  root.classList.remove('hidden');
  const m = mode === 'register' ? 'register' : 'login';
  root.innerHTML = `
    <div class="auth-bg" style="background-image:url('${heroUrl()}')"></div>
    <div class="auth-veil"></div>
    <div class="auth-top">
      <div class="auth-mark">${icon('spark')}<span>知夏</span></div>
      <span class="auth-mark-sub">长期在场的成长导师</span>
    </div>
    <div class="auth-copy">
      <span class="eyebrow">“先认识你，才谈得上陪你。”</span>
      <h1>把路看清，<br>再慢慢走。</h1>
      <p>她记得你说过的事，也会反对你拿自己撒气。</p>
    </div>
    <div class="auth-panel">
      <div class="auth-tabs">
        <button class="${m === 'login' ? 'on' : ''}" data-auth-tab="login">登录</button>
        <button class="${m === 'register' ? 'on' : ''}" data-auth-tab="register">注册</button>
      </div>
      <form class="auth-form" data-form="auth" data-mode="${m}">
        <label class="fld"><span>用户名</span><input id="authUser" type="text" autocomplete="username" placeholder="怎么称呼你" maxlength="32" required></label>
        <label class="fld"><span>密码</span><input id="authPass" type="password" autocomplete="${m === 'login' ? 'current-password' : 'new-password'}" placeholder="${m === 'login' ? '密码' : '至少 8 位'}" minlength="${m === 'login' ? 1 : 8}" required></label>
        <button class="btn gold wide" type="submit" id="authBtn">${m === 'login' ? '进入她的世界' : '注册，然后进来'}</button>
      </form>
      <p class="auth-msg" id="authMsg"></p>
      <p class="auth-fine">${m === 'login' ? '没有账号？点「注册」。忘记密码可用站点口令登录。' : '只收集服务必需的信息。你可以随时导出或删除全部数据。'}</p>
    </div>`;
  root.querySelectorAll('[data-auth-tab]').forEach(b => b.onclick = () => showAuth(b.dataset.authTab));
  root.querySelector('form').addEventListener('submit', onAuthSubmit);
}
async function onAuthSubmit(ev) {
  ev.preventDefault();
  const form = ev.currentTarget;
  const mode = form.dataset.mode;
  const username = $('#authUser').value.trim();
  const password = $('#authPass').value;
  const msg = $('#authMsg');
  if (!username || !password) { msg.textContent = '两项都要填。'; return; }
  const btn = $('#authBtn'); btn.disabled = true; btn.textContent = '正在进来…';
  try {
    const r = await fetch(mode === 'login' ? '/api/v1/auth/login' : '/api/v1/auth/register', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password }),
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || d.message || '没有成功，再试一次');
    S.token = d.token;
    S.user = d.user_id || username;
    localStorage.setItem('companion_token', S.token);
    localStorage.setItem('companion_user', S.user);
    logEvent('login', mode);
    await enterApp();
  } catch (e) {
    msg.textContent = String(e.message || '没有成功，再试一次');
    btn.disabled = false; btn.textContent = mode === 'login' ? '进入她的世界' : '注册，然后进来';
  }
}
function showApp() {
  $('#auth').classList.add('hidden');
  $('#app').classList.remove('hidden');
}
async function enterApp() {
  try {
    const [st, pref] = await Promise.all([api('/api/v1/state'), api('/api/v1/preferences')]);
    S.state = st; S.prefs = pref;
    applyPrefs();
    showApp();
    await refreshShell();
    if (!st.onboarded && !localStorage.getItem('zx_skip_intake')) {
      navigate('#/onboarding', true);
    } else {
      const h = location.hash;
      if (!h || h === '#' || h === '#/') navigate('#/home', true);
      else renderRoute();
    }
  } catch (e) {
    if (e.status !== 401) showAuth('login');
  }
}
async function refreshShell() {
  const [stars, directions, events, reviews, history] = await Promise.all([
    api('/api/v1/stars').catch(() => ({ cards: [] })),
    api('/api/v1/directions').catch(() => ({ directions: [] })),
    api('/api/v1/events').catch(() => ({ events: [] })),
    api('/api/v1/reviews').catch(() => null),
    api('/api/v1/chat/history').catch(() => ({ turns: [] })),
  ]);
  S.stars = stars.cards || [];
  S.directions = directions.directions || [];
  S.events = events.events || [];
  S.reviews = reviews;
  S.history = history.turns || [];
}

/* ---------------- 路由 / 外壳 ---------------- */
const TABS = [
  { id: 'home', label: '首页', icon: 'home' },
  { id: 'connect', label: '连接', icon: 'link' },
  { id: 'create', label: 'create', icon: 'spark' },
  { id: 'discover', label: '发现', icon: 'compass' },
  { id: 'me', label: '我的', icon: 'user' },
];
function renderTabbar(active) {
  const bar = $('#tabbar');
  bar.innerHTML = TABS.map(t => t.id === 'create'
    ? `<button class="tab-ai ${active === 'create' ? 'on' : ''}" data-nav="${t.id}" aria-label="创作"><span class="ai-orb">${icon('spark')}</span></button>`
    : `<button class="tab-item ${active === t.id ? 'on' : ''}" data-nav="${t.id}">${icon(t.icon)}<span>${t.label}</span></button>`).join('');
  bar.querySelectorAll('[data-nav]').forEach(b => b.onclick = () => navigate('#/' + b.dataset.nav));
}
function navigate(hash, replace = false) {
  if (replace) {
    history.replaceState(null, '', hash);
    renderRoute();
  } else if (location.hash === hash) {
    renderRoute();
  } else {
    location.hash = hash;
  }
}
function setTabbar(show) {
  const bar = $('#tabbar');
  bar.classList.toggle('hidden', !show);
}
function renderRoute() {
  if (!S.token || !S.state) return;
  const hash = location.hash || '#/home';
  const route = hash.replace(/^#\/?/, '').split('?')[0] || 'home';
  S.route = route;
  const view = $('#view');
  const mainTabs = ['home', 'connect', 'create', 'discover', 'me'];
  if (mainTabs.includes(route)) {
    document.body.classList.remove('in-chat');
    setTabbar(true);
    renderTabbar(route);
    view.className = 'view tab-view';
    view.scrollTop = 0;
    if (route === 'home') renderHome(view);
    else if (route === 'connect') renderConnect(view);
    else if (route === 'discover') renderDiscover(view);
    else if (route === 'create') renderCreate(view);
    else renderMe(view);
    return;
  }
  setTabbar(false);
  if (route === 'chat') {
    document.body.classList.add('in-chat');
    view.className = 'view chat-view';
    renderChat(view);
    return;
  }
  document.body.classList.remove('in-chat');
  view.className = 'view sub-view';
  view.scrollTop = 0;
  if (route === 'memory') renderMemory(view);
  else if (route === 'mentor') renderMentor(view);
  else if (route === 'onboarding') renderOnboarding(view);
  else { navigate('#/home', true); }
}
window.addEventListener('hashchange', () => { if (S.token && S.state) { closeSheet(); stopSpeakSafe(); renderRoute(); } });

/* ---------------- 全局事件 ---------------- */
document.addEventListener('click', ev => {
  const sheetClose = ev.target.closest('[data-sheet-close]');
  if (sheetClose && ev.target === sheetClose) { closeSheet(); return; }
  const tabEl = ev.target.closest('[data-nav]');
  if (tabEl) { navigate('#/' + tabEl.dataset.nav); return; }
  const el = ev.target.closest('[data-act]');
  if (!el || el.disabled) return;
  const fn = ACTIONS[el.dataset.act];
  if (fn) {
    ev.preventDefault();
    try { fn(el, ev); } catch (err) { console.error(err); toast('这一步没有走通，再试一次'); }
  }
});
document.addEventListener('submit', ev => {
  const form = ev.target.closest('form[data-form]');
  if (!form) return;
  ev.preventDefault();
  const fn = FORMS[form.dataset.form];
  if (fn) fn(form, ev);
});
document.addEventListener('keydown', ev => {
  if (ev.key === 'Escape') { closeSheet(); closeModal(); }
});

/* ---------------- 启动 ---------------- */
async function boot() {
  if (!S.token) { showAuth('login'); return; }
  try {
    const [st, pref] = await Promise.all([api('/api/v1/state'), api('/api/v1/preferences')]);
    S.state = st; S.prefs = pref;
    applyPrefs();
    showApp();
    await refreshShell();
    if (!st.onboarded && !localStorage.getItem('zx_skip_intake')) navigate('#/onboarding', true);
    else {
      const h = location.hash;
      if (!h || h === '#' || h === '#/') navigate('#/home', true); else renderRoute();
    }
  } catch (e) {
    if (e.status !== 401) { showAuth('login'); setTimeout(() => toast('连接服务失败，请稍后再试'), 100); }
  }
}

/* 由 views.js 填充的渲染函数占位，避免加载顺序问题 */
let renderHome = () => {};
let renderConnect = () => {};
let renderDiscover = () => {};
let renderCreate = () => {};
let renderMe = () => {};
let renderMemory = () => {};
let renderMentor = () => {};
let renderOnboarding = () => {};
let renderChat = () => {};
function stopSpeakSafe() { try { if (window.speechSynthesis) window.speechSynthesis.cancel(); } catch (e) {} }

window.addEventListener('DOMContentLoaded', boot);
