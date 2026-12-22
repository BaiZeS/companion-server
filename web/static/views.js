'use strict';

/* ============================================================
   知夏 · 星野形态前端 — 主页面（首页 / 连接 / 发现 / 创作 / 我的 / 记忆簿 / 导师页）
   ============================================================ */

const CATEGORIES = [
  { id: 'all', label: '精选' },
  { id: 'job', label: '求职' },
  { id: 'exam', label: '考公' },
  { id: 'work', label: '职场' },
  { id: 'growth', label: '成长' },
];
const CAT_WORDS = {
  job: ['求职', '投递', '简历', '面试', 'offer', '校招', '岗位', '就业', '应届', '工作'],
  exam: ['考公', '公务员', '国考', '省考', '事业单位', '编制', '备考', '上岸', '基层'],
  work: ['职场', '试用期', '晋升', '跳槽', '离职', '工资', '薪资', '同事', '领导', '转行'],
  growth: ['成长', '复盘', '方向', '能力', '学习', '心态', '情绪', '焦虑', '选择'],
};
const SKILLS = {
  resume: { name: '简历诊断', desc: '把简历改成能拿到面试的版本', icon: 'note', prompt: '帮我看看简历，哪里最该改？' },
  interview: { name: '模拟面试', desc: '她当面试官，把难的问题先过一遍', icon: 'mic', prompt: '我们来模拟一次面试吧，你当面试官。' },
  offer: { name: '选 offer', desc: '把两条路的钱、代价和退路摆出来', icon: 'target', prompt: '我手上有个 offer，想和你一起算算该不该去。' },
  exam: { name: '考公算账', desc: '值不值、来不来得及，先算清楚', icon: 'calendar', prompt: '我想聊聊考公这条路，帮我算算时间和成本。' },
  emotion: { name: '先接住情绪', desc: '不急着解决，先说说话', icon: 'heart', prompt: '我最近有点撑不住，想先说说。' },
  review: { name: '这周复盘', desc: '做到了吗，卡在哪，下周怎么排', icon: 'flag', prompt: '我想复盘一下这周，从哪里说起？' },
};
const SCENES = {
  comfort: { name: '情绪安慰', desc: '先不解决，我听着', icon: 'heart', prompt: '我有点难受，想先说说。' },
  clear: { name: '理一理', desc: '把一团乱麻拆成几条', icon: 'compass', prompt: '我脑子有点乱，帮我理一理。' },
  today: { name: '今天这件事', desc: '先动一步，再看方向', icon: 'flag', prompt: '今天那件事，我该从哪儿开始？' },
  review: { name: '复盘这周', desc: '回头看，比往前看有用', icon: 'calendar', prompt: '我想复盘一下这周。' },
};
const DIM_NAMES = { risk: '风险偏好', time: '时间偏好', efficacy: '自我效能', style: '决策风格', social: '社会影响', reversibility: '可逆性偏好' };
const EVENT_LABEL = {
  chat_user: '对话', intake_done: '建档', intake_status: '建档', intake_education: '建档', intake_buffer: '建档',
  intake_family: '建档', intake_fresh: '建档', intake_offers: '建档', intake_exam: '建档', intake_city: '建档',
  intake_lock: '建档',
  task_done: '行动', task_rest: '休息', task_pick: '行动', pick_task: '换任务', direction_status: '方向',
  review_complete: '复盘', comment: '回音', wish_done: '还愿', wiki_writeback: '档案', user_note: '手记',
  entry_edit: '档案', entry_delete: '档案',
};

function eventLabel(kind) {
  if (EVENT_LABEL[kind]) return EVENT_LABEL[kind];
  if (String(kind || '').startsWith('intake_')) return '建档';
  if (String(kind || '').startsWith('task_')) return '行动';
  if (String(kind || '').startsWith('review_')) return '复盘';
  return '记录';
}
function onbChip(c) {
  const key = c && c.key, val = c && c.value;
  if (key === 'economic_buffer_months') return '能撑 ' + val + ' 个月';
  if (key === 'family_dependency') return String(val).replace('需每月', '每月需');
  return val;
}
function catMatch(text, cat) {
  if (!cat || cat === 'all') return true;
  const words = CAT_WORDS[cat] || [];
  const t = String(text || '');
  return words.some(w => t.includes(w));
}
function headline() {
  const h = greetingWord();
  const u = userCall();
  return u ? `${h}，${esc(u)}` : h;
}
function topbar(opts = {}) {
  const back = opts.back ? `<button class="icon-btn" data-act="goBack" aria-label="返回">${icon('back')}</button>` : '';
  const right = opts.right || '';
  return `<header class="topbar ${opts.className || ''}">
    <div class="tb-left">${back}<div class="tb-titles"><h1>${opts.title || ''}</h1>${opts.sub ? '<p>' + esc(opts.sub) + '</p>' : ''}</div></div>
    <div class="tb-right">${right}</div>
  </header>`;
}
function backButtonHtml() { return `<button class="icon-btn" data-act="goBack" aria-label="返回">${icon('back')}</button>`; }
function sectionHead(title, more) {
  return `<div class="section-head"><h3>${title}</h3>${more ? `<button class="text-link" data-act="${more.act}" ${more.id ? 'data-id="' + esc(more.id) + '"' : ''}>${more.label || '全部'} ${icon('chevron')}</button>` : ''}</div>`;
}
function emptyBlock(ic, title, text, cta) {
  return `<div class="empty"><div class="empty-ic">${icon(ic)}</div><b>${esc(title)}</b><p>${esc(text)}</p>${cta || ''}</div>`;
}
function spinner(text = '正在读你的档案…') {
  return `<div class="loading"><span class="spinner"></span><span>${esc(text)}</span></div>`;
}
function starCard(card, index, opts = {}) {
  const date = fmtDate(card.created_at);
  const theme = card.theme || 'gold';
  return `<button class="star-card theme-${esc(theme)} ${opts.big ? 'big' : ''}" data-act="openStar" data-id="${esc(card.id)}">
    <span class="star-no">No. ${String(index + 1).padStart(2, '0')}</span>
    <span class="star-art">${icon('spark')}<i></i><i></i><i></i></span>
    <span class="star-quote">“${esc(card.quote)}”</span>
    <span class="star-foot"><em>${esc(card.from || '知夏')}</em><time>${esc(date)}</time></span>
  </button>`;
}

/* ============================================================
   首页
   ============================================================ */
async function loadHomeData() {
  const onboarded = !!(S.state && S.state.onboarded);
  const [today, entries, memories, commitments, knowledge] = await Promise.all([
    onboarded ? api('/api/v1/today').catch(() => null) : Promise.resolve(null),
    api('/api/v1/profile/entries').catch(() => ({ entries: [], memories: [] })),
    api('/api/v1/memories').catch(() => ({ memories: [] })),
    api('/api/v1/commitments').catch(() => ({ commitments: [] })),
    api('/api/v1/knowledge').catch(() => ({ cards: [] })),
  ]);
  // today 的响应里已经带了本周清单；不要再并发打 /week（首屏会并发插周计划撞唯一键）
  let week = null;
  if (today && today.week) {
    week = { week_start: (today.week[0] && today.week[0].week_start) || '', items: today.week };
  } else if (onboarded) {
    week = await api('/api/v1/week').catch(() => null);
  }
  S.today = today; S.week = week;
  S.entries = entries.entries || []; S.entryMemories = entries.memories || [];
  S.memories = memories.memories || [];
  S.commitments = commitments.commitments || [];
  S.homeKnowledge = knowledge.cards || [];
}
renderHome = function (view) {
  view.innerHTML = `<div class="home-wrap">${topbar({ title: '首页', className: 'home-topbar' })}<div class="home-loading">${spinner()}</div></div>`;
  loadHomeData().then(() => { if (S.route === 'home') paintHome(view); }).catch(e => {
    if (S.route === 'home') { paintHome(view); toast(e.message || '首页没有加载完整'); }
  });
};
function paintHome(view) {
  const onboarded = S.state && S.state.onboarded;
  const data = S.today && S.today.current;
  const cat = S.ui.homeCat || 'all';
  const days = companionDays();
  const cats = CATEGORIES.map(c => `<button class="cat-chip ${c.id === cat ? 'on' : ''}" data-act="homeCat" data-val="${c.id}">${c.label}</button>`).join('');
  const heroBlock = !onboarded ? `
    <section class="hero-banner intro-banner">
      <img class="hero-bg" src="${heroUrl()}" alt="">
      <div class="hero-shade"></div>
      <div class="hero-copy">
        <span class="eyebrow">✦ 先认识你，才谈得上陪你</span>
        <h2>她想知道，<br>你正站在哪里。</h2>
        <p>8 个问题，约 2 分钟。没有标准答案，之后都能改。</p>
        <div class="hero-actions"><button class="btn gold" data-act="startOnboarding">让知夏认识你</button></div>
      </div>
    </section>` : (data ? `
    <section class="hero-banner" data-act="openToday">
      <img class="hero-bg" src="${heroUrl()}" alt="">
      <div class="hero-shade"></div>
      <div class="hero-copy">
        <span class="eyebrow">✦ 今天的一件事</span>
        <h2>${esc(data.title)}</h2>
        <p>${esc((data.why || '').slice(0, 66))}</p>
        <div class="hero-actions">
          ${data.status === 'done'
            ? '<span class="done-chip">' + icon('check') + ' 今天这件事，做完了</span>'
            : data.status === 'rest'
              ? '<span class="rest-chip">今天不动，也算数</span>'
              : '<button class="btn gold" data-act="todayDone" data-stop="1">做完了</button><button class="btn ghost" data-act="openSwap" data-stop="1">换一件</button>'}
        </div>
      </div>
      <div class="hero-meta"><span>${icon('clock')}${esc(data.cost || '—')}</span><span>${icon('flag')}截止 ${esc((data.due || '').slice(5))}</span></div>
    </section>` : `
    <section class="hero-banner">
      <img class="hero-bg" src="${heroUrl()}" alt=""><div class="hero-shade"></div>
      <div class="hero-copy"><span class="eyebrow">✦ 今天</span><h2>今天，先不急着赶路。</h2><p>没有排定的事。想聊聊，她就在。</p><div class="hero-actions"><button class="btn gold" data-act="openChat">去找知夏</button></div></div>
    </section>`);
  const kb = (S.homeKnowledge || []).filter(c => catMatch((c.claim || '') + ' ' + (c.card_type || ''), cat)).slice(0, 4);
  const dirs = (S.directions || []).filter(d => catMatch((d.name || '') + ' ' + (d.fit || '') + ' ' + (d.first_step || ''), cat));
  const weekItems = (S.week && S.week.items) || [];
  const week = weekItems.filter(w => catMatch((w.title || '') + ' ' + (w.why || ''), cat));
  const cands = (S.today && S.today.candidates) || [];
  const doneCount = weekItems.filter(w => w.status === 'done').length;

  view.innerHTML = `
  <div class="home-wrap">
    <header class="home-head">
      <div class="home-hello">
        <span class="date-line">${esc(todayLabel())} · ${icon('wifi')} 知夏在线</span>
        <h1>${headline()}</h1>
      </div>
      <div class="home-head-actions">
        <button class="icon-btn" data-act="openSearch" aria-label="搜索">${icon('search')}</button>
        <button class="avatar-btn" data-act="goMe" aria-label="我的"><span>${esc((userCall() || S.user || '你').slice(0, 1))}</span></button>
      </div>
    </header>
    <button class="search-pill" data-act="openSearch">${icon('search')}<span>搜索记忆、方向或话题</span><em>探索</em></button>

    ${heroBlock}

    <div class="entry-row">
      <button class="entry-card entry-board" data-act="openStarBoard">
        <span class="entry-ic">${icon('trophy')}</span>
        <span class="entry-tx"><b>星光榜</b><small>三条路，走到哪了</small></span>
        <span class="entry-glow"></span>
      </button>
      <button class="entry-card entry-book" data-act="goMemory">
        <span class="entry-ic">${icon('book')}</span>
        <span class="entry-tx"><b>记忆簿</b><small>看她怎么记你</small></span>
        <span class="entry-glow"></span>
      </button>
    </div>

    <div class="cat-row">${cats}</div>

    ${onboarded ? `
    <section class="mentor-card" data-act="openMentor">
      <img class="mentor-bg" src="${heroUrl()}" alt="">
      <div class="mentor-shade"></div>
      <div class="mentor-top"><span class="pill gold-soft">你的成长导师</span><span class="online-dot">在线</span></div>
      <div class="mentor-info">
        <h2>沈知夏 <em>${days > 1 ? '陪你第 ' + days + ' 天' : '今天刚认识'}</em></h2>
        <p>三十岁，做过六年招聘。直率，护短，不哄你。</p>
        <div class="mentor-actions"><button class="btn gold sm" data-act="openChat" data-stop="1">${icon('link')} 和她说说</button><span class="mentor-sub">${icon('star')} ${esc(stageName(days))} · 已连接</span></div>
      </div>
    </section>

    <section class="block">
      ${sectionHead('今天，先动一下', { act: 'openSwap', label: '换一件' })}
      <div class="hscroll action-row">
        ${cands.map((c, i) => `
          <button class="action-card hue-${i % 4} ${data && data.title === c.title ? 'current' : ''}" data-act="openTaskCandidate" data-id="${esc(c.id)}">
            <span class="ac-top"><em>0${i + 1}</em>${data && data.title === c.title ? '<i class="mini-pill">当前</i>' : ''}</span>
            <b>${esc(c.title)}</b>
            <span class="ac-why">${esc((c.why || '').slice(0, 46))}</span>
            <span class="ac-foot"><span>${esc(c.cost || '')}</span><span>${esc((c.due || '').slice(5))}</span></span>
          </button>`).join('')}
      </div>
    </section>

    <section class="block">
      ${sectionHead('本周三件事', null)}
      <div class="week-card">
        <div class="week-top"><span>${esc((S.week && S.week.week_start) || '')} 这一周</span><b>${doneCount}/${weekItems.length || 3}</b></div>
        <div class="week-list">
          ${weekItems.map(w => `<button class="week-item ${w.status === 'done' ? 'done' : ''}" data-act="toggleWeek" data-id="${esc(w.id)}" data-status="${w.status === 'done' ? 'open' : 'done'}">
            <span class="wk-check">${w.status === 'done' ? icon('check') : ''}</span>
            <span class="wk-tx"><b>${esc(w.title)}</b><small>${esc((w.why || '').slice(0, 32))} · ${esc((w.due || '').slice(5))}</small></span>
          </button>`).join('')}
        </div>
        <button class="text-link week-plan" data-act="replanWeek">${icon('spark')} 按我这周的情况重排</button>
      </div>
    </section>` : ''}

    ${dirs.length ? `
    <section class="block">
      ${sectionHead('你的三条路', { act: 'openStarBoard', label: '星光榜' })}
      <div class="hscroll dir-row">
        ${dirs.map((d, i) => `
        <button class="dir-card" data-act="openDirection" data-id="${esc(d.id)}">
          <span class="dir-top"><em>路径 0${i + 1}</em><i class="pill ${statusClass(d.status)}">${statusText(d.status)}</i></span>
          <b>${esc(d.name)}</b>
          <span class="dir-fit">${esc((d.fit || '').slice(0, 40))}</span>
          <span class="dir-foot"><span>${(d.evidence || []).length} 条依据</span><span>${icon('chevron')}</span></span>
        </button>`).join('')}
      </div>
    </section>` : ''}

    ${kb.length ? `
    <section class="block">
      ${sectionHead('知夏读过的', { act: 'openDiscover', label: '去发现' })}
      <div class="kb-list">
        ${kb.map((c, i) => `
        <button class="kb-card" data-act="openKnowledge" data-id="${esc(c.id)}">
          <span class="kb-badge">${esc(c.card_type || '知识卡')} · ${esc(c.evidence_level || '—')}</span>
          <b>${esc(c.claim)}</b>
          <span class="kb-meta"><span>${esc((c.sources && c.sources[0] && c.sources[0].source_name) || '知识库')}</span><span>${esc((c.valid_from || '').slice(0, 10))}</span></span>
        </button>`).join('')}
      </div>
    </section>` : ''}

    ${(S.stars || []).length ? `
    <section class="block">
      ${sectionHead('最近的星念', { act: 'goMemoryStars', label: '全部' })}
      <div class="hscroll star-row">${S.stars.slice(0, 4).map((c, i) => starCard(c, i)).join('')}</div>
    </section>` : ''}
    <p class="page-boundary">${esc(mentorName())}不做心理诊断，也不替你做决定。若出现伤害自己的念头，请拨 12356。</p>
  </div>`;
}

ACTIONS.homeCat = (el) => { S.ui.homeCat = el.dataset.val || 'all'; paintHome($('#view')); };
ACTIONS.goMe = () => navigate('#/me');
ACTIONS.goMemory = () => navigate('#/memory');
ACTIONS.goMemoryStars = () => { S.ui.memoryTab = 'stars'; navigate('#/memory'); };
ACTIONS.openDiscover = () => navigate('#/discover');
ACTIONS.openMentor = () => navigate('#/mentor');
ACTIONS.openChat = () => navigate('#/chat');
ACTIONS.openSearch = () => openSearchSheet();
ACTIONS.startOnboarding = () => { S.ui.onboarding = null; navigate('#/onboarding'); };
ACTIONS.goBack = () => { if (history.length > 1) history.back(); else navigate('#/home', true); };

/* ============================================================
   连接
   ============================================================ */
renderConnect = function (view) {
  view.innerHTML = `<div class="page-wrap">${topbar({ title: '连接', sub: '你和知夏的线，一直连着' })}<div class="home-loading">${spinner('正在看你们的连接…')}</div></div>`;
  Promise.all([
    api('/api/v1/chat/history').catch(() => ({ turns: [] })),
    api('/api/v1/inbox').catch(() => ({ turns: [] })),
    api('/api/v1/commitments').catch(() => ({ commitments: [] })),
    api('/api/v1/stars').catch(() => ({ cards: [] })),
  ]).then(([h, inbox, commits, stars]) => {
    S.history = h.turns || []; S.inbox = inbox.turns || []; S.commitments = commits.commitments || []; S.stars = stars.cards || [];
    if (S.route === 'connect') paintConnect(view);
  }).catch(e => { if (S.route === 'connect') { paintConnect(view); toast(e.message || '连接没有加载完整'); } });
};
function paintConnect(view) {
  const turns = S.history || [];
  const last = [...turns].reverse().find(t => t.role === 'mentor');
  const lastAny = turns[turns.length - 1];
  const lastSeen = Number(localStorage.getItem('zx_last_seen_turn') || 0);
  const unread = turns.filter(t => t.id > lastSeen && t.role === 'mentor').length;
  const days = companionDays();
  const stage = stageName(days);
  const nextAt = days < 8 ? 8 : days < 30 ? 30 : days < 90 ? 90 : 180;
  const pct = clampInt(Math.round(days / nextAt * 100), 6, 100);
  const openWishes = (S.commitments || []).filter(c => ['open', 'asked'].includes(c.status));
  const notes = (S.inbox || []).slice(-3).reverse();
  const nextMilestone = days < 8 ? '还有 ' + (8 - days) + ' 天，进入「熟悉」' : days < 30 ? '还有 ' + (30 - days) + ' 天，进入「并肩」' : days < 90 ? '还有 ' + (90 - days) + ' 天，进入「一路同行」' : '你们已经在一条很长的路上了';
  view.innerHTML = `
  <div class="page-wrap connect-wrap">
    ${topbar({ title: '连接', sub: '你和知夏的线，一直连着' })}
    <button class="conn-card" data-act="openChat">
      <img class="conn-ava" src="${avatarUrl()}" alt="">
      <div class="conn-main">
        <div class="conn-name"><b>${esc(mentorName())}</b><span class="online-dot">在线</span>${unread ? '<i class="unread">' + unread + '</i>' : ''}</div>
        <p>${esc(last ? last.content.slice(0, 52) : '她还没开口。你先说第一句。')}</p>
        <span class="conn-meta">${esc(stage)} · 陪伴第 ${days} 天${lastAny ? ' · ' + fmtDate(lastAny.created_at) : ''}</span>
      </div>
      <span class="conn-go">${icon('chevron')}</span>
    </button>

    <div class="quick-line">
      <button class="quick-chip" data-act="openWishSheet">${icon('wish')} 许愿池 <em>${openWishes.length}</em></button>
      <button class="quick-chip" data-act="goMemory">${icon('book')} 记忆簿</button>
      <button class="quick-chip" data-act="openComments">${icon('note')} 回音壁</button>
    </div>

    <section class="journey-card">
      <div class="journey-head"><span class="eyebrow">✦ 你们的连接</span><span class="stage-chip">${esc(stage)}</span></div>
      <div class="journey-main"><b>${days}</b><span>天</span><small>${turnsCount()} 轮对话 · ${(S.stars || []).length} 张星念</small></div>
      <div class="journey-bar"><i style="width:${pct}%"></i></div>
      <p class="journey-note">${esc(nextMilestone)}</p>
    </section>

    <section class="block">
      ${sectionHead('她留给你的话', null)}
      ${notes.length ? `<div class="note-list">${notes.map(n => `
        <button class="note-card" data-act="openChat">
          <span class="note-top">${icon('spark')} ${esc(mentorName())} · ${esc(fmtDate(n.created_at))}</span>
          <p>${esc(n.content)}</p>
        </button>`).join('')}</div>` : `<div class="soft-empty">她一般不会催你。真有事，会主动留一句话在这儿。</div>`}
    </section>

    <section class="block">
      ${sectionHead('许愿池', { act: 'openWishSheet', label: '许个愿' })}
      <div class="wish-preview">${openWishes.length ? openWishes.slice(0, 2).map(w => `
        <div class="wish-mini"><span class="wish-dot"></span><div><b>${esc(w.text)}</b><small>到期日 ${esc(w.due_date)} · 她会来问你</small></div></div>`).join('') : `<div class="soft-empty">写一个小愿望。到期那天，她会准时来问。</div>`}</div>
    </section>

    <div class="connect-actions">
      <button class="btn gold wide" data-act="openChat">${icon('link')} 继续聊</button>
      <button class="btn ghost wide" data-act="openCallChooser">${icon('phone')} 打个电话</button>
    </div>
    <p class="page-boundary">只有你和​${esc(mentorName())}。这里不是公开广场。</p>
  </div>`;
}
ACTIONS.goConnect = () => navigate('#/connect');

/* ============================================================
   发现
   ============================================================ */
const DISCOVER_QUERY = { all: '求职', job: '求职', exam: '考公', work: '职场', growth: '成长' };
renderDiscover = function (view) {
  const cat = S.ui.discoverCat || 'all';
  view.innerHTML = `<div class="page-wrap">${topbar({ title: '发现', sub: '知夏读过的，和能陪你聊的' })}<div class="home-loading">${spinner('她翻出了一些用得上的东西…')}</div></div>`;
  api('/api/v1/knowledge?query=' + encodeURIComponent(DISCOVER_QUERY[cat] || '求职')).catch(() => ({ cards: [] })).then(k => {
    S.knowledge = k.cards || [];
    if (S.route === 'discover') paintDiscover(view);
  });
};
function paintDiscover(view) {
  const cat = S.ui.discoverCat || 'all';
  const prefs = S.prefs || {};
  const enabled = (prefs.skills && prefs.skills.length) ? prefs.skills : Object.keys(SKILLS);
  const skillList = Object.keys(SKILLS).filter(k => enabled.includes(k));
  const dirs = (S.directions || []).filter(d => catMatch((d.name || '') + ' ' + (d.fit || ''), cat));
  const cats = CATEGORIES.map(c => `<button class="cat-chip ${c.id === cat ? 'on' : ''}" data-act="discoverCat" data-val="${c.id}">${c.label}</button>`).join('');
  view.innerHTML = `
  <div class="page-wrap discover-wrap">
    ${topbar({ title: '发现', sub: '知夏读过的，和能陪你聊的', right: '<button class="icon-btn" data-act="openSearch" aria-label="搜索">' + icon('search') + '</button>' })}
    <button class="search-pill" data-act="openSearch">${icon('search')}<span>搜一条知识、一个方向、一段记忆</span></button>

    <section class="block">
      ${sectionHead('她会的', null)}
      <div class="skill-grid">
        ${skillList.map(k => { const s = SKILLS[k]; return `
          <button class="skill-card" data-act="startSkill" data-key="${k}">
            <span class="skill-ic">${icon(s.icon)}</span>
            <b>${s.name}</b><small>${s.desc}</small>
            <span class="skill-go">去聊聊 ${icon('chevron')}</span>
          </button>`; }).join('')}
      </div>
    </section>

    <div class="cat-row">${cats}</div>

    ${dirs.length ? `
    <section class="block">
      ${sectionHead('方向假设', { act: 'openStarBoard', label: '星光榜' })}
      <div class="hscroll dir-row">
        ${dirs.map((d, i) => `
        <button class="dir-card" data-act="openDirection" data-id="${esc(d.id)}">
          <span class="dir-top"><em>路径 0${i + 1}</em><i class="pill ${statusClass(d.status)}">${statusText(d.status)}</i></span>
          <b>${esc(d.name)}</b><span class="dir-fit">${esc((d.fit || '').slice(0, 42))}</span>
          <span class="dir-foot"><span>${(d.evidence || []).length} 条依据</span><span>${icon('chevron')}</span></span>
        </button>`).join('')}
      </div>
    </section>` : ''}

    <section class="block">
      ${sectionHead('知夏读过的', null)}
      <div class="kb-list">
        ${(S.knowledge || []).length ? (S.knowledge || []).slice(0, 8).map(c => `
          <button class="kb-card" data-act="openKnowledge" data-id="${esc(c.id)}">
            <span class="kb-badge">${esc(c.card_type || '知识卡')} · ${esc(c.evidence_level || '—')} · ${esc((c.valid_from || '').slice(0, 7))}</span>
            <b>${esc(c.claim)}</b>
            <span class="kb-meta"><span>${esc((c.sources && c.sources[0] && c.sources[0].source_name) || '知识库')} ${(c.sources || []).length ? '· ' + (c.sources || []).length + ' 个来源' : ''}</span><span>${icon('chevron')}</span></span>
          </button>`).join('') : emptyBlock('book', '这一类还在整理', '换个分类看看，或者直接问知夏。')}
      </div>
    </section>

    <section class="block">
      ${sectionHead('工具箱', null)}
      <div class="tool-grid">
        <button class="tool-card" data-act="goMemoryStars"><span>${icon('star')}</span><b>星念</b><small>收起来的瞬间</small></button>
        <button class="tool-card" data-act="openReviews"><span>${icon('calendar')}</span><b>复盘</b><small>7 / 28 / 90 天</small></button>
        <button class="tool-card" data-act="openWishSheet"><span>${icon('wish')}</span><b>许愿池</b><small>到期她来问</small></button>
        <button class="tool-card" data-act="goMemory"><span>${icon('book')}</span><b>记忆簿</b><small>她怎么记你</small></button>
      </div>
    </section>
    <p class="page-boundary">知识卡只是参考，不是结论。每张卡都标着来源和日期。</p>
  </div>`;
}
ACTIONS.discoverCat = (el) => { S.ui.discoverCat = el.dataset.val || 'all'; renderDiscover($('#view')); };
ACTIONS.startSkill = (el) => {
  const s = SKILLS[el.dataset.key]; if (!s) return;
  openSheet(`
    <div class="skill-sheet">
      <span class="sheet-big-ic">${icon(s.icon)}</span>
      <h3>${s.name}</h3><p>${s.desc}</p>
      <div class="scene-prompt">先开个头：${esc(s.prompt)}</div>
      <div class="sheet-actions">
        <button class="btn gold wide" data-act="chatWithPrompt" data-prompt="${esc(s.prompt)}">和知夏聊这个</button>
        <button class="btn ghost wide" data-act="closeSheet">先自己想想</button>
      </div>
    </div>`, { title: '知夏 · ' + s.name });
};
ACTIONS.closeSheet = () => closeSheet();

/* ============================================================
   创作 / 定制知夏
   ============================================================ */
const CREATE_STEPS = [
  { id: 'look', label: '形象', icon: 'spark' },
  { id: 'persona', label: '人设', icon: 'user' },
  { id: 'voice', label: '声音', icon: 'volume' },
  { id: 'skills', label: '技能', icon: 'target' },
  { id: 'preview', label: '预览', icon: 'play' },
];
const AVATAR_STYLES = [
  { id: 'warm', name: '暖金', desc: '像她本人：直率，带温度' },
  { id: 'moon', name: '月白', desc: '安静一点，夜里也亮着' },
  { id: 'ink', name: '墨色', desc: '收一点锋芒，更沉' },
];
const CHAT_BGS = [
  { id: 'gold', name: '金色夜幕', desc: '店里的灯，和窗外的夜' },
  { id: 'night', name: '深蓝星夜', desc: '安静，适合想事情' },
  { id: 'dawn', name: '晨雾', desc: '天亮之前那一点灰蓝' },
];
const VOICES = [
  { id: 'gentle', name: '温柔', desc: '慢一点，像低声说话', tags: ['女', '成年', '稳'] },
  { id: 'clear', name: '清亮', desc: '干净、爽利，不拖', tags: ['女', '青年', '清亮'] },
  { id: 'deep', name: '沉稳', desc: '低一点，让人安心', tags: ['女', '成熟', '沉'] },
  { id: 'lively', name: '元气', desc: '轻快，像朋友接话', tags: ['女', '青年', '活泼'] },
];
const OPENINGS = [
  { id: 'auto', name: '跟着时间走', desc: '早上问好，夜里慢下来' },
  { id: 'morning', name: '早上先问你', desc: '“醒了没。今天先做哪件？”' },
  { id: 'night', name: '夜里慢慢聊', desc: '“今天怎么样。慢慢说。”' },
];
renderCreate = function (view) {
  if (!S.prefs) return;
  const step = S.ui.createStep || 'look';
  const p = S.prefs;
  const day = companionDays();
  const stepNav = CREATE_STEPS.map(s => `<button class="step-pill ${s.id === step ? 'on' : ''}" data-act="setCreateStep" data-val="${s.id}">${icon(s.icon)}<span>${s.label}</span></button>`).join('');
  let body = '';
  if (step === 'look') {
    body = `
    <div class="create-panel">
      <h3 class="create-h">她看起来是什么样</h3>
      <p class="create-p">换的是你看见她的方式，她的判断和边界不变。</p>
      <div class="label-row"><span>头像风格</span><em>只影响界面</em></div>
      <div class="style-grid">
        ${AVATAR_STYLES.map(s => `<button class="style-tile ${p.avatar === s.id ? 'on' : ''}" data-act="setPref" data-key="avatar" data-val="${s.id}">
          <span class="style-portrait av-${s.id}"><img src="${avatarUrl()}" alt=""></span><b>${s.name}</b><small>${s.desc}</small></button>`).join('')}
      </div>
      <div class="label-row"><span>聊天背景</span><em>对话时铺在身后</em></div>
      <div class="bg-grid">
        ${CHAT_BGS.map(b => `<button class="bg-tile ${p.chat_bg === b.id ? 'on' : ''}" data-act="setPref" data-key="chat_bg" data-val="${b.id}">
          <span class="bg-swatch bg-${b.id}"></span><b>${b.name}</b><small>${b.desc}</small></button>`).join('')}
      </div>
    </div>`;
  } else if (step === 'persona') {
    body = `
    <form class="create-panel" data-form="persona">
      <h3 class="create-h">你们怎么称呼彼此</h3>
      <p class="create-p">名字会进她的对话里。她不会拿它开玩笑。</p>
      <label class="fld big"><span>她怎么称呼你</span><input id="prefAddress" maxlength="8" value="${esc(p.user_address || '')}" placeholder="比如：小陈、阿泽、你"></label>
      <label class="fld big"><span>你叫她什么</span><input id="prefMentor" maxlength="8" value="${esc(p.mentor_name || '知夏')}" placeholder="知夏"></label>
      <div class="label-row"><span>她怎么开场</span><em>每段对话的第一句</em></div>
      <div class="open-grid">
        ${OPENINGS.map(o => `<button type="button" class="open-tile ${p.opening === o.id ? 'on' : ''}" data-act="setPref" data-key="opening" data-val="${o.id}"><b>${o.name}</b><small>${o.desc}</small></button>`).join('')}
      </div>
      <button class="btn gold wide" type="submit">保存这版</button>
    </form>`;
  } else if (step === 'voice') {
    body = `
    <div class="create-panel">
      <h3 class="create-h">她的声音</h3>
      <p class="create-p">用在对话朗读和电话里。点旁边的按钮，先听一句。</p>
      <div class="voice-list">
        ${VOICES.map(v => `<div class="voice-row ${p.voice === v.id ? 'on' : ''}">
          <button class="voice-main" data-act="setPref" data-key="voice" data-val="${v.id}">
            <span class="wave">${icon('volume')}</span><span class="voice-tx"><b>${v.name}</b><small>${v.desc}</small><span class="tags">${v.tags.map(t => '<i>' + t + '</i>').join('')}</span></span>
          </button>
          <button class="voice-play" data-act="previewVoice" data-val="${v.id}" aria-label="试听">${icon('play')}</button>
        </div>`).join('')}
      </div>
      <p class="create-note">试听使用这台设备的语音合成能力，不同设备音色会略有差别。</p>
    </div>`;
  } else if (step === 'skills') {
    const enabled = (p.skills && p.skills.length) ? p.skills : Object.keys(SKILLS);
    body = `
    <div class="create-panel">
      <h3 class="create-h">她擅长什么</h3>
      <p class="create-p">点亮的技能会出现在「发现」。点亮几个都行，她不会因此只听得进某一类话。</p>
      <div class="toggle-list">
        ${Object.keys(SKILLS).map(k => { const s = SKILLS[k]; return `<button class="toggle-row ${enabled.includes(k) ? 'on' : ''}" data-act="toggleSkill" data-val="${k}">
          <span class="toggle-ic">${icon(s.icon)}</span><span class="toggle-tx"><b>${s.name}</b><small>${s.desc}</small></span><span class="switch">${icon('check')}</span>
        </button>`; }).join('')}
      </div>
    </div>`;
  } else {
    const intro = p.opening === 'morning' ? '醒了没。今天先做哪件？' : p.opening === 'night' ? '今天怎么样。慢慢说。' : (S.today && S.today.current ? '你来了。今天那件事——「' + S.today.current.title + '」——想从哪儿开始？' : '你来了。今天怎么样？');
    const preview = [
      { role: 'mentor', text: intro },
      { role: 'user', text: '我有点乱，不知道从哪开始。' },
      { role: 'mentor', text: '那就先说最卡的那一件。说三句就行，我听得懂。' },
    ];
    body = `
    <div class="create-panel">
      <h3 class="create-h">看看她现在的样子</h3>
      <div class="phone-preview chatbg-${p.chat_bg}">
        <div class="pp-head"><img src="${avatarUrl()}" alt=""><b>${esc(p.mentor_name || '知夏')}</b><span>预览</span></div>
        <div class="pp-body">${preview.map(m => `<div class="pp-bubble ${m.role}">${esc(m.text)}</div>`).join('')}</div>
        <div class="pp-input"><span>发消息给${esc(p.mentor_name || '知夏')}…</span><i>${icon('send')}</i></div>
      </div>
      <div class="preview-facts">
        <span>${icon('user')} 她叫你：${esc(p.user_address || '还没定')}</span>
        <span>${icon('volume')} 声音：${esc((VOICES.find(v => v.id === p.voice) || VOICES[0]).name)}</span>
        <span>${icon('spark')} 技能：${(p.skills || Object.keys(SKILLS)).length} 项</span>
      </div>
      <button class="btn gold wide" data-act="finishCreate">保存这版，接着聊</button>
      <button class="btn ghost wide" data-act="resetPrefs">恢复默认的知夏</button>
    </div>`;
  }
  view.innerHTML = `
  <div class="page-wrap create-wrap">
    ${topbar({ title: '创作', sub: '把知夏，调成你习惯的样子', right: '<button class="icon-btn" data-act="goMe" aria-label="我的">' + icon('user') + '</button>' })}
    <section class="creator-card">
      <span class="creator-portrait av-${p.avatar || 'warm'}"><img src="${avatarUrl()}" alt=""></span>
      <div><span class="eyebrow">✦ 我的导师</span><h2>${esc(p.mentor_name || '知夏')}</h2><p>已连接 · 第 ${day} 天 · 她的判断不随外观变</p></div>
    </section>
    <div class="step-row">${stepNav}</div>
    ${body}
    ${!S.state.onboarded ? `<div class="intake-cta"><div><b>还没让知夏认识你</b><p>她得先知道你的现实条件，才谈得上给判断。</p></div><button class="btn gold sm" data-act="startOnboarding">去建档</button></div>` : ''}
    <section class="block">
      ${sectionHead('我的星念', { act: 'goMemoryStars', label: '全部' })}
      ${(S.stars || []).length ? `<div class="hscroll star-row">${S.stars.slice(0, 3).map((c, i) => starCard(c, i)).join('')}</div>` : `<div class="soft-empty">和她聊到一句想留下的话，长按气泡，收进星念。</div>`}
    </section>
    <section class="block">
      ${sectionHead('我的创建', null)}
      <button class="created-card" data-act="openMentor">
        <img src="${avatarUrl()}" alt=""><span><b>${esc(p.mentor_name || '知夏')}</b><small>成长导师 · 唯一 · 不可复制</small></span><em>${icon('chevron')}</em>
      </button>
    </section>
    <p class="page-boundary">她只有一位。这里不开放“再捏一个导师”，但你可以随时改她怎么叫你、怎么开口。</p>
  </div>`;
};
ACTIONS.setCreateStep = (el) => { S.ui.createStep = el.dataset.val; const y = $('#view').scrollTop; renderCreate($('#view')); $('#view').scrollTop = y; };
ACTIONS.setPref = async (el) => {
  const key = el.dataset.key, val = el.dataset.val;
  if (!key || !val) return;
  try {
    const next = await api('/api/v1/preferences', { method: 'POST', body: JSON.stringify({ [key]: val }) });
    S.prefs = next; applyPrefs();
    const y = $('#view').scrollTop;
    if (S.route === 'create') renderCreate($('#view')); else renderRoute();
    $('#view').scrollTop = y;
    toast(key === 'avatar' ? '形象换好了' : key === 'chat_bg' ? '聊天背景换好了' : key === 'voice' ? '声音换好了' : '记下了');
  } catch (e) { toast(e.message || '没有保存成功'); }
};
ACTIONS.toggleSkill = async (el) => {
  const k = el.dataset.val;
  const cur = (S.prefs.skills && S.prefs.skills.length) ? [...S.prefs.skills] : Object.keys(SKILLS);
  const next = cur.includes(k) ? cur.filter(x => x !== k) : [...cur, k];
  try {
    S.prefs = await api('/api/v1/preferences', { method: 'POST', body: JSON.stringify({ skills: next }) });
    const y = $('#view').scrollTop; renderCreate($('#view')); $('#view').scrollTop = y;
  } catch (e) { toast(e.message || '没有保存成功'); }
};
ACTIONS.previewVoice = (el) => { const v = el.dataset.val || 'gentle'; const vv = VOICES.find(x => x.id === v) || VOICES[0]; speakText('你来了。今天怎么样？慢慢说，我听着。', v); toast('试听：' + vv.name); };
ACTIONS.finishCreate = () => { toast('保存好了。她记住了'); S.ui.createStep = 'look'; navigate('#/chat'); };
ACTIONS.resetPrefs = async () => {
  try {
    S.prefs = await api('/api/v1/preferences', { method: 'POST', body: JSON.stringify({ mentor_name: '知夏', user_address: '', avatar: 'warm', voice: 'gentle', chat_bg: 'gold', opening: 'auto', skills: Object.keys(SKILLS) }) });
    applyPrefs(); renderCreate($('#view')); toast('回到默认的知夏了');
  } catch (e) { toast(e.message || '没有保存成功'); }
};
FORMS.persona = async (form) => {
  const mentor_name = $('#prefMentor').value.trim() || '知夏';
  const user_address = $('#prefAddress').value.trim();
  try {
    S.prefs = await api('/api/v1/preferences', { method: 'POST', body: JSON.stringify({ mentor_name, user_address }) });
    applyPrefs(); renderCreate($('#view')); toast('称呼记下了');
  } catch (e) { toast(e.message || '没有保存成功'); }
};

/* ============================================================
   我的
   ============================================================ */
renderMe = function (view) {
  const days = companionDays();
  const p = S.prefs || {};
  const stats = [
    ['连接', '1'],
    ['对话', String(turnsCount())],
    ['星念', String((S.stars || []).length)],
    ['方向', String((S.directions || []).length)],
  ];
  view.innerHTML = `
  <div class="page-wrap me-wrap">
    ${topbar({ title: '我的', right: '<button class="icon-btn" data-act="openSettings" aria-label="设置">' + icon('gear') + '</button>' })}
    <section class="me-card">
      <span class="me-ava">${esc((userCall() || S.user || '你').slice(0, 1))}</span>
      <div class="me-info"><h2>${esc(userCall() || S.user || '你')}</h2><p>和${esc(mentorName())}连接的第 ${days} 天 · ${esc(stageName(days))}</p></div>
      <button class="me-edit" data-act="openCreate" aria-label="定制">${icon('edit')}</button>
    </section>
    <div class="stat-row">${stats.map(s => `<button class="stat-item" data-act="${s[0] === '星念' ? 'goMemoryStars' : s[0] === '方向' ? 'openStarBoard' : s[0] === '对话' ? 'openConnect' : 'openChat'}"><b>${s[1]}</b><span>${s[0]}</span></button>`).join('')}</div>

    <button class="card-banner" data-act="openMembership">
      <span class="card-banner-orb"></span>
      <span class="card-banner-tx"><em>星月卡</em><b>内测期，全部功能免费</b><small>没有聊天次数墙，没有广告，也不做随机抽卡</small></span>
      <span class="card-banner-go">${icon('chevron')}</span>
    </button>

    <div class="quick-grid">
      <button class="quick-tile" data-act="goMemoryStars"><span>${icon('star')}</span><b>我的星念</b><small>${(S.stars || []).length} 张</small></button>
      <button class="quick-tile" data-act="goMemory"><span>${icon('book')}</span><b>记忆簿</b><small>档案 / 事件</small></button>
      <button class="quick-tile" data-act="openWishSheet"><span>${icon('wish')}</span><b>许愿池</b><small>${(S.commitments || []).filter(c => ['open','asked'].includes(c.status)).length} 个在等</small></button>
      <button class="quick-tile" data-act="openReviews"><span>${icon('calendar')}</span><b>复盘</b><small>7 / 28 / 90 天</small></button>
    </div>

    <div class="me-list">
      ${[
        ['openProfileTab', 'user', '我的档案', '你答过的、写下的，原样留着'],
        ['openMentor', 'heart', '知夏', '她的来历、能陪你的事、边界'],
        ['openReviews', 'flag', '复盘与提醒', '到日子她会来问，不催'],
        ['openSkillSheet', 'link', 'Skill 接入', '给自己的 Agent 配只读密钥'],
        ['exportData', 'download', '导出我的数据', '全部记录，随时带走'],
        ['openDeleteModal', 'trash', '删除我的数据', '档案、对话、记忆、星念全部清除'],
      ].map(r => `<button class="me-row ${r[0] === 'openDeleteModal' ? 'danger' : ''}" data-act="${r[0]}"><span class="me-row-ic">${icon(r[1])}</span><span class="me-row-tx"><b>${r[2]}</b><small>${r[3]}</small></span><span class="me-row-go">${icon('chevron')}</span></button>`).join('')}
      <button class="me-row" data-act="openSettings"><span class="me-row-ic">${icon('gear')}</span><span class="me-row-tx"><b>设置</b><small>行为记录、边界与账号</small></span><span class="me-row-go">${icon('chevron')}</span></button>
      <button class="me-row" data-act="logout"><span class="me-row-ic">${icon('back')}</span><span class="me-row-tx"><b>退出登录</b><small>下次回来，她还在</small></span><span class="me-row-go">${icon('chevron')}</span></button>
    </div>
    <p class="page-boundary">${esc(mentorName())}是陪你做决定的工具，不做心理诊断，也不承诺任何结果。<br>如果出现伤害自己的念头，请拨 12356，或去最近医院的心理科。</p>
  </div>`;
};
ACTIONS.openCreate = () => navigate('#/create');
ACTIONS.openConnect = () => navigate('#/connect');
ACTIONS.openProfileTab = () => { S.ui.memoryTab = 'profile'; navigate('#/memory'); };
ACTIONS.openSettings = () => openSettingsSheet();
ACTIONS.openMembership = () => openMembershipSheet();
ACTIONS.openReviews = () => openReviewsHub();
ACTIONS.logout = () => {
  if (!confirm('退出登录？下次用账号密码回来，她记着的都还在。')) return;
  stopSpeakSafe(); clearSession(); S.state = null; S.prefs = null; closeSheet(); showAuth('login');
};
ACTIONS.exportData = async () => {
  try {
    const data = await api('/api/v1/export');
    downloadBlob(JSON.stringify(data, null, 2), 'application/json', 'zhixia-export-' + new Date().toISOString().slice(0, 10) + '.json');
    toast('导出好了');
  } catch (e) { toast(e.message || '导出没有成功'); }
};
function downloadBlob(content, type, filename) {
  const blob = content instanceof Blob ? content : new Blob([content], { type });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a'); a.href = url; a.download = filename; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

/* ============================================================
   记忆簿
   ============================================================ */
async function loadMemoryData() {
  const [stars, memories, events, entries, profile] = await Promise.all([
    api('/api/v1/stars').catch(() => ({ cards: [] })),
    api('/api/v1/memories').catch(() => ({ memories: [] })),
    api('/api/v1/events').catch(() => ({ events: [] })),
    api('/api/v1/profile/entries').catch(() => ({ entries: [], memories: [] })),
    api('/api/v1/profile').catch(() => ({ dimensions: [] })),
  ]);
  S.stars = stars.cards || []; S.memories = memories.memories || []; S.events = events.events || [];
  S.entries = entries.entries || []; S.entryMemories = entries.memories || []; S.profile = profile;
}
renderMemory = function (view) {
  const tab = S.ui.memoryTab || 'stars';
  view.innerHTML = `<div class="subpage-wrap">${topbar({ title: '记忆簿', sub: '她怎么记你', back: true, right: '<button class="icon-btn" data-act="openSearch" aria-label="搜索">' + icon('search') + '</button>' })}<div class="home-loading">${spinner('翻看她的记性…')}</div></div>`;
  loadMemoryData().then(() => { if (S.route === 'memory') paintMemory(view); }).catch(e => { if (S.route === 'memory') { paintMemory(view); toast(e.message || '记忆簿没有加载完整'); } });
};
function paintMemory(view) {
  const tab = S.ui.memoryTab || 'stars';
  const tabs = [['stars', '星念'], ['memories', '记忆'], ['events', '事件簿'], ['profile', '档案']];
  let body = '';
  if (tab === 'stars') {
    body = (S.stars || []).length ? `<div class="stars-grid">${S.stars.map((c, i) => starCard(c, i)).join('')}</div>` :
      emptyBlock('star', '还没有星念', '和她聊到一句想留下的话，长按那条消息，收进星念。', '<button class="btn gold sm" data-act="openChat">去找知夏</button>');
  } else if (tab === 'memories') {
    if ((S.memories || []).length) {
      const layerName = { short: '最近', mid: '这阵子', long: '长期' };
      const kindName = { fact: '事实', preference: '偏好', event: '事件', goal: '目标', concern: '心事', relationship: '关系', boundary: '边界', pattern: '模式', note: '小事' };
      body = `<div class="memo-list">${S.memories.map(m => `
        <article class="memo-card ${m.status === 'active' ? 'active' : 'pending'}">
          <span class="memo-top"><i class="pill soft">${esc(kindName[m.kind] || layerName[m.layer] || m.layer || '记忆')}</i><span>${m.status === 'active' ? '她记下了' : '待你确认'} · ${esc(fmtDate(m.occurred_at || m.updated_at || m.created_at))}</span></span>
          <b>${esc(m.topic || '一件小事')}</b><p>${esc(m.content)}</p>
          ${m.evidence_quote ? `<small class="memo-quote">你当时说：「${esc(m.evidence_quote)}」</small>` : ''}
          <div class="memo-acts">
            ${m.status !== 'active' ? `<button class="memo-act on" data-act="confirmMemory" data-id="${esc(m.id)}">留下</button>` : ''}
            <button class="memo-act" data-act="editMemory" data-id="${esc(m.id)}" data-content="${esc(m.content || '')}">改一改</button>
            <button class="memo-act danger" data-act="deleteMemory" data-id="${esc(m.id)}">忘掉</button>
          </div>
        </article>`).join('')}</div>`;
    } else {
      body = `<div class="memo-empty">
        ${emptyBlock('book', '长期记忆还在长出来', '她把你答过的事实放在「档案」里，把聊过的重要事情收进这里。')}
        <div class="memo-facts"><h4>她目前记下的关键事实</h4>${(S.entries || []).length ? `<div class="fact-grid">${S.entries.slice(0, 8).map(e => `<div class="fact-mini"><span>${esc(e.label)}</span><b>${esc(e.value)}</b></div>`).join('')}</div>` : '<p class="soft-empty">还没有。去聊聊或者先建档。</p>'}</div>
      </div>`;
    }
  } else if (tab === 'events') {
    const events = (S.events || []).filter(e => !String(e.kind || '').startsWith('crisis')).slice(0, 120);
    body = events.length ? `<div class="timeline">${events.map(e => `
      <div class="tl-item"><span class="tl-dot"></span><div class="tl-body"><span class="tl-top"><b>${esc(eventLabel(e.kind))}</b><time>${esc(fmtDate(e.occurred_at, true))}</time></span><p>${esc(e.content)}</p></div></div>`).join('')}</div>` : emptyBlock('clock', '事件簿还是空的', '你们聊过的事、改过的方向，都会留在这里。');
  } else {
    const dims = ((S.profile && S.profile.dimensions) || []);
    body = `
      <section class="profile-block">
        <h3>你的现实条件</h3>
        <p class="profile-note">这些是判断的依据。变了就改，改了会重算。</p>
        <div class="entry-list">
          ${(S.entries || []).map(e => `<div class="entry-row"><span class="entry-label">${esc(e.label)}</span><span class="entry-val">${esc(e.value)}</span><button class="icon-btn sm" data-act="editEntry" data-card="${esc(e.card)}" aria-label="修改">${icon('edit')}</button></div>`).join('') || '<p class="soft-empty">还没有档案。先让知夏认识你。</p>'}
        </div>
      </section>
      <section class="profile-block">
        <h3>她看到的你</h3>
        <p class="profile-note">画像是区间，不是标签。缺证据的维度不会硬写。</p>
        <div class="dim-list">
          ${dims.length ? dims.map(d => { let ev = 0; try { ev = (JSON.parse(d.evidence_json || '[]').length) + (JSON.parse(d.counter_json || '[]').length); } catch (e) {} return `
            <div class="dim-row"><span class="dim-name">${esc(DIM_NAMES[d.dimension] || d.dimension)}</span>
              <div class="dim-bar"><i style="left:${Math.round((d.low || 0) * 100)}%;width:${Math.max(4, Math.round(((d.high || 0) - (d.low || 0)) * 100))}%"></i></div>
              <span class="dim-val">${Math.round((d.low || 0) * 100)}–${Math.round((d.high || 0) * 100)}%</span></div>`; }).join('') : '<p class="soft-empty">还没有足够的证据。多聊几句，画像会慢慢长出来。</p>'}
        </div>
        <p class="profile-fine">当前只依据你的回答，范围会随对话证据变化。</p>
      </section>`;
  }
  view.innerHTML = `
  <div class="subpage-wrap">
    ${topbar({ title: '记忆簿', sub: '她怎么记你', back: true, right: '<button class="icon-btn" data-act="openSearch" aria-label="搜索">' + icon('search') + '</button>' })}
    <div class="mem-tabs">${tabs.map(t => `<button class="mem-tab ${t[0] === tab ? 'on' : ''}" data-act="setMemoryTab" data-val="${t[0]}">${t[1]}</button>`).join('')}</div>
    ${body}
    <p class="page-boundary">这些记录只属于你。你可以随时导出，或者删掉。</p>
  </div>`;
}
ACTIONS.setMemoryTab = (el) => { S.ui.memoryTab = el.dataset.val || 'stars'; paintMemory($('#view')); };
ACTIONS.confirmMemory = async (el) => {
  try { await api('/api/v1/memories/' + encodeURIComponent(el.dataset.id) + '/confirm', { method: 'POST', body: '{}' }); S.memories = (await api('/api/v1/memories')).memories || []; paintMemory($('#view')); toast('留下了'); }
  catch (e) { toast(e.message || '没有留下'); }
};
ACTIONS.editMemory = async (el) => {
  const old = el.dataset.content || '';
  const v = window.prompt('她记得的是这一句。哪里不对，改掉：', old);
  if (v === null) return;
  const content = v.trim(); if (!content || content === old) return;
  try {
    await api('/api/v1/memories/' + encodeURIComponent(el.dataset.id) + '/correct', { method: 'POST', body: JSON.stringify({ content, reason: '用户修改' }) });
    S.memories = (await api('/api/v1/memories')).memories || []; paintMemory($('#view')); toast('改好了');
  } catch (e) { toast(e.message || '没有改成'); }
};
ACTIONS.deleteMemory = async (el) => {
  if (!confirm('让她忘掉这件事？之后她不会再拿这件事来提。')) return;
  try {
    await api('/api/v1/memories/' + encodeURIComponent(el.dataset.id), { method: 'DELETE' });
    S.memories = (await api('/api/v1/memories')).memories || []; paintMemory($('#view')); toast('她不会再提了');
  } catch (e) { toast(e.message || '没有删掉'); }
};
ACTIONS.openStar = (el) => {
  const c = (S.stars || []).find(x => x.id === el.dataset.id); if (!c) return;
  openSheet(`
    <div class="star-detail">
      <div class="star-big theme-${esc(c.theme || 'gold')}">
        <span class="star-no">No. ${String((S.stars || []).indexOf(c) + 1).padStart(2, '0')}</span>
        <span class="star-art">${icon('spark')}<i></i><i></i><i></i></span>
        <span class="star-quote">“${esc(c.quote)}”</span>
        <span class="star-foot"><em>${esc(c.from || '知夏')}</em><time>${esc(fmtDate(c.created_at))}</time></span>
      </div>
      <p class="star-origin">${c.source === 'chat' ? '从一次对话里收下的瞬间' : c.source === 'onboarding' ? '建档那天，你写下的第一步' : c.source === 'action' ? '从一件做完的事里长出来的' : '你留给自己的话'}</p>
      <div class="sheet-actions">
        <button class="btn ghost wide" data-act="copyStar" data-id="${esc(c.id)}">${icon('copy')} 复制这句话</button>
        <button class="btn danger ghost wide" data-act="deleteStar" data-id="${esc(c.id)}">${icon('trash')} 删掉这张星念</button>
      </div>
    </div>`, { title: '一张星念' });
};
ACTIONS.copyStar = (el) => { const c = (S.stars || []).find(x => x.id === el.dataset.id); if (c) copyText(c.quote); };
ACTIONS.deleteStar = async (el) => {
  if (!confirm('删掉这张星念？对话记录还会留着，但这张卡不在了。')) return;
  try {
    await api('/api/v1/stars/delete', { method: 'POST', body: JSON.stringify({ id: el.dataset.id }) });
    S.stars = S.stars.filter(x => x.id !== el.dataset.id);
    closeSheet();
    if (S.route === 'memory') paintMemory($('#view')); else if (S.route === 'me') renderMe($('#view'));
    toast('删掉了');
  } catch (e) { toast(e.message || '没有删掉'); }
};

/* ============================================================
   知夏 · 导师主页
   ============================================================ */
renderMentor = function (view) {
  const p = S.prefs || {};
  const days = companionDays();
  const scenes = Object.keys(SCENES).map(k => { const s = SCENES[k]; return `<button class="scene-card" data-act="chatWithPrompt" data-prompt="${esc(s.prompt)}"><span>${icon(s.icon)}</span><b>${s.name}</b><small>${s.desc}</small></button>`; }).join('');
  view.innerHTML = `
  <div class="mentor-page">
    <div class="mentor-page-hero">
      <img src="${heroUrl()}" alt="">
      <div class="mp-shade"></div>
      <div class="mp-top"><button class="icon-btn glass" data-act="goBack" aria-label="返回">${icon('back')}</button><button class="icon-btn glass" data-act="openSettings" aria-label="设置">${icon('more')}</button></div>
      <div class="mp-copy">
        <span class="eyebrow">✦ 你的成长导师</span>
        <h1>${esc(mentorName())}</h1>
        <p class="mp-full">沈知夏 · 三十岁 · 杭州</p>
        <div class="mp-tags"><i>直率</i><i>护短</i><i>先算钱和时间</i></div>
        <div class="mp-stats"><span><b>1</b>连接者</span><span><b>${turnsCount()}</b>聊过</span><span><b>${days}</b>天陪伴</span></div>
      </div>
    </div>
    <div class="mp-body">
      <p class="mp-intro">${mentorIntroLine()}</p>
      <div class="mp-actions">
        <button class="btn gold wide" data-act="openChat">${icon('link')} 开始对话</button>
        <button class="btn ghost wide" data-act="openCallChooser">${icon('phone')} 语音通话</button>
      </div>
      <div class="quick-line">
        <button class="quick-chip" data-act="openWishSheet">${icon('wish')} 许愿池</button>
        <button class="quick-chip" data-act="openComments">${icon('note')} 回音壁</button>
        <button class="quick-chip" data-act="goMemory">${icon('book')} 记忆簿</button>
      </div>
      <section class="block">
        <div class="section-head"><h3>她能陪你</h3></div>
        <div class="scene-grid">${scenes}</div>
      </section>
      <section class="block">
        <div class="section-head"><h3>我们怎么相处</h3></div>
        <div class="trust-card">
          <p><b>她记得</b> 你说过的现实条件、做过的决定、卡住的地方。你也随时能看、能改、能删。</p>
          <p><b>她会反对</b> 但只反对你拿自己撒气，不替你做人生决定。</p>
          <p><b>她不会</b> 用失联、吃醋、催你付费留住你。忙起来三天不来，她也在。</p>
        </div>
      </section>
      <p class="page-boundary">${esc(mentorName())}的话由 AI 生成，不替代专业诊断。如果出现伤害自己的念头，请拨 12356。</p>
    </div>
  </div>`;
};
ACTIONS.chatWithPrompt = (el) => {
  const prompt = el.dataset.prompt || '';
  closeSheet();
  S.ui.chat.prefill = prompt;
  if (S.route === 'chat') { renderChat($('#view')); } else navigate('#/chat');
};

/* ============================================================
   通用：离开前确保路由渲染函数存在
   ============================================================ */
