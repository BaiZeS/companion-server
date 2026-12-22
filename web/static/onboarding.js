'use strict';

/* ============================================================
   知夏 · 星野形态前端 — 建档向导、任务、方向、知识、许愿池、回音壁、复盘、设置等
   ============================================================ */

async function refreshAfterChange() {
  try { const st = await api('/api/v1/state'); if (st) S.state = st; } catch (e) {}
  await refreshShell().catch(() => {});
  await loadHomeData().catch(() => {});
  if (S.route === 'chat') return;   // 聊天页不要因为后台刷新被重建
  renderRoute();
}

/* ============================================================
   首次建档向导
   ============================================================ */
renderOnboarding = function (view) {
  if (!S.ui.onboarding) {
    S.ui.onboarding = { step: 0, answers: {}, cards: [], loading: true, submitting: false, result: null };
    view.innerHTML = `<div class="ob-screen ob-loading">${spinner('她在准备几个问题…')}</div>`;
    Promise.all([
      api('/api/v1/cards'),
      api('/api/v1/profile/entries').catch(() => ({ entries: [] })),
    ]).then(([c, e]) => {
      const ob = S.ui.onboarding;
      ob.cards = c.cards || [];
      ob.loading = false;
      (e.entries || []).forEach(en => {
        if (['option', 'own'].includes(en.source) && ob.cards.some(x => x.id === en.card)) ob.answers[en.card] = en.raw;
      });
      if (S.route === 'onboarding') paintOnboarding(view);
    }).catch(err => { if (S.route === 'onboarding') { view.innerHTML = `<div class="ob-screen ob-loading">${emptyBlock('compass', '问题没拿过来', err.message || '稍后再试')}<button class="btn gold" data-act="goHome">先回首页</button></div>`; } });
    return;
  }
  paintOnboarding(view);
};
function paintOnboarding(view) {
  const ob = S.ui.onboarding;
  if (!ob) return;
  if (ob.loading) { view.innerHTML = `<div class="ob-screen ob-loading">${spinner('她在准备几个问题…')}</div>`; return; }
  if (ob.step === 'result' && ob.result) { paintOnboardingResult(view); return; }
  if (ob.submitting) {
    view.innerHTML = `<div class="ob-screen ob-submitting">
      <div class="ob-orbit"><span class="orb-core">${icon('spark')}</span><i></i><i></i><i></i></div>
      <span class="eyebrow">✦ 正在建档</span><h1>知夏正在读<br>你写下的事</h1><p>她不会替你下结论。她先按这些，给你三条可以走的路。</p>
    </div>`;
    return;
  }
  if (ob.step === 0) {
    view.innerHTML = `
    <div class="ob-screen ob-intro">
      <img class="ob-bg" src="${heroUrl()}" alt=""><div class="ob-veil"></div>
      <div class="ob-top"><span class="auth-mark">${icon('spark')}<span>知夏</span></span><button class="text-link light" data-act="obSkip">先自己逛逛</button></div>
      <div class="ob-intro-copy">
        <span class="eyebrow">✦ 先认识你，才谈得上陪你</span>
        <h1>她想知道，<br>你正站在哪里。</h1>
        <p>8 个问题，约 2 分钟。没有标准答案，<br>之后都能改，删了也会真的删掉。</p>
        <div class="ob-intro-actions">
          <button class="btn gold wide big" data-act="obStart">开始，让知夏认识我</button>
          <span>答完会得到：三条方向假设 · 今天的一件事</span>
        </div>
      </div>
    </div>`;
    return;
  }
  const idx = clampInt(Number(ob.step) - 1, 0, ob.cards.length - 1);
  const card = ob.cards[idx];
  if (!card) { view.innerHTML = `<div class="ob-screen">${emptyBlock('compass', '这题走丢了', '回首页再试一次。')}<button class="btn gold" data-act="obSkip">回首页</button></div>`; return; }
  const picked = ob.answers[card.id];
  const pct = Math.round((idx + 1) / ob.cards.length * 100);
  view.innerHTML = `
  <div class="ob-screen ob-question">
    <div class="ob-head">
      <button class="icon-btn" data-act="obPrev" aria-label="上一题">${icon('back')}</button>
      <div class="ob-progress"><span>${idx + 1} / ${ob.cards.length}</span><div class="ob-bar"><i style="width:${pct}%"></i></div></div>
      <button class="text-link light" data-act="obSkip">先逛逛</button>
    </div>
    <div class="ob-q-card">
      <span class="ob-label">${esc(card.label)}</span>
      <h1>${esc(card.title)}</h1>
      <p class="ob-hint">${esc(card.hint || '')}</p>
      <div class="ob-options">
        ${(card.options || []).map((o, i) => `<button class="ob-opt ${picked === o.v ? 'on' : ''}" data-act="obPick" data-val="${esc(o.v)}">
          <span class="ob-opt-mark">${String.fromCharCode(65 + i)}</span><span class="ob-opt-tx">${esc(o.label)}</span><span class="ob-opt-check">${icon('check')}</span></button>`).join('')}
      </div>
    </div>
    <div class="ob-foot">
      <span class="ob-foot-note">${picked ? '选好了。不对就再点别的。' : '选一个最接近的，不必最准确。'}</span>
      <button class="btn gold wide" data-act="obNext" ${picked ? '' : 'disabled'}>${idx + 1 === ob.cards.length ? '写完了，见知夏' : '下一步'} ${icon('chevron')}</button>
    </div>
  </div>`;
}
function paintOnboardingResult(view) {
  const ob = S.ui.onboarding;
  const r = ob.result || {};
  const res = r.result || r;
  const today = r.today || S.today && S.today.current;
  const cons = (res.constraints || []).filter(c => c.value && c.value !== '未填').slice(0, 5);
  const dirs = res.directions || [];
  view.innerHTML = `
  <div class="ob-screen ob-result">
    <div class="ob-result-head">
      <span class="eyebrow">✦ 她认识你了</span>
      <h1>知夏记住的不是答案，<br>是你现在的处境。</h1>
      <div class="ob-tags">${cons.map(c => `<span>${esc(onbChip(c))}</span>`).join('')}</div>
    </div>
    <section class="ob-result-block">
      <div class="section-head"><h3>她现在的三个判断</h3><span class="fine">不是结论，可随时改</span></div>
      <div class="ob-dir-list">
        ${dirs.map((d, i) => `<article class="ob-dir"><span class="ob-dir-no">0${i + 1}</span><div><b>${esc(d.name)}</b><p>${esc(d.fit || '')}</p><small>第一步：${esc(d.first_step || '')}</small></div></article>`).join('')}
      </div>
    </section>
    ${today ? `<section class="ob-result-block"><div class="section-head"><h3>今天，先做这一件</h3></div>
      <div class="ob-today"><span class="eyebrow">今天的一件事</span><b>${esc(today.title)}</b><p>${esc(today.why || '')}</p><small>${esc(today.cost || '')} · ${esc(today.verify_by || '自己核对')}</small></div></section>` : ''}
    <div class="ob-result-actions">
      <button class="btn gold wide big" data-act="obFinish">${icon('link')} 开始和知夏连接</button>
      <button class="text-link light" data-act="obFinish">先看看首页</button>
    </div>
    <p class="ob-fine">这些判断写在你的档案里。你可以在「记忆簿 → 档案」里随时改。</p>
  </div>`;
}
ACTIONS.obStart = () => { const ob = S.ui.onboarding; if (!ob) return; ob.step = 1; paintOnboarding($('#view')); window.scrollTo(0, 0); };
ACTIONS.obSkip = () => { localStorage.setItem('zx_skip_intake', '1'); S.ui.onboarding = null; navigate('#/home', true); toast('随时可以在首页让知夏认识你'); };
ACTIONS.obPick = (el) => {
  const ob = S.ui.onboarding; const idx = Number(ob.step) - 1; const card = ob.cards[idx];
  if (!card) return;
  ob.answers[card.id] = el.dataset.val;
  const y = $('#view').scrollTop; paintOnboarding($('#view')); $('#view').scrollTop = y;
};
ACTIONS.obPrev = () => { const ob = S.ui.onboarding; if (ob.step > 1) { ob.step -= 1; paintOnboarding($('#view')); } else { ob.step = 0; paintOnboarding($('#view')); } };
ACTIONS.obNext = async () => {
  const ob = S.ui.onboarding; if (!ob) return;
  const idx = Number(ob.step) - 1; const card = ob.cards[idx];
  if (!card || !ob.answers[card.id]) { toast('先选一个最接近的'); return; }
  if (idx + 1 < ob.cards.length) { ob.step += 1; paintOnboarding($('#view')); $('#view').scrollTop = 0; return; }
  ob.submitting = true; paintOnboarding($('#view'));
  try {
    const res = await api('/api/v1/cards', { method: 'POST', body: JSON.stringify({ cards: ob.answers }) });
    ob.result = res;
    try { const st = await api('/api/v1/state'); S.state = st; } catch (e) {}
    try { await refreshShell(); } catch (e) {}
    try {
      const t = res.today && res.today.title;
      if (t) {
        const st = await api('/api/v1/stars', { method: 'POST', body: JSON.stringify({ quote: '你写下的第一步：' + t, source: 'onboarding', from: mentorName(), theme: 'gold' }) });
        if (st.card) S.stars = [st.card, ...(S.stars || [])];
      }
    } catch (e) {}
    ob.submitting = false; ob.step = 'result';
    paintOnboarding($('#view'));
    $('#view').scrollTop = 0;
  } catch (e) {
    ob.submitting = false; paintOnboarding($('#view'));
    toast(e.message || '没有建档成功，再试一次');
  }
};
ACTIONS.obFinish = async () => {
  localStorage.removeItem('zx_skip_intake');
  S.ui.onboarding = null;
  await refreshAfterChange();
  navigate('#/home', true);
  toast('她在首页等你');
};
ACTIONS.goHome = () => navigate('#/home');

/* ============================================================
   任务 / 周计划
   ============================================================ */
function findCurrent() { return S.today && S.today.current; }
function findCandidate(id) { return ((S.today && S.today.candidates) || []).find(c => c.id === id); }
function taskDetailHtml(t, isCurrent) {
  return `
    <div class="task-sheet">
      <span class="eyebrow">✦ 今天的一件事</span>
      <h3>${esc(t.title)}</h3>
      <p class="task-why">${esc(t.why || '')}</p>
      <div class="task-grid">
        <div><span>完成标准</span><b>${esc(t.done_def || '做到你说过的那件事')}</b></div>
        <div><span>要花多久</span><b>${esc(t.cost || '—')}</b></div>
        <div><span>怎么算做到了</span><b>${esc(t.verify_by || t.verify || '自己核对')}</b></div>
        <div><span>截止</span><b>${esc((t.due || '').slice(0, 10) || '今天')}</b></div>
      </div>
      ${t.basis && t.basis.claim ? `<p class="task-basis">依据：${esc(t.basis.claim)}（${esc(t.basis.evidence_level || '')} · ${esc((t.basis.valid_from || '').slice(0, 10))}）</p>` : ''}
      <div class="sheet-actions">
        ${isCurrent ? (t.status === 'done'
          ? '<div class="done-note">' + icon('check') + ' 今天这件事已经做完了。</div>'
          : '<button class="btn gold wide" data-act="todayDone">' + icon('check') + ' 做完了</button><button class="btn ghost wide" data-act="todayRest">今天不想动</button>')
        : '<button class="btn gold wide" data-act="pickToday" data-id="' + esc(t.id) + '">就做这件</button>'}
        <button class="btn ghost wide" data-act="openSwap">${icon('spark')} 看看别的</button>
      </div>
      ${isCurrent ? '<button class="text-link sheet-link" data-act="goChat">做的时候卡住了？去和知夏说</button>' : ''}
    </div>`;
}
ACTIONS.openToday = (el) => {
  const t = findCurrent();
  if (!t) { toast('今天还没有排定的事，可以先和知夏聊聊'); return; }
  openSheet(taskDetailHtml(t, true), { title: '今天' });
};
ACTIONS.todayDone = async (el) => {
  const t = findCurrent(); if (!t) return;
  try {
    await api('/api/v1/today/status', { method: 'POST', body: JSON.stringify({ task_id: t.id, status: 'done' }) });
    closeSheet(); logEvent('task_done', t.title);
    await refreshAfterChange();
    toast('做完了。今天这一件，算数');
  } catch (e) { toast(e.message || '没有记上'); }
};
ACTIONS.todayRest = async (el) => {
  const t = findCurrent(); if (!t) return;
  try {
    await api('/api/v1/today/status', { method: 'POST', body: JSON.stringify({ task_id: t.id, status: 'rest' }) });
    closeSheet(); logEvent('task_rest', t.title);
    await refreshAfterChange();
    toast('今天不动。我把它挪到明天，不催你');
  } catch (e) { toast(e.message || '没有记上'); }
};
ACTIONS.openSwap = (el) => {
  if (el && el.dataset.stop) { el.stopPropagation(); }
  const cands = (S.today && S.today.candidates) || [];
  const cur = findCurrent();
  openSheet(`
    <div class="swap-sheet">
      <p class="sheet-lead">这几件都可以。挑一件今天做得动的。</p>
      <div class="swap-list">
        ${cands.map(c => `<div class="swap-item"><div class="swap-tx"><b>${esc(c.title)}</b><small>${esc(c.cost || '')} · ${esc(c.verify || '自己核对')}</small></div><button class="btn gold sm" data-act="pickToday" data-id="${esc(c.id)}">就这件</button></div>`).join('')}
      </div>
      <form class="swap-own" data-form="ownTask">
        <label class="fld"><span>或者，你自己写一件</span><input id="ownTaskInput" maxlength="80" placeholder="今天想做的一件小事"></label>
        <button class="btn ghost wide" type="submit">就用这件</button>
      </form>
      ${cur ? '<button class="text-link sheet-link" data-act="openToday">回到现在这件</button>' : ''}
    </div>`, { title: '换一件', sub: '今天不着急，一件就够' });
};
ACTIONS.openTaskCandidate = (el) => {
  const c = findCandidate(el.dataset.id);
  if (!c) return;
  const cur = findCurrent();
  if (cur && cur.title === c.title) { openSheet(taskDetailHtml(cur, true), { title: '今天' }); return; }
  openSheet(`
    <div class="task-sheet">
      <span class="eyebrow">✦ 换一件</span><h3>${esc(c.title)}</h3>
      <p class="task-why">${esc(c.why || '')}</p>
      <div class="task-grid">
        <div><span>完成标准</span><b>${esc(c.done_def || '—')}</b></div>
        <div><span>要花多久</span><b>${esc(c.cost || '—')}</b></div>
        <div><span>怎么算做到了</span><b>${esc(c.verify || '自己核对')}</b></div>
        <div><span>截止</span><b>${esc((c.due || '').slice(0, 10))}</b></div>
      </div>
      <div class="sheet-actions">
        <button class="btn gold wide" data-act="pickToday" data-id="${esc(c.id)}">就做这件</button>
        <button class="btn ghost wide" data-act="closeSheet">先看看</button>
      </div>
    </div>`, { title: '今天' });
};
ACTIONS.pickToday = async (el) => {
  try {
    await api('/api/v1/today/pick', { method: 'POST', body: JSON.stringify({ task_id: el.dataset.id }) });
    closeSheet(); logEvent('pick_task', el.dataset.id);
    await refreshAfterChange();
    toast('好，今天就这一件');
  } catch (e) { toast(e.message || '没有换成'); }
};
FORMS.ownTask = async (form) => {
  const text = $('#ownTaskInput').value.trim();
  if (!text) { toast('写一件想做的'); return; }
  try {
    await api('/api/v1/today/pick', { method: 'POST', body: JSON.stringify({ own_text: text }) });
    closeSheet(); await refreshAfterChange(); toast('写下的这件事，今天就做它');
  } catch (e) { toast(e.message || '没有记上'); }
};
ACTIONS.toggleWeek = async (el) => {
  try {
    await api('/api/v1/week/status', { method: 'POST', body: JSON.stringify({ item_id: el.dataset.id, status: el.dataset.status || 'done' }) });
    await refreshAfterChange();
    if (el.dataset.status === 'done') toast('做完了');
  } catch (e) { toast(e.message || '没有记上'); }
};
ACTIONS.replanWeek = async () => {
  try {
    await api('/api/v1/week/plan', { method: 'POST', body: '{}' });
    await refreshAfterChange(); toast('按这周的情况重排了');
  } catch (e) { toast(e.message || '没有排成'); }
};

/* ============================================================
   星光榜 / 方向 / 知识卡
   ============================================================ */
ACTIONS.openStarBoard = () => {
  const dirs = [...(S.directions || [])].sort((a, b) => ((b.evidence || []).length - (a.evidence || []).length) || ((a.status === 'kept' ? -1 : 0) - (b.status === 'kept' ? -1 : 0)));
  openSheet(`
    <div class="starboard">
      <div class="starboard-head"><span class="sb-crown">${icon('trophy')}</span><div><b>星光榜</b><small>不是别人的排名，是你这三条路此刻的光</small></div></div>
      ${dirs.length ? dirs.map((d, i) => `
        <button class="sb-row" data-act="openDirection" data-id="${esc(d.id)}">
          <span class="sb-rank ${i === 0 ? 'top' : ''}">${i + 1}</span>
          <span class="sb-tx"><b>${esc(d.name)}</b><small>${esc((d.fit || '').slice(0, 36))}</small></span>
          <span class="sb-right"><i class="pill ${statusClass(d.status)}">${statusText(d.status)}</i><em>${(d.evidence || []).length} 条依据</em></span>
        </button>`).join('') : emptyBlock('trophy', '榜单还空着', '完成建档后，你的三条路会出现在这里。')}
      <p class="sheet-fine">只看依据与进展，不按“热度”逼你选。</p>
    </div>`, { title: '星光榜 · 三条路' });
};
ACTIONS.openDirection = (el) => {
  const d = (S.directions || []).find(x => x.id === el.dataset.id); if (!d) return;
  const ev = d.evidence || [];
  openSheet(`
    <div class="dir-sheet">
      <div class="dir-sheet-head"><span class="pill ${statusClass(d.status)}">${statusText(d.status)}</span><span class="dir-ev">${ev.length} 条依据</span></div>
      <h3>${esc(d.name)}</h3>
      <p class="dir-fit-full">${esc(d.fit || '')}</p>
      <div class="task-grid">
        <div><span>第一步</span><b>${esc(d.first_step || '—')}</b></div>
        <div><span>时间窗</span><b>${esc(d.window || '—')}</b></div>
        <div><span>代价</span><b>${esc(d.cost || '—')}</b></div>
        <div><span>能退吗</span><b>${esc(d.reversible || '—')}</b></div>
        <div class="wide"><span>什么时候该停</span><b>${esc(d.exit_rule || '—')}</b></div>
        ${d.note ? '<div class="wide"><span>你写下的理由</span><b>' + esc(d.note) + '</b></div>' : ''}
      </div>
      ${ev.length ? '<div class="dir-basis"><h4>她看到的依据</h4>' + ev.map(e => '<div class="basis-item"><span>' + esc(e.level || e.evidence_level || '') + ' · ' + esc((e.valid_from || '').slice(0, 10)) + '</span><p>' + esc(e.claim || '') + '</p></div>').join('') + '</div>' : '<p class="sheet-fine">这条目前没有知识卡支撑，是结构性判断。她不会把它说成事实。</p>'}
      <div class="dir-actions">
        <button class="btn gold wide" data-act="setDirection" data-id="${esc(d.id)}" data-status="kept">就选这条</button>
        <div class="two-btns">
          <button class="btn ghost" data-act="setDirection" data-id="${esc(d.id)}" data-status="adjusted">想调整</button>
          <button class="btn ghost" data-act="setDirection" data-id="${esc(d.id)}" data-status="dropped">先放下</button>
        </div>
      </div>
      <p class="sheet-fine">换一条路不是失败。能退回来，就不可怕。</p>
    </div>`, { title: '方向假设' });
};
ACTIONS.setDirection = async (el) => {
  const id = el.dataset.id, status = el.dataset.status;
  let note = '';
  if (status !== 'kept') {
    const v = window.prompt(status === 'adjusted' ? '想怎么调整？写一句（会进档案）' : '为什么先放下？写一句（会进档案）', '');
    if (v === null) return;
    note = v.trim();
  }
  try {
    const r = await api('/api/v1/directions/' + encodeURIComponent(id) + '/status', { method: 'POST', body: JSON.stringify({ status, note }) });
    if (r.direction) S.directions = (S.directions || []).map(d => d.id === id ? { ...d, ...r.direction, evidence: d.evidence } : d);
    closeSheet();
    await refreshAfterChange();
    toast({ kept: '定了。这条排进这周', adjusted: '标成想调整了，理由记下了', dropped: '先放下。它会留在档案里' }[status] || '记下了');
  } catch (e) { toast(e.message || '没有记上'); }
};
ACTIONS.openKnowledge = (el) => {
  const all = [...(S.knowledge || []), ...(S.homeKnowledge || [])];
  const c = all.find(x => x.id === el.dataset.id); if (!c) { toast('这张卡暂时找不到了'); return; }
  const srcs = c.sources || [];
  openSheet(`
    <div class="kb-sheet">
      <div class="kb-sheet-top"><span class="kb-badge">${esc(c.card_type || '知识卡')}</span><span class="kb-level">${esc(c.evidence_level || '—')} · 更新于 ${esc((c.valid_from || '').slice(0, 10))}</span></div>
      <h3>${esc(c.claim)}</h3>
      ${c.boundary ? '<p class="kb-boundary"><b>边界</b> ' + esc(c.boundary) + '</p>' : ''}
      <div class="kb-scope"><span>粒度 ${esc(c.granularity || '—')}</span><span>${c.confidence ? '置信 ' + esc(c.confidence) : ''}</span><span>${c.expired ? '可能已过期' : '在有效期内'}</span></div>
      <h4>来源</h4>
      ${srcs.length ? srcs.map(s => `<div class="source-item"><span class="src-tier">${esc(s.tier || '')}</span><b>${esc(s.source_name || '来源')}</b>${s.quote ? '<p>' + esc(s.quote) + '</p>' : ''}${s.url ? '<a href="' + esc(s.url) + '" target="_blank" rel="noopener">' + esc(s.url) + '</a>' : ''}</div>`).join('') : '<p class="sheet-fine">暂无来源。</p>'}
      <p class="sheet-fine">知识卡只作参考，不替你下结论。冲突时她会并排给你看。</p>
    </div>`, { title: '知夏读过的' });
};

/* ============================================================
   许愿池 / 回音壁 / 搜索
   ============================================================ */
function defaultDue(days = 7) {
  const d = new Date(Date.now() + days * 86400000);
  return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
}
ACTIONS.openWishSheet = async () => {
  try {
    const d = await api('/api/v1/commitments');
    S.commitments = d.commitments || [];
    const open = S.commitments.filter(c => ['open', 'asked'].includes(c.status));
    const done = S.commitments.filter(c => c.status === 'done');
    openSheet(`
      <div class="wish-sheet">
        <p class="sheet-lead">写一个这阵子想做到的小愿望。到期那天，她会来问你，不催，也不扣分。</p>
        <form class="wish-form" data-form="wish">
          <label class="fld"><span>我想…</span><input id="wishText" maxlength="120" placeholder="比如：这周投出十份简历 / 跟妈妈好好说一次" required></label>
          <label class="fld"><span>到期日</span><input id="wishDue" type="date" value="${defaultDue(7)}" min="${defaultDue(0)}" required></label>
          <button class="btn gold wide" type="submit">${icon('wish')} 放进许愿池</button>
        </form>
        <div class="wish-list">
          ${open.length ? open.map(w => `<div class="wish-row"><span class="wish-dot"></span><div class="wish-tx"><b>${esc(w.text)}</b><small>${w.days_left > 0 ? '还有 ' + w.days_left + ' 天' : w.days_left === 0 ? '就是今天' : '已到期'} · ${esc(w.due_date)}</small></div><button class="mini-btn" data-act="doneWish" data-id="${w.id}">${icon('check')}还愿</button></div>`).join('') : '<p class="soft-empty">还没有正在等的愿望。</p>'}
        </div>
        ${done.length ? '<p class="sheet-fine">还过的愿：' + done.slice(0, 4).map(w => esc(w.text)).join('、') + '</p>' : ''}
      </div>`, { title: '许愿池', sub: '许个愿，到期她来问' });
  } catch (e) { toast(e.message || '许愿池打不开'); }
};
FORMS.wish = async (form) => {
  const text = $('#wishText').value.trim();
  const due = $('#wishDue').value;
  if (!text) return;
  try {
    await api('/api/v1/commitment', { method: 'POST', body: JSON.stringify({ text, due_date: due }) });
    await ACTIONS.openWishSheet();
    toast('放进许愿池了。到期她来问你');
    refreshAfterChange();
  } catch (e) { toast(e.message || '没有放进去'); }
};
ACTIONS.doneWish = async (el) => {
  try {
    await api('/api/v1/commitments/' + encodeURIComponent(el.dataset.id) + '/done', { method: 'POST', body: '{}' });
    await ACTIONS.openWishSheet();
    toast('还愿了。这一件，算数');
    refreshAfterChange();
  } catch (e) { toast(e.message || '没有记上'); }
};
ACTIONS.openComments = async () => {
  try {
    const d = await api('/api/v1/events');
    const comments = (d.events || []).filter(e => e.kind === 'comment').slice(0, 30);
    openSheet(`
      <div class="comment-sheet">
        <p class="sheet-lead">这里只有你和知夏。留一句想说的话，它会写进你们的事件簿。</p>
        <form class="comment-form" data-form="comment">
          <textarea id="commentText" maxlength="300" rows="3" placeholder="想留给她的那句…"></textarea>
          <button class="btn gold wide" type="submit">留一句话</button>
        </form>
        <div class="comment-list">
          ${comments.length ? comments.map(c => `<div class="comment-item"><p>${esc(c.content)}</p><small>${esc(fmtDate(c.occurred_at, true))}</small></div>`).join('') : '<p class="soft-empty">还没有留言。第一句，写给自己也行。</p>'}
        </div>
      </div>`, { title: '回音壁', sub: '只有你和知夏看得见' });
  } catch (e) { toast(e.message || '回音壁打不开'); }
};
FORMS.comment = async () => {
  const el = $('#commentText'); const text = el.value.trim();
  if (!text) return;
  try {
    await api('/api/v1/events', { method: 'POST', body: JSON.stringify({ kind: 'comment', content: text, source: '回音壁' }) });
    await ACTIONS.openComments();
    toast('留好了');
    refreshAfterChange();
  } catch (e) { toast(e.message || '没有留上'); }
};
ACTIONS.openSearch = () => {
  openSheet(`
    <div class="search-sheet">
      <form class="search-form" data-form="search">
        <input id="globalSearch" type="search" placeholder="搜记忆、方向、知识卡、事件…" autocomplete="off" maxlength="40">
        <button class="icon-btn" type="submit" aria-label="搜索">${icon('search')}</button>
      </form>
      <div id="searchResults" class="search-results"><p class="soft-empty">输入一个词。比如：考公、简历、缓冲、offer。</p></div>
    </div>`, { title: '搜索', sub: '搜你们之间，或者她读过的' });
  setTimeout(() => { const i = $('#globalSearch'); if (i) i.focus(); }, 60);
};
FORMS.search = async (form) => {
  const q = $('#globalSearch').value.trim();
  const box = $('#searchResults');
  if (!q) { box.innerHTML = '<p class="soft-empty">输入一个词。比如：考公、简历、缓冲、offer。</p>'; return; }
  box.innerHTML = spinner('翻一翻…');
  try {
    const k = await api('/api/v1/knowledge?query=' + encodeURIComponent(q));
    const dirs = (S.directions || []).filter(d => ((d.name || '') + (d.fit || '') + (d.first_step || '')).includes(q));
    const stars = (S.stars || []).filter(s => (s.quote || '').includes(q));
    const evs = (S.events || []).filter(e => !String(e.kind || '').startsWith('crisis') && (e.content || '').includes(q)).slice(0, 6);
    const kb = (k.cards || []).slice(0, 8);
    let html = '';
    if (dirs.length) html += '<h4>方向</h4>' + dirs.map(d => `<button class="search-row" data-act="openDirection" data-id="${esc(d.id)}"><span>${icon('flag')}</span><div><b>${esc(d.name)}</b><small>${esc((d.fit || '').slice(0, 40))}</small></div></button>`).join('');
    if (stars.length) html += '<h4>星念</h4>' + stars.map(s => `<button class="search-row" data-act="openStar" data-id="${esc(s.id)}"><span>${icon('star')}</span><div><b>${esc(s.quote.slice(0, 40))}</b><small>${esc(fmtDate(s.created_at))}</small></div></button>`).join('');
    if (kb.length) html += '<h4>知夏读过的</h4>' + kb.map(c => `<button class="search-row" data-act="openKnowledge" data-id="${esc(c.id)}"><span>${icon('book')}</span><div><b>${esc(c.claim.slice(0, 60))}</b><small>${esc(c.card_type || '')} · ${esc(c.evidence_level || '')}</small></div></button>`).join('');
    if (evs.length) html += '<h4>事件簿</h4>' + evs.map(e => `<div class="search-row static"><span>${icon('clock')}</span><div><b>${esc(e.content.slice(0, 60))}</b><small>${esc(fmtDate(e.occurred_at, true))}</small></div></div>`).join('');
    box.innerHTML = html || '<p class="soft-empty">这次没搜到。换个词，或者直接问知夏。</p>';
  } catch (e) { box.innerHTML = '<p class="soft-empty">' + esc(e.message || '搜索没有成功') + '</p>'; }
};

/* ============================================================
   复盘
   ============================================================ */
ACTIONS.openReviews = async () => {
  try {
    const d = await api('/api/v1/reviews');
    S.reviews = d;
    const due = d.due || [], up = d.upcoming || [];
    openSheet(`
      <div class="review-hub">
        <p class="sheet-lead">复盘不是考核。回头看一眼，比闷头往前有用。</p>
        ${due.length ? due.map(r => `<button class="review-due" data-act="openReview" data-id="${r.id}"><span class="rd-ic">${icon('calendar')}</span><div><b>${esc(r.label)} · 到期了</b><small>${esc(r.intro || '')}</small></div><span class="rd-go">${icon('chevron')}</span></button>`).join('') : '<div class="soft-empty">现在没有到期的复盘。到日子她会来敲门。</div>'}
        ${up.length ? '<h4>接下来的复盘</h4><div class="review-up">' + up.map(r => `<div class="review-row"><span>${icon('clock')}</span><b>${esc(r.label)}</b><small>${esc((r.due_at || '').slice(0, 10))}</small></div>`).join('') + '</div>' : ''}
      </div>`, { title: '复盘与提醒', sub: '7 天看节奏，28 天校准，90 天重写方向' });
  } catch (e) { toast(e.message || '复盘打不开'); }
};
ACTIONS.openReview = async (el) => {
  try {
    const d = await api('/api/v1/reviews');
    S.reviews = d;
    const all = [...(d.due || []), ...(d.upcoming || []), ...(d.all || [])];
    const r = all.find(x => String(x.id) === String(el.dataset.id));
    if (!r) { toast('这次复盘找不到了'); return; }
    const qs = r.questions || [];
    openSheet(`
      <form class="review-form" data-form="review" data-id="${r.id}">
        <span class="eyebrow">✦ ${esc(r.label || '复盘')}</span>
        <p class="review-intro">${esc(r.intro || '')}</p>
        ${qs.map(q => `
          <div class="rv-q" data-qid="${esc(q.id)}">
            <b>${esc(q.title)}</b><p>${esc(q.hint || '')}</p>
            ${q.type === 'text' ? `<textarea rows="3" data-rv-text="${esc(q.id)}" placeholder="${esc(q.placeholder || '写几句就行')}"></textarea>` : `<div class="rv-answers">${(q.options || []).map(o => `<button type="button" class="rv-opt" data-act="reviewPick" data-val="${esc(o.v)}">${esc(o.label)}</button>`).join('')}</div>`}
          </div>`).join('')}
        <div class="sheet-actions">
          <button class="btn gold wide" type="submit">交给她</button>
          <button class="btn ghost wide" type="button" data-act="skipReview" data-id="${r.id}">这次先跳过</button>
        </div>
      </form>`, { title: r.label || '复盘', sub: r.intro || '' });
  } catch (e) { toast(e.message || '复盘打不开'); }
};
ACTIONS.reviewPick = (el) => {
  const box = el.closest('.rv-answers'); if (!box) return;
  box.querySelectorAll('.rv-opt').forEach(x => x.classList.remove('on'));
  el.classList.add('on');
};
FORMS.review = async (form) => {
  const id = form.dataset.id;
  const answers = {};
  form.querySelectorAll('.rv-q').forEach(q => {
    const qid = q.dataset.qid;
    const ta = q.querySelector('textarea');
    if (ta) { answers[qid] = ta.value.trim(); return; }
    const on = q.querySelector('.rv-opt.on');
    answers[qid] = on ? on.dataset.val : '';
  });
  const missing = Object.entries(answers).filter(([k, v]) => !v).length;
  if (missing) { toast('把每个问题都留一句，哪怕很短'); return; }
  try {
    const r = await api('/api/v1/reviews/' + id + '/complete', { method: 'POST', body: JSON.stringify({ answers }) });
    closeSheet();
    const effects = r.effects || {};
    const bits = [];
    if (effects.replanned) bits.push('这周的安排我重排过了');
    if (effects.block) bits.push('卡点记下了：' + effects.block);
    if (effects.focus) bits.push('下周重心：' + effects.focus);
    if (effects.risk || effects.time) bits.push('画像按这个月的情况改过了');
    if (effects.change) bits.push('你说的变化进了档案');
    if (effects.rewrite) bits.push('三条路重新开放了');
    toast('复盘记下了' + (bits.length ? '：' + bits.slice(0, 2).join('；') : ''));
    await refreshAfterChange();
  } catch (e) { toast(e.message || '没有交上'); }
};
ACTIONS.skipReview = async (el) => {
  try {
    await api('/api/v1/reviews/' + el.dataset.id + '/skip', { method: 'POST', body: '{}' });
    closeSheet(); toast('这次先跳过。下次再来'); await refreshAfterChange();
  } catch (e) { toast(e.message || '没有跳过'); }
};

/* ============================================================
   会员 / 设置 / Skill / 删除
   ============================================================ */
ACTIONS.openMembership = () => {
  openSheet(`
    <div class="member-sheet">
      <div class="member-card"><span class="member-orb"></span><em>星月卡</em><b>成长会员 · 内测</b><small>当前全部功能免费</small></div>
      <p class="sheet-lead">有人把“关系”做成了会员权益。知夏这里，关系不卖。</p>
      <ul class="benefit-list">
        <li>${icon('check')}<span><b>一直能说话</b><small>不设每日条数，不让你看广告换一句回复</small></span></li>
        <li>${icon('check')}<span><b>长期记忆与档案</b><small>你随时能看、能改、能删、能导出</small></span></li>
        <li>${icon('check')}<span><b>语音通话与朗读</b><small>以设备自带语音合成为准</small></span></li>
        <li>${icon('check')}<span><b>方向复盘与星念</b><small>不做抽卡，不卖 SSR，也不做橱窗交易</small></span></li>
      </ul>
      <p class="member-note">以后如果要有收费项，会提前讲清楚是什么、多少钱、能退。不会把你已经说出口的话锁起来。</p>
    </div>`, { title: '星月卡', sub: '一张不卖关系的卡' });
};
ACTIONS.openSettings = async () => {
  try {
    const s = await api('/api/v1/settings');
    openSheet(`
      <div class="settings-sheet">
        <div class="set-row"><div><b>记录我的操作</b><small>你改了什么、跳过什么，用来调整她问你的方式。关闭后不再新增，已有的保留。</small></div><button class="switch ${s.behavior_log ? 'on' : ''}" data-act="toggleBehavior" aria-label="开关">${icon('check')}</button></div>
        <button class="set-row link" data-act="openSkillSheet"><span>${icon('link')}</span><div><b>Skill 接入</b><small>给自己的 Agent 配一个只读密钥</small></div><span class="me-row-go">${icon('chevron')}</span></button>
        <button class="set-row link" data-act="openBoundary"><span>${icon('heart')}</span><div><b>边界与危机资源</b><small>她是谁、不做什么、什么时候该找真人</small></div><span class="me-row-go">${icon('chevron')}</span></button>
      </div>`, { title: '设置', sub: '她只记该记的' });
  } catch (e) { toast(e.message || '设置打不开'); }
};
ACTIONS.toggleBehavior = async (el) => {
  const on = !el.classList.contains('on');
  try {
    await api('/api/v1/settings', { method: 'POST', body: JSON.stringify({ behavior_log: on }) });
    el.classList.toggle('on', on);
    toast(on ? '打开了。用来调整她问你的方式' : '关了。从今天起不再记新的操作');
  } catch (e) { toast(e.message || '没有改成'); }
};
ACTIONS.openBoundary = () => {
  openSheet(`
    <div class="boundary-sheet">
      <p><b>她不是谁</b> 她不是心理咨询师，不是医生，也不是替你做决定的人。</p>
      <p><b>她不会什么</b> 不诊断、不贴人格标签、不承诺 offer 或上岸。政策类的硬事实会给出处和日期。</p>
      <p><b>她怎么用你的话</b> 用来记得你、调整问法、给判断。不会拿去训练公开模型，也不会在公开页面出现。</p>
      <p><b>如果很难受</b> 如果出现伤害自己的念头，请立刻联系身边的人，拨打 <a href="tel:12356">12356</a>（全国心理援助热线），或去最近医院的心理科、急诊。</p>
    </div>`, { title: '边界与危机资源' });
};
ACTIONS.openSkillSheet = async () => {
  try {
    const d = await api('/api/v1/skill_token');
    openSheet(`
      <div class="skill-access">
        <p class="sheet-lead">给你的 Agent 一个只读钥匙。它只能读，不能改你的档案。</p>
        <div class="kv"><span>地址</span><b>${esc(d.url || location.origin)}</b></div>
        <div class="kv"><span>只读密钥</span><b id="skillKeyText">${d.has_token ? '已生成（尾号 ' + esc((d.hint || '').replace('…', '')) + '）' : '还没生成'}</b></div>
        <div class="sheet-actions">
          <button class="btn ghost wide" data-act="rotateSkillKey">${icon('edit')} 换一把只读钥匙</button>
          <button class="btn gold wide" data-act="downloadSkill">${icon('download')} 下载 Skill 包</button>
        </div>
        <p class="sheet-fine">换钥匙后旧的立刻失效；已经装好的 Agent 要重新配置。</p>
      </div>`, { title: 'Skill 接入', sub: '只读，不带写权限' });
  } catch (e) { toast(e.message || '打不开 Skill 接入'); }
};
ACTIONS.rotateSkillKey = async () => {
  if (!confirm('换一把只读钥匙？旧的会立刻失效。')) return;
  try {
    const r = await api('/api/v1/skill_token/rotate', { method: 'POST', body: '{}' });
    const t = $('#skillKeyText'); if (t) t.textContent = r.skill_token || '已生成';
    toast('新钥匙生成了，只显示这一次，建议现在下载 Skill 包');
  } catch (e) { toast(e.message || '没有换成功'); }
};
ACTIONS.downloadSkill = async () => {
  try {
    const resp = await fetch('/api/v1/skill_package', { method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + S.token }, body: '{}' });
    if (!resp.ok) throw new Error('下载失败：' + resp.status);
    const blob = await resp.blob();
    downloadBlob(blob, 'application/zip', 'zhixia-skill-' + (S.user || 'me') + '.zip');
    const t = $('#skillKeyText'); if (t) t.textContent = '已随包下发生效';
    toast('Skill 包下载好了');
  } catch (e) { toast(e.message || '下载没有成功'); }
};
ACTIONS.openDeleteModal = () => {
  openModal(`
    <div class="modal-body">
      <span class="modal-ic danger">${icon('trash')}</span>
      <h3>删除我的全部数据？</h3>
      <p>档案、对话、记忆、星念、行为记录都会被清除，不能恢复。</p>
      <label class="fld"><span>输入「删除」确认</span><input id="deleteConfirmInput" placeholder="删除" autocomplete="off"></label>
      <div class="modal-actions">
        <button class="btn ghost" data-act="closeModal">先不删</button>
        <button class="btn danger" data-act="confirmDelete">确认删除</button>
      </div>
    </div>`);
};
ACTIONS.closeModal = () => closeModal();
ACTIONS.confirmDelete = async () => {
  const v = ($('#deleteConfirmInput') || {}).value || '';
  if (v.trim() !== '删除') { toast('需要输入「删除」两个字'); return; }
  try {
    await api('/api/v1/data/delete', { method: 'POST', body: JSON.stringify({ confirm: '删除' }) });
    closeModal(); closeSheet(); clearSession(); S.state = null; S.prefs = null; S.ui.onboarding = null;
    showAuth('login'); toast('都删掉了');
  } catch (e) { toast(e.message || '没有删掉，稍后再试'); }
};
ACTIONS.openChatWith = (el) => { closeSheet(); S.ui.chat.prefill = el.dataset.prompt || ''; navigate('#/chat'); };
ACTIONS.openCallChooser = () => { closeSheet(); openCallChooser(); };
