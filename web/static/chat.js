'use strict';

/* ============================================================
   知夏 · 星野形态前端 — 聊天、语音、通话
   ============================================================ */

const VOICE_PARAMS = {
  gentle: { pitch: 1.0, rate: 0.9, label: '温柔' },
  clear: { pitch: 1.08, rate: 1.0, label: '清亮' },
  deep: { pitch: 0.84, rate: 0.88, label: '沉稳' },
  lively: { pitch: 1.16, rate: 1.04, label: '元气' },
};
let _speaking = false;
function speakText(text, voiceId, opts = {}) {
  if (!('speechSynthesis' in window)) {
    if (!opts.silent) toast('这台设备的浏览器不支持朗读，先看文字');
    return false;
  }
  const clean = String(text || '').replace(/（[^）]*）/g, '').replace(/[\(\)]/g, '').trim();
  if (!clean) return false;
  try {
    window.speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(clean);
    const p = VOICE_PARAMS[voiceId || (S.prefs && S.prefs.voice) || 'gentle'] || VOICE_PARAMS.gentle;
    u.lang = 'zh-CN'; u.pitch = p.pitch; u.rate = p.rate; u.volume = 1;
    const voices = window.speechSynthesis.getVoices ? window.speechSynthesis.getVoices() : [];
    const zh = voices.find(v => /zh[-_]CN|cmn|Chinese/i.test((v.lang || '') + ' ' + (v.name || '')));
    if (zh) u.voice = zh;
    u.onend = () => { _speaking = false; };
    u.onerror = () => { _speaking = false; };
    _speaking = true;
    window.speechSynthesis.speak(u);
    return true;
  } catch (e) { if (!opts.silent) toast('朗读没响，先看文字'); return false; }
}
function stopSpeak() {
  _speaking = false;
  try { if (window.speechSynthesis) window.speechSynthesis.cancel(); } catch (e) {}
}
function currentVoice() { return (S.prefs && S.prefs.voice) || 'gentle'; }
function openingText() {
  const p = S.prefs || {};
  const u = userCall();
  if (p.opening === 'morning') return (u ? u + '，' : '') + '醒了没。今天先做哪件？';
  if (p.opening === 'night') return (u ? u + '，' : '') + '今天怎么样。慢慢说。';
  const t = S.today && S.today.current;
  if (t) return (u ? u + '，' : '') + '你来了。今天那件事——「' + t.title + '」——想从哪儿开始？';
  return (u ? u + '，' : '') + '你来了。今天怎么样？';
}

/* ---------------- 语音识别 ---------------- */
function makeRecognizer(onResult) {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) return null;
  try {
    const r = new SR();
    r.lang = 'zh-CN'; r.interimResults = false; r.maxAlternatives = 1; r.continuous = false;
    r.onresult = (ev) => {
      let text = '';
      for (let i = ev.resultIndex; i < ev.results.length; i++) text += ev.results[i][0].transcript;
      onResult(text.trim());
    };
    r.onerror = (ev) => { if (ev.error !== 'aborted') toast('没听清，再说一次或打字'); };
    return r;
  } catch (e) { return null; }
}

/* ---------------- 聊天数据 ---------------- */
async function loadChatData() {
  const [h, today] = await Promise.all([
    api('/api/v1/chat/history').catch(() => ({ turns: [] })),
    api('/api/v1/today').catch(() => S.today),
  ]);
  S.history = h.turns || [];
  if (today) S.today = today;
  if (today && today.week) S.week = { week_start: (today.week[0] && today.week[0].week_start) || '', items: today.week };
  const maxId = S.history.reduce((m, t) => Math.max(m, t.id || 0), 0);
  if (maxId) localStorage.setItem('zx_last_seen_turn', String(maxId));
}
renderChat = function (view) {
  view.innerHTML = `<div class="chat-page chat-loading"><div class="chat-bg"><img src="${chatBgUrl()}" alt=""></div><div class="chat-veil"></div><div class="home-loading">${spinner('她抬头看见你了…')}</div></div>`;
  loadChatData().then(() => { if (S.route === 'chat') paintChat(view); }).catch(e => {
    if (S.route === 'chat') { view.innerHTML = `<div class="chat-page"><div class="chat-veil"></div>${emptyBlock('link', '连不上她', e.message || '稍后再试')}<button class="btn gold" data-act="openChat">再试一次</button></div>`; }
  });
};
function paintChat(view) {
  const p = S.prefs || {};
  const days = companionDays();
  const hist = S.history || [];
  const lastSeenBefore = Number(localStorage.getItem('zx_last_seen_turn_before') || 0);
  const sceneChips = hist.length ? [] : [
    '今天这件事，我不知道从哪开始',
    '先聊聊我的方向',
    '我有点乱，想说说',
  ];
  view.innerHTML = `
  <div class="chat-page" id="chatPage" data-bg="${p.chat_bg || 'gold'}">
    <div class="chat-bg"><img src="${chatBgUrl()}" alt=""></div>
    <div class="chat-veil"></div>
    <header class="chat-top">
      <button class="icon-btn glass" data-act="goBack" aria-label="返回">${icon('back')}</button>
      <button class="chat-title" data-act="openMentor">
        <img src="${avatarUrl()}" alt="">
        <span class="ct-tx"><b>${esc(mentorName())} ${icon('chevron')}</b><small>第 ${days} 天 · ${esc(stageName(days))} · 已连接</small></span>
      </button>
      <button class="follow-btn ${localStorage.getItem('zx_follow') ? 'on' : ''}" data-act="followMentor">${localStorage.getItem('zx_follow') ? '已关注' : '+ 关注'}</button>
      <button class="icon-btn glass" data-act="openChatMenu" aria-label="菜单">${icon('more')}</button>
    </header>
    <div class="chat-chips">
      <button data-act="openChatWish">${icon('wish')} 许愿池</button>
      <button data-act="openComments">${icon('note')} 评论区</button>
      <button data-act="openChatMemory">${icon('book')} 记忆簿</button>
    </div>
    <div class="chat-log" id="chatLog"></div>
    <button class="to-latest hidden" id="toLatest" data-act="toLatest" aria-label="回到最新">${icon('chevron')}</button>
    <div class="chat-suggest" id="chatSuggest"></div>
    <form class="chat-inputbar" data-form="chat" autocomplete="off">
      <button type="button" class="icon-btn round" data-act="chatMic" aria-label="语音输入">${icon('mic')}</button>
      <div class="chat-field">
        <textarea id="chatInput" rows="1" maxlength="2000" placeholder="发消息给${esc(mentorName())}，由 AI 生成回复"></textarea>
        <button type="button" class="field-bulb" data-act="chatBulb" aria-label="灵感回复">${icon('bulb')}</button>
      </div>
      <button type="button" class="icon-btn round" data-act="openChatPlus" aria-label="更多">${icon('plus')}</button>
      <button type="submit" class="send-btn" id="chatSend" aria-label="发送">${icon('send')}</button>
    </form>
    <p class="chat-disclaimer">内容由 AI 生成 · ${esc(mentorName())}不做诊断，也不替你做决定</p>
  </div>`;
  S.ui.chat.sending = false;
  S.ui.chat.sessionCount = 0;
  paintChatLog(sceneChips);
  setSuggestions(hist.length ? replySuggestions(lastMentorText()) : sceneChips);
  const input = $('#chatInput');
  if (input) {
    if (S.ui.chat.prefill) {
      input.value = S.ui.chat.prefill;
      S.ui.chat.prefill = '';
      setTimeout(() => { input.focus(); autoGrow(input); }, 80);
    }
    input.addEventListener('input', () => autoGrow(input));
    input.addEventListener('keydown', ev => {
      if (ev.key === 'Enter' && !ev.shiftKey) { ev.preventDefault(); submitChatForm(); }
    });
  }
  const log = $('#chatLog');
  log.addEventListener('scroll', () => {
    const b = $('#toLatest');
    if (!b) return;
    const far = log.scrollHeight - log.scrollTop - log.clientHeight > 140;
    b.classList.toggle('hidden', !far);
  });
}
function lastMentorText() {
  const h = S.history || [];
  for (let i = h.length - 1; i >= 0; i--) if (h[i].role === 'mentor') return h[i].content || '';
  return '';
}
function replySuggestions(last) {
  const t = String(last || '');
  if (!t) return ['今天这件事，我不知道从哪开始', '先聊聊我的方向', '我有点乱，想说说'];
  if (/[？?]\s*$/.test(t)) return ['我来说说', '我还没想好', '先换个话题'];
  if (/试试|可以|先做|先从/.test(t)) return ['好，我试试', '有点难', '为什么是这个'];
  return ['为什么这么说', '我试试看', '还有呢'];
}
function paintChatLog(sceneChips = []) {
  const log = $('#chatLog');
  if (!log) return;
  const hist = S.history || [];
  let html = '';
  if (!hist.length) {
    html += `<div class="chat-day"><span>今天</span></div>`;
    html += MsgHtml({ role: 'mentor', content: openingText(), local: true });
  } else {
    let lastDay = '';
    hist.forEach(t => {
      const d = dayLabel(t.created_at);
      if (d && d !== lastDay) { html += '<div class="chat-day"><span>' + esc(d) + '</span></div>'; lastDay = d; }
      html += MsgHtml(t);
    });
  }
  log.innerHTML = html;
  log.scrollTop = log.scrollHeight;
}
function MsgHtml(t) {
  const role = t.role === 'user' ? 'user' : 'mentor';
  const text = esc(t.content || '');
  const proactive = role === 'mentor' && t.meta && t.meta.proactive;
  const local = !t.id;
  return `<div class="msg ${role}${t.meta && t.meta.proactive ? ' proactive' : ''}" data-role="${role}" data-id="${esc(t.id || '')}" data-local="${local ? '1' : ''}" data-text="${text}">
    ${role === 'mentor' ? `<button class="msg-play" data-act="playMsg" aria-label="朗读">${icon('play')}</button>` : ''}
    <div class="msg-body">
      ${proactive ? '<span class="msg-tag">她主动留给你的</span>' : ''}
      <div class="bubble" data-act="msgActions">${text}</div>
    </div>
  </div>`;
}
function appendMsgEl(role, text, opts = {}) {
  const log = $('#chatLog');
  const last = log.querySelector('.msg:last-of-type');
  const sameDay = last && !opts.newDay;
  const el = document.createElement('div');
  el.className = 'msg ' + role + (opts.typing ? ' typing' : '');
  el.dataset.role = role;
  el.dataset.text = text || '';
  el.innerHTML = (role === 'mentor' ? '<button class="msg-play" data-act="playMsg" aria-label="朗读">' + icon('play') + '</button>' : '') +
    '<div class="msg-body">' + (opts.tag ? '<span class="msg-tag">' + esc(opts.tag) + '</span>' : '') + '<div class="bubble" data-act="msgActions"></div></div>';
  if (opts.typing) el.querySelector('.bubble').innerHTML = '<span class="dots"><i></i><i></i><i></i></span>';
  else el.querySelector('.bubble').textContent = text || '';
  log.appendChild(el);
  scrollChat();
  return el;
}
function scrollChat(force = false) {
  const log = $('#chatLog');
  if (!log) return;
  if (force || log.scrollHeight - log.scrollTop - log.clientHeight < 260) {
    log.scrollTop = log.scrollHeight;
    const b = $('#toLatest'); if (b) b.classList.add('hidden');
  }
}
ACTIONS.toLatest = () => scrollChat(true);
function setSuggestions(list) {
  const box = $('#chatSuggest');
  if (!box) return;
  S.ui.chat.suggestions = list || [];
  box.innerHTML = (list || []).map(s => `<button class="suggest-chip" data-act="sendSuggest" data-text="${esc(s)}">${esc(s)}</button>`).join('');
  box.classList.toggle('hidden', !(list || []).length);
}
ACTIONS.sendSuggest = (el) => { const text = el.dataset.text || ''; if (text) sendChat(text); };
ACTIONS.chatBulb = () => {
  const last = lastMentorText();
  const cur = S.ui.chat.suggestions || [];
  const next = replySuggestions(last);
  setSuggestions(next.length && next[0] === cur[0] ? next.slice().reverse() : next);
  $('#chatSuggest')?.classList.remove('hidden');
};
function autoGrow(el) {
  el.style.height = 'auto';
  el.style.height = Math.min(120, el.scrollHeight) + 'px';
}
function submitChatForm() {
  const input = $('#chatInput'); if (!input) return;
  const text = input.value.trim(); if (!text) return;
  if (S.ui.chat.sending) { toast('她还在回上一句'); return; }
  input.value = ''; autoGrow(input);
  sendChat(text);
}
FORMS.chat = (form) => { submitChatForm(); };

async function postChat(text, opts = {}) {
  const stream = opts.stream !== false;
  const res = await fetch('/api/v1/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + S.token },
    body: JSON.stringify({ message: text, stream }),
  });
  const ct = res.headers.get('content-type') || '';
  if (!res.ok) {
    const j = await res.json().catch(() => ({}));
    if (res.status === 401) { clearSession(); showAuth('login'); }
    throw new Error(j.error || '她这会儿没接上，再说一次');
  }
  if (stream && ct.includes('text/event-stream') && res.body) {
    const reader = res.body.getReader();
    const dec = new TextDecoder();
    let buf = '', reply = '', meta = null;
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let idx;
      while ((idx = buf.indexOf('\n\n')) >= 0) {
        const chunk = buf.slice(0, idx); buf = buf.slice(idx + 2);
        for (const line of chunk.split('\n')) {
          if (!line.startsWith('data:')) continue;
          let data; try { data = JSON.parse(line.slice(5).trim()); } catch (e) { continue; }
          if (typeof data.text === 'string') {
            reply = data.text;   // 服务端推的是“当前可见全文”快照，不是增量
            if (opts.onText) opts.onText(reply, data.text);
          }
          if (data.done) {
            meta = data.meta || {};
            if (meta.reply && !reply) reply = meta.reply;
          }
          if (data.error) throw new Error(data.error);
        }
      }
    }
    if (!reply && meta && meta.reply) reply = meta.reply;
    return { reply, meta: meta || {}, mode: (meta && meta.mode) || 'llm' };
  }
  const data = await res.json();
  if (opts.onText && data.reply) opts.onText(data.reply, data.reply);
  return { reply: data.reply || '', meta: data, mode: data.mode || '' };
}
async function sendChat(text) {
  if (!text || S.ui.chat.sending) return;
  S.ui.chat.sending = true;
  const log = $('#chatLog');
  if (log && !log.querySelector('.msg:last-of-type') || (log && !log.dataset.dayStarted)) { /* noop */ }
  if (log) {
    const hasUser = log.querySelector('.msg');
    if (!hasUser) log.innerHTML = '';
  }
  appendMsgEl('user', text);
  const el = appendMsgEl('mentor', '', { typing: true });
  const bubble = el.querySelector('.bubble');
  el.classList.add('streaming');
  setSuggestions([]);
  try {
    const out = await postChat(text, {
      stream: true,
      onText: (full) => {
        el.classList.remove('typing');
        bubble.textContent = full;
        el.dataset.text = full;
        scrollChat();
      },
    });
    el.classList.remove('typing', 'streaming');
    const reply = out.reply || '我这会儿断了，回不了你。过几分钟再试一次。';
    bubble.textContent = reply;
    el.dataset.text = reply;
    const meta = out.meta || {};
    if (meta.degraded) {
      appendSystemNote(meta.degraded);
    }
    if ((meta.applied_updates && meta.applied_updates.length) || (meta.updates && meta.updates.length)) {
      toast('她记下了你的新情况，档案跟着改了');
    }
    if (meta.preferences_updated) {
      api('/api/v1/preferences').then(p => { S.prefs = p; applyPrefs(); }).catch(() => {});
      toast('称呼记下了');
    }
    const mid = meta.turn_id ? String(meta.turn_id) : 'local-m-' + Date.now();
    el.dataset.id = mid;
    S.history.push({ id: 'local-u-' + Date.now(), role: 'user', content: text, created_at: new Date().toISOString(), meta: {} });
    S.history.push({ id: mid, role: 'mentor', content: reply, created_at: new Date().toISOString(), meta });
    if (meta.followup && meta.followup.question) {
      const fq = meta.followup;
      const fqEl = appendMsgEl('mentor', fq.question);
      const fqId = meta.followup_turn_id ? String(meta.followup_turn_id) : 'local-fq-' + Date.now();
      if (fqEl) { fqEl.dataset.id = fqId; fqEl.dataset.text = fq.question; fqEl.dataset.topic = fq.topic || ''; }
      S.history.push({ id: fqId, role: 'mentor', content: fq.question, created_at: new Date().toISOString(), meta: { followup: true } });
    }
    setSuggestions(replySuggestions(reply));
    scrollChat(true);
    if (meta.notice) toast(meta.notice);
    try { api('/api/v1/state').then(st => { S.state = st; }).catch(() => {}); } catch (e) {}
  } catch (e) {
    el.classList.remove('typing', 'streaming');
    const msg = e.message || '她这会儿没接上，再说一次';
    bubble.textContent = msg;
    el.dataset.text = msg;
    appendSystemNote('这句话没送达，或者她的回复断了。');
  } finally {
    S.ui.chat.sending = false;
  }
}
function appendSystemNote(text) {
  const log = $('#chatLog'); if (!log) return;
  const d = document.createElement('div');
  d.className = 'chat-system';
  d.textContent = text;
  log.appendChild(d);
  scrollChat();
}
ACTIONS.chatMic = () => {
  const rec = makeRecognizer((text) => {
    const input = $('#chatInput');
    if (input) { input.value = text; autoGrow(input); input.focus(); }
    toast('听到了。确认一下再发');
  });
  if (!rec) { toast('这个浏览器没有语音识别，先用文字'); return; }
  try { rec.start(); toast('她在听，说完会自动填进输入框'); } catch (e) { toast('再说一次'); }
};
ACTIONS.openChatPlus = () => {
  openSheet(`
    <div class="plus-sheet">
      <button class="plus-row" data-act="openToday"><span>${icon('flag')}</span><div><b>今天的一件事</b><small>${esc((S.today && S.today.current && S.today.current.title) || '今天还没排事')}</small></div></button>
      <button class="plus-row" data-act="openWishSheet"><span>${icon('wish')}</span><div><b>许愿池</b><small>留一个愿望，到期她来问</small></div></button>
      <button class="plus-row" data-act="goMemory"><span>${icon('book')}</span><div><b>记忆簿</b><small>她记住的你</small></div></button>
      <button class="plus-row" data-act="openCallChooser"><span>${icon('phone')}</span><div><b>语音通话</b><small>听她说话，也可以说话给她听</small></div></button>
    </div>`, { title: '还能做点什么' });
};
ACTIONS.openChatWish = () => openSheet(`
  <div class="wish-quick">
    <p class="sheet-lead">许个愿。到期她来问你，不催也不扣分。</p>
    <form class="wish-form" data-form="wish">
      <label class="fld"><span>我想…</span><input id="wishText" maxlength="120" placeholder="比如：这周投出十份简历" required></label>
      <label class="fld"><span>到期日</span><input id="wishDue" type="date" value="${defaultDue(7)}" min="${defaultDue(0)}" required></label>
      <button class="btn gold wide" type="submit">放进许愿池</button>
    </form>
    <button class="text-link sheet-link" data-act="openWishSheet">看看所有愿望</button>
  </div>`, { title: '许愿池' });
ACTIONS.openChatMemory = () => { closeSheet(); navigate('#/memory'); };
ACTIONS.openChatMenu = () => {
  openSheet(`
    <div class="menu-sheet">
      <div class="label-row"><span>聊天背景</span></div>
      <div class="bg-pick-row">
        ${CHAT_BGS.map(b => `<button class="bg-pick ${ (S.prefs.chat_bg || 'gold') === b.id ? 'on' : ''} bg-${b.id}" data-act="setChatBg" data-val="${b.id}"><span></span><b>${b.name}</b></button>`).join('')}
      </div>
      <div class="menu-rows">
        <button class="plus-row" data-act="gotoVoice"><span>${icon('volume')}</span><div><b>她的声音</b><small>${esc((VOICE_PARAMS[currentVoice()] || {}).label || '温柔')} · 去创作里换</small></div></button>
        <button class="plus-row" data-act="openCallChooser"><span>${icon('phone')}</span><div><b>语音通话</b><small>和她打个电话</small></div></button>
        <button class="plus-row" data-act="openChatMemory"><span>${icon('book')}</span><div><b>记忆簿</b><small>她记住的你</small></div></button>
      </div>
      <p class="sheet-fine">你和她的对话，只有你们看得见。</p>
    </div>`, { title: '对话设置' });
};
ACTIONS.setChatBg = async (el) => {
  try {
    S.prefs = await api('/api/v1/preferences', { method: 'POST', body: JSON.stringify({ chat_bg: el.dataset.val }) });
    applyPrefs(); closeSheet();
    const page = $('#chatPage'); if (page) page.dataset.bg = S.prefs.chat_bg;
    toast('聊天背景换好了');
  } catch (e) { toast(e.message || '没有换成'); }
};
ACTIONS.gotoVoice = () => { closeSheet(); S.ui.createStep = 'voice'; navigate('#/create'); };
ACTIONS.followMentor = (el) => {
  const on = !el.classList.contains('on');
  localStorage.setItem('zx_follow', on ? '1' : '');
  el.classList.toggle('on', on); el.textContent = on ? '已关注' : '+ 关注';
  toast(on ? '关注了。她不会因此更黏你' : '已取消关注。她还在');
};
ACTIONS.playMsg = (el, ev) => {
  if (ev) ev.stopPropagation();
  const msg = el.closest('.msg'); if (!msg) return;
  const text = msg.dataset.text || msg.querySelector('.bubble')?.textContent || '';
  if (_speaking) { stopSpeak(); el.classList.remove('playing'); return; }
  el.classList.add('playing');
  speakText(text, currentVoice(), { silent: false });
  setTimeout(() => el.classList.remove('playing'), 1200);
};
ACTIONS.msgActions = (el) => {
  const msg = el.closest('.msg'); if (!msg) return;
  const role = msg.dataset.role; const text = msg.dataset.text || el.textContent || '';
  if (!text) return;
  S.ui.chat.pendingText = text;
  S.ui.chat.pendingMsgEl = msg;
  openSheet(`
    <div class="msg-action-sheet">
      <div class="msg-quote">${esc(text.slice(0, 160))}</div>
      ${role === 'mentor' ? `
        ${msg.dataset.id ? `
        <button class="plus-row" data-act="retryMsg"><span>${icon('spark')}</span><div><b>换个说法</b><small>意思差不多，措辞换一遍</small></div></button>
        <button class="plus-row" data-act="editMsg"><span>${icon('edit')}</span><div><b>我自己改这句</b><small>留下你想听的那句话</small></div></button>
        <div class="score-chips"><button data-act="scoreMsg" data-val="good">说到了</button><button data-act="scoreMsg" data-val="bad">没说到点上</button></div>` : ''}
        <button class="plus-row" data-act="saveStarFromText"><span>${icon('star')}</span><div><b>收进星念</b><small>把这句话做成一张卡片</small></div></button>
        <button class="plus-row" data-act="readPending"><span>${icon('volume')}</span><div><b>听她念一遍</b><small>用她现在的声线</small></div></button>` : ''}
      <button class="plus-row" data-act="copyPending"><span>${icon('copy')}</span><div><b>复制</b><small>把这句话带走</small></div></button>
    </div>`, { title: role === 'mentor' ? '这句话' : '我刚说的' });
};
ACTIONS.saveStarFromText = async () => {
  const text = (S.ui.chat.pendingText || '').slice(0, 240);
  if (!text) return;
  const themes = ['gold', 'rose', 'night', 'dawn'];
  try {
    const r = await api('/api/v1/stars', { method: 'POST', body: JSON.stringify({ quote: text, source: 'chat', from: mentorName(), theme: themes[Math.floor(Math.random() * themes.length)] }) });
    if (r.card) S.stars = [r.card, ...(S.stars || [])];
    closeSheet(); toast('收进星念了。可以在「记忆簿 → 星念」看到');
  } catch (e) { toast(e.message || '没有收进去'); }
};
ACTIONS.copyPending = () => copyText(S.ui.chat.pendingText || '');
ACTIONS.readPending = () => { speakText(S.ui.chat.pendingText || '', currentVoice()); };
ACTIONS.retryMsg = async () => {
  const msg = S.ui.chat.pendingMsgEl;
  const id = msg && msg.dataset.id;
  if (!id) { closeSheet(); toast('这句还没存好，先重进一次对话'); return; }
  closeSheet();
  const bubble = msg.querySelector('.bubble'); if (!bubble) return;
  const old = bubble.textContent;
  bubble.innerHTML = '<span class="dots"><i></i><i></i><i></i></span>';
  try {
    const r = await api('/api/v1/chat/retry', { method: 'POST', body: JSON.stringify({ turn_id: Number(id) }) });
    if (!r.ok) throw new Error(r.error || '她这会儿换不了说法');
    bubble.textContent = r.reply; msg.dataset.text = r.reply;
    const h = (S.history || []).find(x => String(x.id) === String(id)); if (h) h.content = r.reply;
    toast('换了个说法');
  } catch (e) {
    bubble.textContent = old;
    toast(e.message || '没换成，再说一次');
  }
};
ACTIONS.editMsg = async () => {
  const msg = S.ui.chat.pendingMsgEl;
  const id = msg && msg.dataset.id;
  if (!id) { closeSheet(); toast('这句还没存好'); return; }
  const old = msg.dataset.text || '';
  const v = window.prompt('改成你想留下的说法（只改这一句）', old.slice(0, 500));
  if (v === null) return;
  const text = v.trim();
  if (!text || text === old) return;
  try {
    const r = await api('/api/v1/chat/retry', { method: 'POST', body: JSON.stringify({ turn_id: Number(id), text }) });
    const bubble = msg.querySelector('.bubble'); if (bubble) bubble.textContent = r.reply;
    msg.dataset.text = r.reply;
    const h = (S.history || []).find(x => String(x.id) === String(id)); if (h) h.content = r.reply;
    closeSheet(); toast('按你的话记下了');
  } catch (e) { toast(e.message || '没有改成'); }
};
ACTIONS.scoreMsg = (el) => {
  const val = el.dataset.val === 'good' ? 'good' : 'bad';
  logEvent('reply_score', val + ': ' + (S.ui.chat.pendingText || '').slice(0, 60));
  closeSheet(); toast('记下了');
};

/* ============================================================
   语音通话
   ============================================================ */
function openCallChooser() {
  openSheet(`
    <div class="call-choose">
      <p class="sheet-lead">这通电话，想怎么聊？</p>
      <div class="call-scenes">
        ${[['talk', '只是想说说话', '她听着，不急着给方案', 'heart'], ['today', '今天这件事', '把今天那件小事过一遍', 'flag'], ['review', '复盘这周', '回头看一眼，下周轻一点', 'calendar'], ['sleep', '睡前聊两句', '说完就睡，不拖堂', 'clock']].map(s => `
          <button class="call-scene" data-act="startCall" data-key="${s[0]}"><span>${icon(s[3])}</span><div><b>${s[1]}</b><small>${s[2]}</small></div></button>`).join('')}
      </div>
      <p class="sheet-fine">通话由设备语音合成朗读；语音识别是否可用，取决于你的浏览器。</p>
    </div>`, { title: '给知夏打个电话' });
}
ACTIONS.startCall = (el) => { closeSheet(); openCall(el.dataset.key || 'talk'); };
const CALL_GREETING = {
  talk: () => (userCall() ? userCall() + '，' : '') + '我在。今天怎么样？',
  today: () => '今天那件事，想从哪儿开始？',
  review: () => '这周过得怎么样。挑一件说就行。',
  sleep: () => '这会儿了。慢慢说，说完就睡。',
};
function openCall(sceneKey = 'talk') {
  S.ui.chat.call = { active: true, scene: sceneKey, startedAt: Date.now(), muted: false, transcript: [], busy: false, timer: null };
  const root = $('#callRoot');
  root.innerHTML = `
  <div class="call-screen" id="callScreen">
    <div class="call-bg"><img src="${heroUrl()}" alt=""></div>
    <div class="call-veil"></div>
    <div class="call-top">
      <span class="eyebrow">✦ 通话中</span>
      <b>${esc(mentorName())}</b>
      <small id="callTimer">00:00</small>
    </div>
    <div class="call-wave"><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i></div>
    <div class="call-caption" id="callCaption"></div>
    <div class="call-log" id="callLog"></div>
    <form class="call-input hidden" id="callInputForm" data-form="call">
      <input id="callInput" placeholder="打字给${esc(mentorName())}…" autocomplete="off" maxlength="500">
      <button type="submit" class="send-btn" aria-label="发送">${icon('send')}</button>
    </form>
    <div class="call-controls">
      <button class="call-ctl" data-act="toggleCallMute" aria-label="静音">${icon('volume')}<span>声音</span></button>
      <button class="call-ctl" data-act="toggleCallKeyboard" aria-label="键盘">${icon('keyboard')}<span>打字</span></button>
      <button class="call-ctl" data-act="toggleCallMic" aria-label="麦克风">${icon('mic')}<span>说话</span></button>
      <button class="call-ctl hangup" data-act="hangupCall" aria-label="挂断">${icon('hangup')}<span>挂断</span></button>
    </div>
    <p class="call-fine">内容由 AI 生成 · 设备语音合成朗读</p>
  </div>`;
  S.ui.chat.call.timer = setInterval(() => {
    const c = S.ui.chat.call; if (!c || !c.active) return;
    const sec = Math.floor((Date.now() - c.startedAt) / 1000);
    const t = $('#callTimer'); if (t) t.textContent = String(Math.floor(sec / 60)).padStart(2, '0') + ':' + String(sec % 60).padStart(2, '0');
  }, 1000);
  const greet = (CALL_GREETING[sceneKey] || CALL_GREETING.talk)();
  callSay('mentor', greet, true);
  setTimeout(() => speakText(greet, currentVoice(), { silent: true }), 400);
  logEvent('call_start', sceneKey);
}
function callSay(role, text, speak = false) {
  const c = S.ui.chat.call; if (!c) return;
  c.transcript.push({ role, text });
  const log = $('#callLog');
  if (log) {
    const el = document.createElement('div');
    el.className = 'call-line ' + role;
    el.innerHTML = '<b>' + (role === 'user' ? '你' : esc(mentorName())) + '</b><p>' + esc(text) + '</p>';
    log.appendChild(el);
    log.scrollTop = log.scrollHeight;
  }
  const cap = $('#callCaption');
  if (cap) cap.textContent = text;
  if (speak && !c.muted) speakText(text, currentVoice(), { silent: true });
}
async function callSend(text) {
  const c = S.ui.chat.call; if (!c || !text || c.busy) return;
  c.busy = true;
  callSay('user', text, false);
  const cap = $('#callCaption'); if (cap) cap.textContent = '她在想…';
  try {
    const out = await postChat(text, { stream: false });
    c.busy = false;
    callSay('mentor', out.reply || '我这会儿断了。', true);
    S.history.push({ id: 'local-u-' + Date.now(), role: 'user', content: text, created_at: new Date().toISOString(), meta: {} });
    S.history.push({ id: 'local-m-' + Date.now(), role: 'mentor', content: out.reply || '', created_at: new Date().toISOString(), meta: out.meta || {} });
  } catch (e) {
    c.busy = false;
    callSay('mentor', e.message || '这会儿没接上，再说一次。', true);
  }
}
FORMS.call = (form) => {
  const input = $('#callInput'); if (!input) return;
  const text = input.value.trim(); if (!text) return;
  input.value = ''; callSend(text);
};
ACTIONS.toggleCallKeyboard = () => {
  const f = $('#callInputForm'); if (!f) return;
  f.classList.toggle('hidden');
  if (!f.classList.contains('hidden')) $('#callInput')?.focus();
};
ACTIONS.toggleCallMute = (el) => {
  const c = S.ui.chat.call; if (!c) return;
  c.muted = !c.muted;
  if (c.muted) stopSpeak();
  el.classList.toggle('on', c.muted);
  el.innerHTML = icon(c.muted ? 'mute' : 'volume') + '<span>' + (c.muted ? '已静音' : '声音') + '</span>';
};
let _callRec = null;
ACTIONS.toggleCallMic = (el) => {
  const c = S.ui.chat.call; if (!c) return;
  if (!_callRec) _callRec = makeRecognizer((text) => { if (text) callSend(text); el.classList.remove('on'); });
  if (!_callRec) { toast('这个浏览器没有语音识别，用「打字」和她说'); return; }
  try {
    if (el.classList.contains('on')) { _callRec.stop(); el.classList.remove('on'); }
    else { _callRec.start(); el.classList.add('on'); toast('她在听'); }
  } catch (e) { toast('再说一次'); }
};
ACTIONS.hangupCall = () => {
  const c = S.ui.chat.call;
  if (c) { c.active = false; clearInterval(c.timer); }
  S.ui.chat.call = null;
  stopSpeak();
  try { if (_callRec) _callRec.stop(); } catch (e) {}
  const root = $('#callRoot'); if (root) root.innerHTML = '';
  logEvent('call_end', '');
  if (S.route === 'chat') renderChat($('#view'));
  if (c && c.transcript && c.transcript.length > 1) toast('挂了。刚才说的话，她都记着');
};
