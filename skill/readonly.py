#!/usr/bin/env python3
"""Skill 只读接口：知识卡、画像、记忆。所有连接以 SQLite mode=ro 打开。"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

BASE = Path(__file__).resolve().parents[2]          # artifacts/
KB_DB = BASE / "08-实施" / "kb" / "data" / "kb.sqlite3"
MEM_DB = BASE / "08-实施" / "memory" / "data" / "memory.sqlite3"


class ReadOnlyError(RuntimeError):
    pass


def connect_ro(path: Path) -> sqlite3.Connection:
    if not path.exists():
        raise FileNotFoundError(path)
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
        return conn
    except sqlite3.OperationalError:
        # WAL 模式下只读连接可能拿不到 -shm 文件；退回普通连接并打开 query_only，
        # 从 SQLite 层面禁止写入，仍然保证这一层只能读。
        conn = sqlite3.connect(path, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=1")
        return conn


def _rows(conn, sql, params=()):
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def search_cards(db: Path = KB_DB, *, keyword: str | None = None, card_type: str | None = None,
                 granularity: str | None = None, limit: int = 10) -> list[dict]:
    conn = connect_ro(db)
    where, params = ["c.status='active'"], []
    if keyword:
        where.append("(c.claim LIKE ? OR c.scope LIKE ?)")
        params += [f"%{keyword}%", f"%{keyword}%"]
    if card_type:
        where.append("c.card_type=?")
        params.append(card_type)
    if granularity:
        where.append("c.granularity=?")
        params.append(granularity)
    params.append(limit)
    rows = _rows(conn, f"""SELECT c.id,c.claim_id,c.card_type,c.granularity,c.claim,c.evidence_level,
                                  c.confidence,c.valid_from,c.half_life_days,c.scope,c.boundary
                           FROM knowledge_cards c WHERE {' AND '.join(where)}
                           ORDER BY c.evidence_level, c.confidence DESC LIMIT ?""", params)
    for r in rows:
        r["sources"] = _rows(conn, """SELECT cs.url,cs.quote,cs.tier,s.name FROM card_sources cs
                                      LEFT JOIN sources s ON s.id=cs.source_id WHERE cs.card_id=?""", (r["id"],))
    conn.close()
    return rows


def get_card(card_id: str, db: Path = KB_DB) -> dict | None:
    conn = connect_ro(db)
    row = conn.execute("SELECT * FROM knowledge_cards WHERE id=?", (card_id,)).fetchone()
    if not row:
        conn.close()
        return None
    out = dict(row)
    out["sources"] = _rows(conn, """SELECT cs.url,cs.quote,cs.tier,s.name FROM card_sources cs
                                    LEFT JOIN sources s ON s.id=cs.source_id WHERE cs.card_id=?""", (card_id,))
    conn.close()
    return out


def get_profile(user_id: str, db: Path = MEM_DB) -> dict:
    conn = connect_ro(db)
    out = {
        "user_id": user_id,
        "profile": _rows(conn, "SELECT * FROM profile_dims WHERE user_id=?", (user_id,)),
        "constraints": _rows(conn, "SELECT * FROM constraints WHERE user_id=?", (user_id,)),
    }
    conn.close()
    return out


def get_memories(user_id: str, *, keyword: str | None = None, layer: str | None = None,
                 db: Path = MEM_DB, limit: int = 20) -> list[dict]:
    conn = connect_ro(db)
    where, params = ["m.user_id=?", "m.status='active'"], [user_id]
    if keyword:
        where.append("(m.content LIKE ? OR m.topic LIKE ?)")
        params += [f"%{keyword}%", f"%{keyword}%"]
    if layer:
        where.append("m.layer=?")
        params.append(layer)
    params.append(limit)
    rows = _rows(conn, f"""SELECT m.id,m.layer,m.topic,m.content,m.confidence,m.created_at,m.updated_at
                           FROM memory_items m WHERE {' AND '.join(where)}
                           ORDER BY m.updated_at DESC LIMIT ?""", params)
    conn.close()
    return rows


def profile_summary(user_id: str, db: Path = MEM_DB) -> dict:
    conn = connect_ro(db)
    dims = _rows(conn, "SELECT * FROM profile_dims WHERE user_id=?", (user_id,))
    cons = _rows(conn, "SELECT * FROM constraints WHERE user_id=?", (user_id,))
    mem = _rows(conn, """SELECT layer,COUNT(*) AS n FROM memory_items
                         WHERE user_id=? AND status='active' GROUP BY layer""", (user_id,))
    conn.close()
    return {
        "user_id": user_id,
        "dimensions": len(dims),
        "constraints": len(cons),
        "memories": {r["layer"]: r["n"] for r in mem},
        "one_line": "；".join(f"{r['key']}={r['value']}" for r in cons[:4]) or "约束图未填",
    }


def profile_detail(user_id: str, dimension: str, db: Path = MEM_DB) -> dict:
    conn = connect_ro(db)
    row = conn.execute("SELECT * FROM profile_dims WHERE user_id=? AND dimension=?", (user_id, dimension)).fetchone()
    if not row:
        conn.close()
        return {"user_id": user_id, "dimension": dimension, "status": "insufficient"}
    out = dict(row)
    ids = json.loads(out.get("evidence_json") or "[]")
    if ids:
        marks = ",".join("?" for _ in ids)
        out["evidence"] = _rows(conn, f"""SELECT id,kind,content,occurred_at,source FROM events
                                          WHERE user_id=? AND id IN ({marks}) ORDER BY occurred_at""",
                                [user_id, *ids])
    else:
        out["evidence"] = []
    conn.close()
    return out


def knowledge_lookup(*, keyword: str | None = None, card_type: str | None = None,
                     granularity: str | None = None, limit: int = 10) -> list[dict]:
    return search_cards(keyword=keyword, card_type=card_type, granularity=granularity, limit=limit)


def convention_lookup(scenario: str, limit: int = 10) -> list[dict]:
    return search_cards(keyword=scenario, card_type="约定卡", limit=limit)


def decision_history(user_id: str, *, start: str | None = None, end: str | None = None,
                     db: Path = MEM_DB, limit: int = 20) -> list[dict]:
    conn = connect_ro(db)
    where, params = ["user_id=?", "layer='medium'", "status='active'"], [user_id]
    if start:
        where.append("created_at >= ?")
        params.append(start)
    if end:
        where.append("created_at <= ?")
        params.append(end + "T23:59:59")
    params.append(limit)
    rows = _rows(conn, f"SELECT * FROM memory_items WHERE {' AND '.join(where)} ORDER BY created_at DESC LIMIT ?", params)
    conn.close()
    return rows


def plan_status(user_id: str, db: Path = MEM_DB) -> dict:
    conn = connect_ro(db)
    plans = _rows(conn, "SELECT * FROM plans WHERE user_id=? ORDER BY created_at DESC", (user_id,))
    for p in plans:
        actions = _rows(conn, "SELECT * FROM actions WHERE plan_id=? ORDER BY due_at", (p["id"],))
        p["actions"] = actions
        p["done"] = sum(1 for a in actions if a["status"] == "done")
        p["total"] = len(actions)
        p["completion"] = round(p["done"] / p["total"], 3) if p["total"] else None
    conn.close()
    return {"user_id": user_id, "plans": plans}


def draft_decision(payload: dict) -> dict:
    """六段式草案骨架；不落库、不生成事实。"""
    return {
        "status": "draft",
        "sections": ["结论", "依据", "边界与反例", "待确认三件事", "下一步", "复盘点"],
        "question": payload.get("question", ""),
        "options": payload.get("options", []),
        "constraints": payload.get("constraints", []),
        "evidence_status": "需先查 knowledge_lookup/convention_lookup；无证据则标不足",
        "no_write": True,
    }


def handoff_link(user_id: str, target: str, app_base: str = "app://companion") -> dict:
    from urllib.parse import quote

    return {"handoff_url": f"{app_base}/users/{quote(user_id)}/{quote(target)}", "write": "需应用内授权"}


def write_probe(db: Path) -> None:
    conn = connect_ro(db)
    try:
        conn.execute("DELETE FROM knowledge_cards")
    finally:
        conn.close()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--keyword")
    ap.add_argument("--type", choices=["事实卡", "共识卡", "约定卡", "趋势卡"])
    ap.add_argument("--gran", choices=["L0", "L1", "L2", "L3"])
    ap.add_argument("--card")
    ap.add_argument("--user")
    ap.add_argument("--profile", action="store_true")
    args = ap.parse_args()
    if args.card:
        print(json.dumps(get_card(args.card), ensure_ascii=False, indent=2))
    elif args.user and args.profile:
        print(json.dumps(get_profile(args.user), ensure_ascii=False, indent=2))
    elif args.user:
        print(json.dumps(get_memories(args.user, keyword=args.keyword), ensure_ascii=False, indent=2))
    else:
        print(json.dumps(search_cards(keyword=args.keyword, card_type=args.type, granularity=args.gran), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
