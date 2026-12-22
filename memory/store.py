#!/usr/bin/env python3
"""阶段二最小记忆层：证据绑定、高敏确认、长期版本化、删除真删、画像区间。"""
from __future__ import annotations

import argparse
import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

KB = Path(__file__).resolve().parent
SCHEMA = KB / "schema.sql"
DEFAULT_DB = KB / "data" / "memory.sqlite3"
DIMS = ("risk", "time", "efficacy", "style", "social", "reversibility")


def now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def uid(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


def _ensure_indexes(conn: sqlite3.Connection) -> None:
    """并发保护：同一用户同一周的同类条目、同一类复盘，只允许一条。"""
    for sql in (
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_week_user_start_title "
        "ON week_items(user_id,week_start,title)",
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_reviews_user_kind "
        "ON reviews(user_id,kind)",
    ):
        try:
            conn.execute(sql)
        except Exception:
            pass
    conn.commit()


def init_db(db: Path = DEFAULT_DB) -> sqlite3.Connection:
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db, timeout=10)
    conn.row_factory = sqlite3.Row
    # 回滚日志模式下写者会挡住所有读者：一次聊天里既有落库又有长连接，
    # 并发时实测出现过 "database is locked"，用户直接拿到 400。
    # WAL 允许读与一个写并行，配合 busy_timeout 让冲突退化成等待而不是报错。
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=10000")
        conn.execute("PRAGMA synchronous=NORMAL")
    except sqlite3.Error:
        pass
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    _ensure_memory_columns(conn)
    _ensure_indexes(conn)
    return conn


def _ensure_memory_columns(conn: sqlite3.Connection) -> None:
    """老库平滑升级：memory_items 新增的长记忆字段。"""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(memory_items)")}
    for name, ddl in (
        ("kind", "TEXT NOT NULL DEFAULT 'fact'"),
        ("importance", "INTEGER NOT NULL DEFAULT 2"),
        ("occurred_at", "TEXT NOT NULL DEFAULT ''"),
        ("subject_key", "TEXT NOT NULL DEFAULT ''"),
        ("evidence_quote", "TEXT NOT NULL DEFAULT ''"),
        ("source_turn_id", "INTEGER"),
        ("last_used_at", "TEXT NOT NULL DEFAULT ''"),
        ("use_count", "INTEGER NOT NULL DEFAULT 0"),
    ):
        if name not in cols:
            conn.execute(f"ALTER TABLE memory_items ADD COLUMN {name} {ddl}")
    conn.commit()


def create_user(conn: sqlite3.Connection, user_id: str) -> str:
    conn.execute("INSERT OR IGNORE INTO users(id,created_at) VALUES(?,?)", (user_id, now()))
    conn.commit()
    return user_id


def add_event(conn, user_id: str, kind: str, content: str, *, occurred_at: str | None = None,
              source: str = "", sensitivity: str = "low") -> str:
    eid = uid("E")
    conn.execute(
        "INSERT INTO events(id,user_id,kind,content,occurred_at,source,sensitivity) VALUES(?,?,?,?,?,?,?)",
        (eid, user_id, kind, content, occurred_at or now(), source, sensitivity),
    )
    conn.commit()
    return eid


def propose_memory(conn, user_id: str, layer: str, topic: str, content: str,
                   event_ids: list[str], *, sensitivity: str = "low",
                   confidence: str = "medium", kind: str = "fact",
                   importance: int = 2, occurred_at: str = "", subject_key: str = "",
                   source_turn_id: int | None = None, evidence_quote: str = "") -> str:
    if not event_ids:
        raise ValueError("证据绑定：至少一条原始事件")
    placeholders = ",".join("?" for _ in event_ids)
    got = conn.execute(
        f"SELECT COUNT(*) FROM events WHERE user_id=? AND id IN ({placeholders})",
        [user_id, *event_ids],
    ).fetchone()[0]
    if got != len(set(event_ids)):
        raise ValueError("证据绑定：事件不存在或不属于该用户")
    mid = uid("M")
    status = "active" if sensitivity == "low" else "proposed"
    ts = now()
    conn.execute(
        """INSERT INTO memory_items(id,user_id,layer,topic,content,confidence,status,sensitivity,
                                     kind,importance,occurred_at,subject_key,source_turn_id,evidence_quote,created_at,updated_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (mid, user_id, layer, topic, content, confidence, status, sensitivity,
         kind, importance, occurred_at, subject_key, source_turn_id, evidence_quote[:200], ts, ts),
    )
    for eid in set(event_ids):
        conn.execute("INSERT INTO memory_evidence(memory_id,event_id) VALUES(?,?)", (mid, eid))
    conn.execute(
        "INSERT INTO memory_revisions(memory_id,revision,old_content,new_content,reason,changed_at,changed_by) VALUES(?,?,?,?,?,?,?)",
        (mid, 1, "", content, "初始候选", ts, "system"),
    )
    conn.commit()
    return mid


def set_memory_meta(conn, user_id: str, memory_id: str, **fields) -> None:
    """更新记忆的结构化元数据（不改 content，不改版本）。"""
    allowed = {"kind", "importance", "occurred_at", "subject_key", "topic", "confidence", "sensitivity", "evidence_quote"}
    sets, vals = [], []
    for k, v in fields.items():
        if k in allowed and v is not None:
            sets.append(f"{k}=?")
            vals.append(v)
    if not sets:
        return
    vals.extend([now(), memory_id, user_id])
    conn.execute(
        f"UPDATE memory_items SET {', '.join(sets)}, updated_at=? WHERE id=? AND user_id=?", vals)
    conn.commit()


def confirm_memory(conn, user_id: str, memory_id: str) -> None:
    cur = conn.execute(
        "UPDATE memory_items SET status='active',updated_at=? "
        "WHERE id=? AND user_id=? AND status='proposed'", (now(), memory_id, user_id))
    if cur.rowcount != 1:
        raise ValueError("只能确认 proposed 状态的记忆")
    conn.commit()


def revise_memory(conn, user_id: str, memory_id: str, new_content: str, reason: str, *,
                  changed_by: str = "user", event_id: str | None = None) -> int:
    row = conn.execute(
        "SELECT content,layer FROM memory_items WHERE id=? AND user_id=? AND status='active'",
        (memory_id, user_id)).fetchone()
    if not row:
        raise ValueError("只能修订 active 记忆")
    n = conn.execute("SELECT COALESCE(MAX(revision),0)+1 FROM memory_revisions WHERE memory_id=?", (memory_id,)).fetchone()[0]
    ts = now()
    conn.execute("UPDATE memory_items SET content=?,updated_at=? WHERE id=?", (new_content, ts, memory_id))
    conn.execute(
        "INSERT INTO memory_revisions(memory_id,revision,old_content,new_content,reason,changed_at,changed_by) VALUES(?,?,?,?,?,?,?)",
        (memory_id, n, row["content"], new_content, reason, ts, changed_by),
    )
    if event_id:
        conn.execute("INSERT OR IGNORE INTO memory_evidence(memory_id,event_id) VALUES(?,?)", (memory_id, event_id))
    conn.commit()
    return n


def delete_memory(conn, memory_id: str, user_id: str, reason: str) -> None:
    row = conn.execute("SELECT user_id FROM memory_items WHERE id=?", (memory_id,)).fetchone()
    if not row or row["user_id"] != user_id:
        raise ValueError("记忆不存在或不属于该用户")
    conn.execute("DELETE FROM memory_items WHERE id=?", (memory_id,))
    conn.execute(
        "INSERT INTO audit_deletions(user_id,memory_id,deleted_at,reason) VALUES(?,?,?,?)",
        (user_id, memory_id, now(), reason),
    )
    conn.commit()


def set_dimension(conn, user_id: str, dimension: str, low: float, high: float,
                  evidence: list[str], counter: list[str] | None = None) -> None:
    if dimension not in DIMS:
        raise ValueError(f"未知维度：{dimension}")
    if not evidence:
        raise ValueError("画像必须有证据")
    if not (0 <= low <= high <= 1):
        raise ValueError("区间需满足 0 ≤ low ≤ high ≤ 1")
    conn.execute(
        """INSERT INTO profile_dims(user_id,dimension,low,high,evidence_json,counter_json,updated_at)
           VALUES(?,?,?,?,?,?,?)
           ON CONFLICT(user_id,dimension) DO UPDATE SET low=excluded.low,high=excluded.high,
           evidence_json=excluded.evidence_json,counter_json=excluded.counter_json,updated_at=excluded.updated_at""",
        (user_id, dimension, low, high, json.dumps(evidence, ensure_ascii=False),
         json.dumps(counter or [], ensure_ascii=False), now()),
    )
    conn.commit()


def set_constraint(conn, user_id: str, key: str, value: str, evidence_event_id: str | None = None) -> None:
    old = conn.execute("SELECT value FROM constraints WHERE user_id=? AND key=?", (user_id, key)).fetchone()
    old_val = old["value"] if old else ""
    conn.execute(
        """INSERT INTO constraints(user_id,key,value,evidence_event_id,updated_at) VALUES(?,?,?,?,?)
           ON CONFLICT(user_id,key) DO UPDATE SET value=excluded.value,
           evidence_event_id=excluded.evidence_event_id,updated_at=excluded.updated_at""",
        (user_id, key, value, evidence_event_id, now()),
    )
    if old_val and str(old_val) != str(value):
        conn.execute(
            "INSERT INTO constraint_revisions(user_id,key,old_value,new_value,changed_at) VALUES(?,?,?,?,?)",
            (user_id, key, str(old_val), str(value), now()))
    conn.commit()


def export_user(conn, user_id: str) -> dict:
    memories = []
    for m in conn.execute("SELECT * FROM memory_items WHERE user_id=? AND status='active' ORDER BY created_at", (user_id,)):
        m = dict(m)
        m["evidence"] = [dict(r) for r in conn.execute(
            "SELECT e.id,e.kind,e.content,e.occurred_at,e.source FROM memory_evidence me JOIN events e ON e.id=me.event_id WHERE me.memory_id=?",
            (m["id"],),
        )]
        m["revisions"] = [dict(r) for r in conn.execute(
            "SELECT revision,old_content,new_content,reason,changed_at,changed_by FROM memory_revisions WHERE memory_id=? ORDER BY revision",
            (m["id"],),
        )]
        memories.append(m)
    out = {
        "user_id": user_id,
        "profile": [dict(r) for r in conn.execute("SELECT * FROM profile_dims WHERE user_id=?", (user_id,))],
        "constraints": [dict(r) for r in conn.execute("SELECT * FROM constraints WHERE user_id=?", (user_id,))],
        "memories": memories,
    }
    try:
        row = conn.execute("SELECT * FROM conversation_summaries WHERE user_id=?", (user_id,)).fetchone()
        out["conversation_summary"] = dict(row) if row else None
    except Exception:
        out["conversation_summary"] = None
    try:
        out["commitments"] = [dict(r) for r in conn.execute(
            "SELECT * FROM p_commitments WHERE user_id=? ORDER BY id", (user_id,))]
    except Exception:
        out["commitments"] = []
    try:
        row = conn.execute("SELECT value FROM settings WHERE user_id=? AND key='forgotten_v1'", (user_id,)).fetchone()
        out["forgotten"] = json.loads(row["value"]) if row else []
    except Exception:
        out["forgotten"] = []
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=Path, default=DEFAULT_DB)
    ap.add_argument("--user", required=True)
    ap.add_argument("--export", action="store_true")
    args = ap.parse_args()
    conn = init_db(args.db)
    if args.export:
        print(json.dumps(export_user(conn, args.user), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()


def create_plan(conn, user_id: str, title: str) -> str:
    pid = uid("P")
    conn.execute("INSERT INTO plans(id,user_id,title,status,created_at) VALUES(?,?,?,?,?)",
                 (pid, user_id, title, "active", now()))
    conn.commit()
    return pid


def add_action(conn, plan_id: str, title: str, due_at: str, user_id: str | None = None) -> str:
    if user_id:
        own = conn.execute("SELECT 1 FROM plans WHERE id=? AND user_id=?",
                           (plan_id, user_id)).fetchone()
        if not own:
            raise ValueError("计划不存在")
    aid = uid("A")
    conn.execute("INSERT INTO actions(id,plan_id,title,due_at,status,updated_at) VALUES(?,?,?,?,?,?)",
                 (aid, plan_id, title, due_at, "todo", now()))
    conn.commit()
    return aid


def complete_action(conn, action_id: str, user_id: str | None = None) -> None:
    if user_id:
        own = conn.execute(
            "SELECT 1 FROM actions a JOIN plans p ON p.id=a.plan_id "
            "WHERE a.id=? AND p.user_id=?", (action_id, user_id)).fetchone()
        if not own:
            raise ValueError("动作不存在")
    cur = conn.execute("UPDATE actions SET status='done',updated_at=? WHERE id=? AND status='todo'", (now(), action_id))
    if cur.rowcount != 1:
        raise ValueError("只能完成 todo 动作")
    conn.commit()


def plan_status(conn, user_id: str) -> dict:
    plans = [dict(r) for r in conn.execute(
        "SELECT * FROM plans WHERE user_id=? ORDER BY created_at DESC", (user_id,))]
    for p in plans:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM actions WHERE plan_id=? ORDER BY due_at", (p["id"],))]
        p["actions"] = rows
        p["done"] = sum(1 for a in rows if a["status"] == "done")
        p["total"] = len(rows)
        p["completion"] = round(p["done"] / p["total"], 3) if p["total"] else None
    return {"user_id": user_id, "plans": plans}


# ---------------------------------------------------------------- 方向假设

def save_directions(conn, user_id: str, directions: list[dict]) -> list[str]:
    ids = []
    ts = now()
    for d in directions:
        did = uid("D")
        conn.execute(
            """INSERT INTO directions(id,user_id,name,fit,first_step,window,cost,reversible,
               exit_rule,evidence_json,status,note,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (did, user_id, d.get("name", ""), d.get("fit", ""), d.get("first_step", ""),
             d.get("window", ""), d.get("cost", ""), d.get("reversible", ""),
             d.get("exit", ""), json.dumps(d.get("evidence") or [], ensure_ascii=False),
             "open", "", ts, ts),
        )
        ids.append(did)
    conn.commit()
    return ids


def list_directions(conn, user_id: str) -> list[dict]:
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM directions WHERE user_id=? ORDER BY rowid", (user_id,))]
    for r in rows:
        try:
            r["evidence"] = json.loads(r.pop("evidence_json") or "[]")
        except Exception:
            r["evidence"] = []
    return rows


def set_direction_status(conn, user_id: str, direction_id: str, status: str, note: str = "") -> None:
    if status not in ("open", "kept", "dropped", "adjusted"):
        raise ValueError("状态只能是 open/kept/dropped/adjusted")
    cur = conn.execute(
        "UPDATE directions SET status=?,note=?,updated_at=? WHERE id=? AND user_id=?",
        (status, note, now(), direction_id, user_id))
    if cur.rowcount != 1:
        raise ValueError("方向不存在")
    conn.commit()


# ---------------------------------------------------------------- 对话

def add_turn(conn, user_id: str, role: str, content: str, meta: dict | None = None) -> int:
    cur = conn.execute(
        "INSERT INTO chat_turns(user_id,role,content,meta_json,created_at) VALUES(?,?,?,?,?)",
        (user_id, role, content, json.dumps(meta or {}, ensure_ascii=False), now()))
    conn.commit()
    return cur.lastrowid


def list_turns(conn, user_id: str, limit: int = 50) -> list[dict]:
    rows = [dict(r) for r in conn.execute(
        "SELECT id,role,content,meta_json,created_at FROM chat_turns WHERE user_id=? ORDER BY id DESC LIMIT ?",
        (user_id, limit))]
    rows.reverse()
    for r in rows:
        try:
            r["meta"] = json.loads(r.pop("meta_json") or "{}")
        except Exception:
            r["meta"] = {}
    return rows


# ---------------------------------------------------------------- 行为日志

def log_behavior(conn, user_id: str, kind: str, detail: str = "",
                 chars: int | None = None, ref: str = "") -> int | None:
    """记录一条行为。关闭开关后不再写入，返回 None。"""
    if get_setting(conn, user_id, "behavior_log", "on") != "on":
        return None
    cur = conn.execute(
        "INSERT INTO behavior_events(user_id,kind,detail,chars,ref,created_at) VALUES(?,?,?,?,?,?)",
        (user_id, kind, detail, chars, ref, now()))
    conn.commit()
    return cur.lastrowid


def list_behavior(conn, user_id: str, limit: int = 500) -> list[dict]:
    rows = [dict(r) for r in conn.execute(
        """SELECT id,kind,detail,chars,ref,created_at FROM behavior_events
           WHERE user_id=? ORDER BY id DESC LIMIT ?""", (user_id, limit))]
    rows.reverse()
    return rows


def clear_behavior(conn, user_id: str) -> int:
    cur = conn.execute("DELETE FROM behavior_events WHERE user_id=?", (user_id,))
    conn.commit()
    return cur.rowcount


def get_setting(conn, user_id: str, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM settings WHERE user_id=? AND key=?",
                       (user_id, key)).fetchone()
    return row["value"] if row else default


def set_setting(conn, user_id: str, key: str, value: str) -> None:
    conn.execute(
        """INSERT INTO settings(user_id,key,value,updated_at) VALUES(?,?,?,?)
           ON CONFLICT(user_id,key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at""",
        (user_id, key, value, now()))
    conn.commit()


# ---------------------------------------------------------------- 今天这件事

def save_daily_task(conn, user_id: str, task: dict, day: str | None = None) -> str:
    day = day or now()[:10]
    tid = uid("T")
    ts = now()
    conn.execute(
        """INSERT INTO daily_tasks(id,user_id,day,title,why,cost,verify_by,done_def,due,source,status,created_at,updated_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,'open',?,?)""",
        (tid, user_id, day, task.get("title", ""), task.get("why", ""), task.get("cost", ""),
         task.get("verify", ""), task.get("done_def", ""), task.get("due", ""),
         task.get("source", "system"), ts, ts))
    conn.commit()
    return tid


def today_task(conn, user_id: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM daily_tasks WHERE user_id=? ORDER BY created_at DESC, rowid DESC LIMIT 1",
        (user_id,)).fetchone()
    return dict(row) if row else None


def set_task_status(conn, user_id: str, task_id: str, status: str) -> None:
    if status not in ("open", "done", "rest"):
        raise ValueError("状态只能是 open/done/rest")
    cur = conn.execute("UPDATE daily_tasks SET status=?,updated_at=? WHERE id=? AND user_id=?",
                       (status, now(), task_id, user_id))
    if cur.rowcount != 1:
        raise ValueError("任务不存在")
    conn.commit()


def delete_constraint(conn, user_id: str, key: str) -> bool:
    cur = conn.execute("DELETE FROM constraints WHERE user_id=? AND key=?", (user_id, key))
    conn.commit()
    return cur.rowcount > 0


# ---------------------------------------------------------------- 周计划

def add_week_item(conn, user_id: str, item: dict, week_start: str) -> str:
    wid = uid("W")
    ts = now()
    conn.execute(
        """INSERT INTO week_items(id,user_id,week_start,day_target,title,why,cost,verify_by,
           done_def,due,source,status,created_at,updated_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,'open',?,?)""",
        (wid, user_id, week_start, item.get("day_target", week_start), item.get("title", ""),
         item.get("why", ""), item.get("cost", ""), item.get("verify", ""),
         item.get("done_def", ""), item.get("due", ""), item.get("source", "system"), ts, ts))
    conn.commit()
    return wid


def set_week_item_status(conn, user_id: str, item_id: str, status: str) -> None:
    if status not in ("open", "done", "rest"):
        raise ValueError("状态只能是 open/done/rest")
    cur = conn.execute("UPDATE week_items SET status=?,updated_at=? WHERE id=? AND user_id=?",
                       (status, now(), item_id, user_id))
    if cur.rowcount != 1:
        raise ValueError("周计划项不存在")
    conn.commit()


def get_week_item(conn, user_id: str, item_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM week_items WHERE id=? AND user_id=?",
                       (item_id, user_id)).fetchone()
    return dict(row) if row else None


def update_week_item(conn, user_id: str, item_id: str, fields: dict) -> None:
    allowed = {"title", "why", "cost", "verify_by", "done_def", "due", "source", "status"}
    sets, vals = [], []
    for k, v in fields.items():
        if k in allowed:
            sets.append(f"{k}=?")
            vals.append(v)
    if not sets:
        return
    sets.append("updated_at=?")
    vals.append(now())
    vals += [item_id, user_id]
    cur = conn.execute(f"UPDATE week_items SET {', '.join(sets)} WHERE id=? AND user_id=?", vals)
    if cur.rowcount != 1:
        raise ValueError("周计划项不存在")
    conn.commit()


# ---------------------------------------------------------------- 用户数据删除

USER_TABLES = (
    "behavior_events", "chat_turns", "daily_tasks", "week_items", "followups",
    "memory_uses", "conversation_summaries", "p_events", "p_commitments", "p_outbox",
    "reviews", "directions", "actions", "plans", "profile_dims", "constraints",
    "constraint_revisions",
    "memory_evidence", "memory_revisions", "memory_items", "events", "settings",
)


def wipe_user(conn, user_id: str) -> dict:
    """删除一个用户的全部数据。保留 users 行，避免主键约束出问题。"""
    counts = {}
    for table in USER_TABLES:
        try:
            if table in ("memory_evidence", "memory_revisions"):
                col = "memory_id"
                ids = [r[0] for r in conn.execute(
                    "SELECT id FROM memory_items WHERE user_id=?", (user_id,))]
                if ids:
                    ph = ",".join("?" for _ in ids)
                    cur = conn.execute(f"DELETE FROM {table} WHERE {col} IN ({ph})", ids)
                else:
                    cur = None
            else:
                cur = conn.execute(f"DELETE FROM {table} WHERE user_id=?", (user_id,))
            counts[table] = cur.rowcount if cur is not None else 0
        except Exception:
            counts[table] = 0
    conn.commit()
    return counts


# ---------------------------------------------------------------- 账号

def create_account(conn, user_id: str, token: str, name: str = "") -> str:
    """新建账号。已存在就报错——用 REPLACE 会把对方的 token、密码、skill 密钥一起清掉。"""
    row = conn.execute("SELECT id FROM users WHERE id=?", (user_id,)).fetchone()
    if not row:
        create_user(conn, user_id)
    exists = conn.execute("SELECT 1 FROM accounts WHERE user_id=?", (user_id,)).fetchone()
    if exists:
        raise ValueError("账号已存在，不能覆盖")
    conn.execute(
        "INSERT INTO accounts(user_id,token,name,active,created_at) VALUES(?,?,?,1,?)",
        (user_id, token, name, now()))
    conn.commit()
    return user_id


def list_accounts(conn) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT user_id,name,active,created_at FROM accounts ORDER BY created_at")]


def set_account_active(conn, user_id: str, active: bool) -> None:
    conn.execute("UPDATE accounts SET active=? WHERE user_id=?", (1 if active else 0, user_id))
    conn.commit()


# ---------------------------------------------------------------- Skill 密钥

def set_skill_token(conn, user_id: str, token: str) -> None:
    row = conn.execute("SELECT id FROM users WHERE id=?", (user_id,)).fetchone()
    if not row:
        create_user(conn, user_id)
    exists = conn.execute("SELECT 1 FROM accounts WHERE user_id=?", (user_id,)).fetchone()
    if not exists:
        # 独立随机 token：绝对不能由 skill_token 推导出来，否则只读凭据能变读写
        import secrets as _secrets
        conn.execute(
            "INSERT INTO accounts(user_id,token,name,active,created_at) VALUES(?,?,?,1,?)",
            (user_id, _secrets.token_urlsafe(28), user_id, now()))
    conn.execute("UPDATE accounts SET skill_token=? WHERE user_id=?", (token, user_id))
    conn.commit()


def get_skill_token(conn, user_id: str) -> str:
    row = conn.execute("SELECT skill_token FROM accounts WHERE user_id=?", (user_id,)).fetchone()
    return (row["skill_token"] or "") if row else ""
