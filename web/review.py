#!/usr/bin/env python3
"""复盘：7 天、28 天、90 天各一次。

方案 §7.3 定的节奏：
- 7 天：动作卡复盘（做了什么、卡在哪、下一步）
- 28 天：画像校准（新证据、反证、冲突）
- 90 天：方向假设重写（保留、调整、放弃，写理由）

复盘不是问卷，是"到点了回头看一眼"：三个问题，答完立刻改变后面的安排。
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

KINDS = {
    "day7": {"label": "七天复盘", "offset": 7,
             "title": "这一周你做了几件事？",
             "intro": "七天前我们把这周排了三件。回头看，比往前看有用。"},
    "day28": {"label": "一个月校准", "offset": 28,
              "title": "一个月了，把画像对一遍",
              "intro": "一个月足够看出一些规律。我要用这段时间的证据，把当初的区间改一改。"},
    "day90": {"label": "三个月重写方向", "offset": 90,
              "title": "三个月，方向可以重写了",
              "intro": "当初那三条路是假设。三个月过去，该保留的保留，该放下的放下。"},
}

# 每种复盘的问题（卡片形式，与建档一致）
QUESTIONS = {
    "day7": [
        {"id": "did", "label": "完成情况", "title": "这周排的三件事，你完成了几件？",
         "hint": "按实际填，没做完不影响后面的安排。",
         "options": [{"v": "3", "label": "三件都做了"}, {"v": "2", "label": "做了两件"},
                     {"v": "1", "label": "只做了一件"}, {"v": "0", "label": "一件没做"}]},
        {"id": "block", "label": "卡点", "title": "卡住的地方是什么？",
         "hint": "选最接近的一项；都不是就自己写。",
         "options": [{"v": "time", "label": "时间不够"}, {"v": "info", "label": "不知道从哪下手"},
                     {"v": "mood", "label": "不想动"}, {"v": "external", "label": "外部原因（家里、钱、身体）"},
                     {"v": "none", "label": "没卡住"}]},
        {"id": "next", "label": "下周重心", "title": "下周你想把力气放在哪？",
         "hint": "只选一项，我会按这个重排。",
         "options": [{"v": "job", "label": "继续找工作"}, {"v": "exam", "label": "备考"},
                     {"v": "money", "label": "先解决现金流"}, {"v": "rest", "label": "先歇一歇"}]},
    ],
    "day28": [
        {"id": "change", "label": "变化", "title": "这一个月，你觉得自己最大的变化是什么？",
         "hint": "一句话就行，不用总结得很漂亮。",
         "type": "text", "placeholder": "例：敢投简历了，但还是怕面试"},
        {"id": "risk", "label": "风险", "title": "现在回头看，你更能接受哪种风险？",
         "hint": "这一项会改画像里的风险区间。",
         "options": [{"v": "try", "label": "先试再说"}, {"v": "think", "label": "想清楚再动"},
                     {"v": "avoid", "label": "尽量别出错"}]},
        {"id": "speed", "label": "节奏", "title": "你现在做决定的速度，和一个月前比？",
         "hint": "这一项会改时间偏好区间。",
         "options": [{"v": "faster", "label": "快多了"}, {"v": "same", "label": "差不多"},
                     {"v": "slower", "label": "更慢了"}]},
    ],
    "day90": [
        {"id": "keep", "label": "保留", "title": "三条路里，哪条你想保留？",
         "hint": "可以选一条，也可以说都不选。",
         "type": "text", "placeholder": "例：保留第二条，考公并行"},
        {"id": "drop", "label": "放下", "title": "哪条可以放下了？为什么？",
         "hint": "写理由比写结论有用。",
         "type": "text", "placeholder": "例：校招那条，身份过期了"},
        {"id": "next", "label": "下一步", "title": "接下来三个月，你想达成什么？",
         "hint": "一句话，具体到能验证。",
         "type": "text", "placeholder": "例：三个月内拿到一个 offer"},
    ],
}


def _now() -> datetime:
    return datetime.now(timezone.utc).astimezone()


def ensure_unique(conn) -> None:
    """同一用户同一类复盘只能有一条，否则并发建出两条，完成一条另一条永远挂着。"""
    try:
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_reviews_user_kind "
                     "ON reviews(user_id,kind)")
        conn.commit()
    except Exception:
        pass


def ensure_table(conn) -> None:
    conn.execute(
        """CREATE TABLE IF NOT EXISTS reviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            due_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            answers_json TEXT NOT NULL DEFAULT '{}',
            effect_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            completed_at TEXT NOT NULL DEFAULT ''
        )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_reviews_user ON reviews(user_id, status)")
    conn.commit()


def start_date(conn, user_id: str) -> date | None:
    """建档日：取最早一条 intake 事件的日期。"""
    row = conn.execute(
        "SELECT MIN(substr(occurred_at,1,10)) FROM events WHERE user_id=? AND kind LIKE 'intake_%'",
        (user_id,)).fetchone()
    if row and row[0]:
        return date.fromisoformat(row[0])
    row = conn.execute(
        "SELECT MIN(substr(created_at,1,10)) FROM users WHERE id=?", (user_id,)).fetchone()
    return date.fromisoformat(row[0]) if row and row[0] else None


def ensure_schedule(conn, user_id: str) -> list[dict]:
    """按建档日排出三次复盘；已存在的不重复创建。"""
    ensure_table(conn)
    base = start_date(conn, user_id)
    if not base:
        return []
    rows = {r["kind"]: dict(r) for r in conn.execute(
        "SELECT * FROM reviews WHERE user_id=?", (user_id,))}
    for kind, meta in KINDS.items():
        if kind in rows:
            continue
        due = base + timedelta(days=meta["offset"])
        conn.execute(
            "INSERT OR IGNORE INTO reviews(user_id,kind,due_at,status,created_at) "
            "VALUES(?,?,?,'pending',?)",
            (user_id, kind, due.isoformat(), _now().isoformat(timespec="seconds")))
    conn.commit()
    return [dict(r) for r in conn.execute(
        "SELECT * FROM reviews WHERE user_id=? ORDER BY due_at", (user_id,))]


def pending(conn, user_id: str) -> list[dict]:
    """到期且未完成的复盘。"""
    ensure_schedule(conn, user_id)
    today = date.today().isoformat()
    return [dict(r) for r in conn.execute(
        "SELECT * FROM reviews WHERE user_id=? AND status='pending' AND due_at<=? ORDER BY due_at",
        (user_id, today))]


def upcoming(conn, user_id: str) -> list[dict]:
    ensure_schedule(conn, user_id)
    today = date.today().isoformat()
    return [dict(r) for r in conn.execute(
        "SELECT * FROM reviews WHERE user_id=? AND status='pending' AND due_at>? ORDER BY due_at",
        (user_id, today))]


def questions_for(kind: str) -> list[dict]:
    return QUESTIONS.get(kind, [])


def complete(store, conn, user_id: str, review_id: int, answers: dict) -> dict:
    """完成一次复盘，并把结果落到后面的安排上。"""
    ensure_table(conn)
    row = conn.execute("SELECT * FROM reviews WHERE id=? AND user_id=?",
                       (review_id, user_id)).fetchone()
    if not row:
        raise ValueError("复盘不存在")
    if row["status"] == "done":
        raise ValueError("这次复盘已经做过了")

    kind = row["kind"]
    import json as _json
    effects: dict = {}

    eid = store.add_event(conn, user_id, f"review_{kind}",
                          _json.dumps(answers, ensure_ascii=False), source="复盘")

    if kind == "day7":
        effects = _apply_day7(store, conn, user_id, answers, eid)
    elif kind == "day28":
        effects = _apply_day28(store, conn, user_id, answers, eid)
    elif kind == "day90":
        effects = _apply_day90(store, conn, user_id, answers, eid)

    conn.execute(
        "UPDATE reviews SET status='done',answers_json=?,effect_json=?,completed_at=? WHERE id=?",
        (_json.dumps(answers, ensure_ascii=False), _json.dumps(effects, ensure_ascii=False),
         _now().isoformat(timespec="seconds"), review_id))
    conn.commit()
    return {"kind": kind, "effects": effects, "event_id": eid}


def skip(conn, user_id: str, review_id: int) -> None:
    ensure_table(conn)
    conn.execute("UPDATE reviews SET status='skipped',completed_at=? WHERE id=? AND user_id=?",
                 (_now().isoformat(timespec="seconds"), review_id, user_id))
    conn.commit()


# ---------------------------------------------------------------- 各次复盘的后果

def _apply_day7(store, conn, user_id: str, answers: dict, eid: str) -> dict:
    """七天复盘：调整本周排期，写一条记忆。"""
    import week as week_mod
    import followup as followup_mod

    effects: dict = {}
    block = str(answers.get("block", ""))
    next_focus = str(answers.get("next", ""))
    did = str(answers.get("did", ""))

    # 卡点写进记忆，后面追问会用到
    if block and block != "none":
        label = {"time": "时间不够", "info": "不知道从哪下手", "mood": "不想动",
                 "external": "外部原因"}.get(block, block)
        store.propose_memory(conn, user_id, "short", "本周卡点", label, [eid],
                             sensitivity="low", confidence="high")
        effects["block"] = label

    # 先写重心，再重排——顺序反了的话，重排用的还是旧重心
    if next_focus:
        mapping = {"job": "继续找工作", "exam": "备考", "money": "先解决现金流", "rest": "先歇一歇"}
        focus = mapping.get(next_focus, next_focus)
        store.set_constraint(conn, user_id, "week_focus", focus, evidence_event_id=eid)
        effects["focus"] = focus

    try:
        done = int(did)
    except ValueError:
        done = None
    if done is not None and done <= 1:
        week_mod.rebuild(conn, user_id)
        effects["replanned"] = True
        effects["reason"] = "上周完成不到两件，这周重新排"

    effects["completed"] = done if done is not None else did
    return effects


def _apply_day28(store, conn, user_id: str, answers: dict, eid: str) -> dict:
    """一个月校准：用这段时间的反馈改画像区间。"""
    import intake as intake_mod

    effects: dict = {}
    rows = {r["dimension"]: dict(r) for r in conn.execute(
        "SELECT dimension,low,high FROM profile_dims WHERE user_id=?", (user_id,))}

    risk = str(answers.get("risk", ""))
    if risk in ("try", "think", "avoid"):
        lo, hi = risk_map(risk)
        old = rows.get("risk")
        store.set_dimension(conn, user_id, "risk", lo, hi, [eid])
        effects["risk"] = {"from": [old["low"], old["high"]] if old else None, "to": [lo, hi]}

    speed = str(answers.get("speed", ""))
    if speed in ("faster", "same", "slower"):
        old = rows.get("time")
        lo, hi = (old["low"], old["high"]) if old else (0.3, 0.5)
        shift = {"faster": 0.12, "same": 0.0, "slower": -0.12}[speed]
        lo = max(0.0, min(1.0, lo + shift))
        hi = max(0.0, min(1.0, hi + shift))
        store.set_dimension(conn, user_id, "time", lo, hi, [eid])
        effects["time"] = {"from": [old["low"], old["high"]] if old else None, "to": [lo, hi]}

    change = str(answers.get("change", "")).strip()
    if change:
        store.propose_memory(conn, user_id, "medium", "一个月的变化", change[:200], [eid],
                             sensitivity="low", confidence="high")
        effects["change"] = change[:60]

    return effects


def _apply_day90(store, conn, user_id: str, answers: dict, eid: str) -> dict:
    """三个月重写方向：把三条假设标成待重写，并记下用户的选择。"""
    effects: dict = {}
    keep = str(answers.get("keep", "")).strip()
    drop = str(answers.get("drop", "")).strip()
    nxt = str(answers.get("next", "")).strip()

    if keep or drop:
        content = f"保留：{keep or '未说'}；放下：{drop or '未说'}"
        store.propose_memory(conn, user_id, "long", "方向重写", content[:300], [eid],
                             sensitivity="low", confidence="high")
        effects["rewrite"] = content[:80]

    if nxt:
        store.set_constraint(conn, user_id, "next_3m", nxt[:60], evidence_event_id=eid)
        effects["next"] = nxt[:60]

    # 方向全部打成待重写，等下一轮对话或复盘确认
    conn.execute("UPDATE directions SET status='open',updated_at=? WHERE user_id=?",
                 (_now().isoformat(timespec="seconds"), user_id))
    conn.commit()
    effects["directions_reset"] = True
    return effects


def risk_map(code: str) -> tuple[float, float]:
    return {"try": (0.55, 0.75), "think": (0.35, 0.55), "avoid": (0.15, 0.35)}[code]
