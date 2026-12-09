#!/usr/bin/env python3
"""阶段二：记忆检索、短期归档、月度对账。"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

KB = Path(__file__).resolve().parent
DEFAULT_DB = KB / "data" / "memory.sqlite3"

import sys
sys.path.insert(0, str(KB))
import store  # noqa: E402


def search(conn: sqlite3.Connection, user_id: str, *, keyword: str | None = None,
           layer: str | None = None, include_proposed: bool = False, limit: int = 20) -> list[dict]:
    where = ["m.user_id=?", "m.status IN ('active','proposed')" if include_proposed else "m.status='active'"]
    params: list = [user_id]
    if keyword:
        where.append("(m.content LIKE ? OR m.topic LIKE ?)")
        params += [f"%{keyword}%", f"%{keyword}%"]
    if layer:
        where.append("m.layer=?")
        params.append(layer)
    params.append(limit)
    rows = conn.execute(
        f"""SELECT m.*, (SELECT COUNT(*) FROM memory_evidence e WHERE e.memory_id=m.id) AS evidence_count
            FROM memory_items m WHERE {' AND '.join(where)}
            ORDER BY m.updated_at DESC LIMIT ?""",
        params,
    ).fetchall()
    return [dict(r) for r in rows]


def archive_expired_short(conn: sqlite3.Connection, user_id: str, days: int = 14) -> int:
    cur = conn.execute(
        """UPDATE memory_items SET status='archived', updated_at=?
           WHERE user_id=? AND layer='short' AND status='active'
             AND datetime(updated_at) < datetime('now', ?)""",
        (store.now(), user_id, f"-{int(days)} days"),
    )
    conn.commit()
    return cur.rowcount


def reconciliation(conn: sqlite3.Connection, user_id: str) -> dict:
    profile = [dict(r) for r in conn.execute("SELECT * FROM profile_dims WHERE user_id=?", (user_id,))]
    constraints = [dict(r) for r in conn.execute("SELECT * FROM constraints WHERE user_id=?", (user_id,))]
    memories = search(conn, user_id, include_proposed=True)
    pending = [m for m in memories if m["status"] == "proposed"]
    no_counter = [p["dimension"] for p in profile if json.loads(p["counter_json"] or "[]") == []]
    return {
        "user_id": user_id,
        "profile": profile,
        "constraints": constraints,
        "memories": memories,
        "pending_confirm": [{"id": m["id"], "topic": m["topic"], "content": m["content"]} for m in pending],
        "profile_without_counter": no_counter,
        "prompt": "逐条确认、纠正或删除；纠正会生成新版本，删除会真删。",
    }


def apply_action(conn, user_id: str, memory_id: str, action: str, *, new_content: str | None = None,
                 reason: str = "月度对账") -> dict:
    if action == "confirm":
        store.confirm_memory(conn, user_id, memory_id)
        return {"memory_id": memory_id, "action": "confirm", "status": "active"}
    if action == "correct":
        if not new_content:
            raise ValueError("correct 需要 new_content")
        n = store.revise_memory(conn, user_id, memory_id, new_content, reason, changed_by=user_id)
        return {"memory_id": memory_id, "action": "correct", "revision": n}
    if action == "delete":
        store.delete_memory(conn, memory_id, user_id, reason)
        return {"memory_id": memory_id, "action": "delete", "status": "deleted"}
    raise ValueError("action 只能是 confirm/correct/delete")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=Path, default=DEFAULT_DB)
    ap.add_argument("--user", required=True)
    ap.add_argument("--search")
    ap.add_argument("--layer", choices=["short", "medium", "long"])
    ap.add_argument("--archive-short", type=int, metavar="DAYS")
    ap.add_argument("--reconcile", action="store_true")
    args = ap.parse_args()
    conn = store.init_db(args.db)
    if args.archive_short:
        print(json.dumps({"archived": archive_expired_short(conn, args.user, args.archive_short)}, ensure_ascii=False))
    elif args.reconcile:
        print(json.dumps(reconciliation(conn, args.user), ensure_ascii=False, indent=2))
    else:
        print(json.dumps(search(conn, args.user, keyword=args.search, layer=args.layer), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
