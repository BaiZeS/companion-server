#!/usr/bin/env python3
"""W5: 按卡类型/粒度/关键词检索；过期卡降权；冲突卡并置。"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

KB = Path(__file__).resolve().parent
DEFAULT_DB = KB / "data" / "kb.sqlite3"


def expired_sql(alias: str = "c") -> str:
    return f"date({alias}.valid_from, '+' || {alias}.half_life_days || ' days') < date('now')"


def rows_to_dicts(rows, conn: sqlite3.Connection) -> list[dict]:
    out = []
    for row in rows:
        card = dict(row)
        srcs = conn.execute(
            "SELECT cs.source_id,cs.quote,cs.url,cs.tier,s.name AS source_name FROM card_sources cs LEFT JOIN sources s ON s.id=cs.source_id WHERE cs.card_id=?", (card["id"],)
        ).fetchall()
        card["sources"] = [dict(s) for s in srcs]
        card["expired"] = bool(card.pop("is_expired", 0))
        out.append(card)
    return out


def search(conn, *, card_type=None, granularity=None, keyword=None, status=None,
           include_expired=False, limit=50) -> list[dict]:
    where, params = [], []
    if card_type:
        where.append("c.card_type=?")
        params.append(card_type)
    if granularity:
        where.append("c.granularity=?")
        params.append(granularity)
    if keyword:
        where.append("(c.claim LIKE ? OR c.scope LIKE ?)")
        params += [f"%{keyword}%", f"%{keyword}%"]
    if status:
        where.append("c.status=?")
        params.append(status)
    if not include_expired:
        where.append(f"NOT ({expired_sql('c')})")
    sql = f"""SELECT c.*, {expired_sql('c')} AS is_expired
              FROM knowledge_cards c
              {'WHERE ' + ' AND '.join(where) if where else ''}
              ORDER BY CASE c.evidence_level WHEN 'E1' THEN 1 WHEN 'E2' THEN 2 WHEN 'E3' THEN 3 WHEN 'E4' THEN 4 ELSE 5 END,
                       c.confidence DESC
              LIMIT ?"""
    params.append(limit)
    return rows_to_dicts(conn.execute(sql, params).fetchall(), conn)


def stats(conn) -> dict:
    def one(sql):
        return conn.execute(sql).fetchone()[0]
    return {
        "cards": one("SELECT COUNT(*) FROM knowledge_cards"),
        "active": one("SELECT COUNT(*) FROM knowledge_cards WHERE status='active'"),
        "needs_review": one("SELECT COUNT(*) FROM knowledge_cards WHERE status='needs_review'"),
        "expired": one(f"SELECT COUNT(*) FROM knowledge_cards c WHERE {expired_sql('c')}"),
        "by_type": dict(conn.execute("SELECT card_type, COUNT(*) FROM knowledge_cards GROUP BY card_type").fetchall()),
        "by_gran": dict(conn.execute("SELECT granularity, COUNT(*) FROM knowledge_cards GROUP BY granularity").fetchall()),
        "by_level": dict(conn.execute("SELECT evidence_level, COUNT(*) FROM knowledge_cards GROUP BY evidence_level").fetchall()),
        "sources": one("SELECT COUNT(*) FROM sources"),
        "conflicts": one("SELECT COUNT(*) FROM card_conflicts"),
    }


def conflicts(conn) -> list[dict]:
    rows = conn.execute(
        """SELECT x.id,x.conflict_note,x.verification,
                  a.id AS card_a,a.claim AS claim_a,
                  b.id AS card_b,b.claim AS claim_b
           FROM card_conflicts x
           JOIN knowledge_cards a ON a.id=x.card_id
           JOIN knowledge_cards b ON b.id=x.rival_card_id"""
    ).fetchall()
    return [dict(r) for r in rows]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=Path, default=DEFAULT_DB)
    ap.add_argument("--type", choices=["事实卡", "共识卡", "约定卡", "趋势卡"])
    ap.add_argument("--gran", choices=["L0", "L1", "L2", "L3"])
    ap.add_argument("--keyword")
    ap.add_argument("--status", choices=["active", "needs_review", "expired"])
    ap.add_argument("--include-expired", action="store_true")
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--stats", action="store_true")
    ap.add_argument("--conflicts", action="store_true")
    args = ap.parse_args()
    conn = sqlite3.connect(args.db)
    conn.row_factory = sqlite3.Row

    if args.stats:
        print(json.dumps(stats(conn), ensure_ascii=False, indent=2))
        return
    if args.conflicts:
        print(json.dumps(conflicts(conn), ensure_ascii=False, indent=2))
        return
    result = search(conn, card_type=args.type, granularity=args.gran, keyword=args.keyword,
                    status=args.status, include_expired=args.include_expired, limit=args.limit)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()