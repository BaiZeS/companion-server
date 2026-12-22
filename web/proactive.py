#!/usr/bin/env python3
"""主动与记忆：承诺表、事件日志、待发队列。

单用户验证期只做三件事：记住他说过的事、记下她答应过的事、到点主动开口。
"""
from __future__ import annotations

import threading
import time
from datetime import date, datetime, timedelta

SCHEMA = """
CREATE TABLE IF NOT EXISTS p_events(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, kind TEXT NOT NULL,
  text TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS p_commitments(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, text TEXT NOT NULL,
  due_date TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open',
  created_at TEXT NOT NULL, asked_at TEXT);
CREATE TABLE IF NOT EXISTS p_outbox(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, text TEXT NOT NULL,
  reason TEXT NOT NULL DEFAULT '', due_at TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued', created_at TEXT NOT NULL);
"""


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _today() -> str:
    return date.today().isoformat()


def init(conn) -> None:
    conn.executescript(SCHEMA)
    conn.commit()


def log_event(conn, user_id: str, kind: str, text: str) -> None:
    text = (text or "").strip()
    if len(text) < 4:
        return
    conn.execute(
        "INSERT INTO p_events(user_id,kind,text,created_at) VALUES(?,?,?,?)",
        (user_id, kind, text[:300], _now()))
    conn.commit()


def add_commitment(conn, user_id: str, text: str, due_date: str) -> int:
    cur = conn.execute(
        "INSERT INTO p_commitments(user_id,text,due_date,created_at) VALUES(?,?,?,?)",
        (user_id, text[:200], due_date, _now()))
    conn.commit()
    return int(cur.lastrowid)


def enqueue(conn, user_id: str, text: str, reason: str = "", due_at: str | None = None) -> int:
    cur = conn.execute(
        "INSERT INTO p_outbox(user_id,text,reason,due_at,created_at) VALUES(?,?,?,?,?)",
        (user_id, text[:300], reason[:80], due_at or _now(), _now()))
    conn.commit()
    return int(cur.lastrowid)


def memory_block(conn, user_id: str, limit: int = 4) -> str:
    """给模型的记忆块：最近发生的事 + 还挂着的承诺。

    用户刚说的话已经在最近对话里了，这里不再重复塞 'say'；
    否则她容易把原话当作“旧事”反复引用。
    """
    evs = [r[0] for r in conn.execute(
        "SELECT text FROM p_events WHERE user_id=? AND kind NOT IN ('say','industry_push') "
        "ORDER BY id DESC LIMIT ?", (user_id, limit))]
    cms = [(r[0], r[1]) for r in conn.execute(
        "SELECT text,due_date FROM p_commitments WHERE user_id=? AND status='open' "
        "ORDER BY due_date LIMIT 3", (user_id,))]
    if not evs and not cms:
        return ""
    parts = []
    if evs:
        parts.append("最近他说过的事（新的在前）：\n" + "\n".join(f"- {t}" for t in evs))
    if cms:
        parts.append("你答应过要问的事：\n" + "\n".join(f"- {t}（{d}）" for t, d in cms))
    parts.append("用得上就提一句，用不上别硬塞。提的时候说具体的，不要复述。")
    return "\n\n".join(parts)


def tick(conn, user_id: str, store_mod) -> list[str]:
    """把到期的东西变成她说的话。"""
    sent: list[str] = []
    today = _today()
    now = _now()
    for cid, text in conn.execute(
            "SELECT id,text FROM p_commitments WHERE user_id=? AND status='open' "
            "AND due_date<=? ORDER BY due_date LIMIT 2", (user_id, today)):
        msg = f"上次说好的{text}，今天该有信儿了。怎么样了"
        store_mod.add_turn(conn, user_id, "mentor", msg, {"proactive": True, "reason": "commitment"})
        conn.execute("UPDATE p_commitments SET status='asked', asked_at=? WHERE id=?", (now, cid))
        sent.append(msg)
    for oid, text in conn.execute(
            "SELECT id,text FROM p_outbox WHERE user_id=? AND status='queued' AND due_at<=? "
            "ORDER BY due_at LIMIT 2", (user_id, now)):
        store_mod.add_turn(conn, user_id, "mentor", text, {"proactive": True, "reason": "outbox"})
        conn.execute("UPDATE p_outbox SET status='sent' WHERE id=?", (oid,))
        sent.append(text)
    conn.commit()
    return sent


# ---------------------------------------------------------------- 自动承诺

import re as _re

_TIME_RE = _re.compile(
    r"(今天|明天|后天|大后天|周末|下周[一二三四五六日天]|周[一二三四五六日天]|"
    r"星期[一二三四五六日天]|礼拜[一二三四五六日天]|下个?月\d{1,2}[号日]|\d+天后)")
_PROMISE_RE = _re.compile(
    r"(再问你|问你|回你|跟你说|提醒你|一起看|再看|发你|找你|对一下|确认|"
    r"给你答复|给你准信|给个准信|答复你|来问你|问问你|等你|等你的信|等你消息|"
    r"收作业|来收|盯你)")
_WEEK = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}
# 模糊承诺：没有具体日期，但答应了要再说
_FUZZY = (("过两天", 2), ("改天", 3), ("回头", 1), ("晚点", 1), ("之后", 1))


def _resolve_date(token: str, today: date) -> str | None:
    if token == "今天":
        return today.isoformat()
    if token == "明天":
        return (today + timedelta(days=1)).isoformat()
    if token == "后天":
        return (today + timedelta(days=2)).isoformat()
    if token == "大后天":
        return (today + timedelta(days=3)).isoformat()
    if token == "周末":
        return (today + timedelta(days=(5 - today.weekday()) % 7 or 7)).isoformat()
    m = _re.match(r"下周([一二三四五六日天])", token)
    if m:
        target = _WEEK[m.group(1)]
        days = (target - today.weekday()) % 7 + 7
        return (today + timedelta(days=days)).isoformat()
    m = _re.match(r"(?:周|星期|礼拜)([一二三四五六日天])", token)
    if m:
        target = _WEEK[m.group(1)]
        days = (target - today.weekday()) % 7
        days = days or 7
        return (today + timedelta(days=days)).isoformat()
    m = _re.match(r"下个?月(\d{1,2})[号日]", token)
    if m:
        month = today.month % 12 + 1
        year = today.year + (1 if month == 1 else 0)
        return date(year, month, int(m.group(1))).isoformat()
    m = _re.match(r"(\d+)天后", token)
    if m:
        return (today + timedelta(days=int(m.group(1)))).isoformat()
    return None


def extract_commitments(text: str, today: date | None = None, *, fuzzy: bool = True) -> list[tuple[str, str]]:
    """从一句话里抽出"什么时候要做什么"。只认同时出现时间和承诺动作的句子。

    fuzzy=False 时只认明确时间（明天/周五/下月 3 号），用于导师回复：
    “回头再想”“晚点说”这类顺口话不能变成明天要追问的承诺。
    """
    today = today or date.today()
    out: list[tuple[str, str]] = []
    for sentence in _re.split(r"[。！？!?\n]", text or ""):
        sentence = sentence.strip()
        if not sentence:
            continue
        t = _TIME_RE.search(sentence)
        p = _PROMISE_RE.search(sentence)
        fuzzy_hit = next(((w, d) for w, d in _FUZZY if w in sentence), None) if fuzzy else None
        if not p and not fuzzy_hit:
            continue
        if t:
            due = _resolve_date(t.group(1), today)
        elif fuzzy_hit:
            due = (today + timedelta(days=fuzzy_hit[1])).isoformat()
        else:
            due = None
        if not due:
            continue
        end = p.end() if p else len(sentence)
        action = sentence[:end][-40:].strip("，,、 ")
        action = _TIME_RE.sub("", action).strip("，,、 ")
        if len(action) < 4:
            continue
        out.append((action[:40], due))
    # 同一句只留一条；同一承诺重复出现也只留一条
    seen: set[tuple[str, str]] = set()
    uniq = []
    for item in out:
        if item in seen:
            continue
        seen.add(item)
        uniq.append(item)
    return uniq[:2]


_MODAL_RE = _re.compile(r"^[能行好可没问题嗯啊哦，,、\s]+")


def _topic(action: str) -> str:
    """承诺存成话题，不存她的原话，免得提醒时读起来别扭。"""
    if _re.search(r"答复|准信", action):
        return "那份答复"
    return "那件事"


def capture(conn, user_id: str, text: str) -> list[str]:
    """把承诺落表；同文本三天内不重复记。"""
    saved: list[str] = []
    for action, due in extract_commitments(text, fuzzy=False):
        action = _topic(_MODAL_RE.sub("", action).strip("，,、 "))
        exists = conn.execute(
            "SELECT 1 FROM p_commitments WHERE user_id=? AND text=? AND due_date=? AND status='open'",
            (user_id, action, due)).fetchone()
        if exists:
            continue
        add_commitment(conn, user_id, action, due)
        saved.append(f"{action}（{due}）")
    return saved


def start(conn_factory, users_fn, store_mod, interval: int = 30):
    def loop():
        while True:
            try:
                conn = conn_factory()
                try:
                    for uid in users_fn():
                        tick(conn, uid, store_mod)
                finally:
                    conn.close()
            except Exception as exc:
                print(f"[proactive] {exc}", flush=True)
            time.sleep(interval)

    t = threading.Thread(target=loop, daemon=True, name="proactive")
    t.start()
    return t
