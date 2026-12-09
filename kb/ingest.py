#!/usr/bin/env python3
"""W2: 最小采集 worker：URL 判重、正文入库、回执、预算熔断。

真实抓取可注入 fetcher；测试用假 fetcher，不联网。
"""
from __future__ import annotations

import argparse
import hashlib
import sqlite3
from datetime import date
from pathlib import Path
from typing import Callable
from urllib.parse import urldefrag

KB = Path(__file__).resolve().parent
DEFAULT_DB = KB / "data" / "kb.sqlite3"


class BudgetExceeded(RuntimeError):
    pass


def canonical(url: str) -> str:
    return urldefrag(url.strip())[0]


def init_db(db: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db)
    conn.executescript((KB / "schema.sql").read_text(encoding="utf-8"))
    return conn


def spent_today(conn: sqlite3.Connection) -> int:
    row = conn.execute(
        "SELECT COALESCE(SUM(cost_cents),0) FROM fetch_receipts WHERE date(fetched_at)=date('now') AND status='ok'"
    ).fetchone()
    return int(row[0])


def ingest(
    conn: sqlite3.Connection,
    url: str,
    fetcher: Callable[[str], str],
    *,
    cost_cents: int = 0,
    budget_cents: int = 100,
) -> dict:
    """抓取一次；同一 URL 只入库一次，重复调用直接返回缓存。"""
    url = canonical(url)
    cached = conn.execute("SELECT id, content_hash FROM documents WHERE url=?", (url,)).fetchone()
    if cached:
        return {"url": url, "cached": True, "document_id": cached[0], "hash": cached[1], "cost_cents": 0}

    used = spent_today(conn)
    if used + cost_cents > budget_cents:
        raise BudgetExceeded(f"daily budget exceeded: used={used}, cost={cost_cents}, budget={budget_cents}")

    try:
        body = fetcher(url)
    except Exception as exc:
        conn.execute(
            "INSERT INTO fetch_receipts(url,fetched_at,cost_cents,status,note) VALUES(?,?,?,?,?)",
            (url, date.today().isoformat(), 0, "error", str(exc)[:200]),
        )
        conn.commit()
        raise

    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    cur = conn.execute(
        "INSERT INTO documents(url,fetched_at,content_hash,body) VALUES(?,?,?,?)",
        (url, date.today().isoformat(), digest, body),
    )
    conn.execute(
        "INSERT INTO fetch_receipts(url,fetched_at,cost_cents,status,note) VALUES(?,?,?,?,?)",
        (url, date.today().isoformat(), cost_cents, "ok", f"document_id={cur.lastrowid}"),
    )
    conn.commit()
    return {"url": url, "cached": False, "document_id": cur.lastrowid, "hash": digest, "cost_cents": cost_cents}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=Path, default=DEFAULT_DB)
    ap.add_argument("--url", required=True)
    ap.add_argument("--budget-cents", type=int, default=100)
    args = ap.parse_args()
    conn = init_db(args.db)

    def fetcher(url: str) -> str:
        import requests

        r = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        return r.text

    print(ingest(conn, args.url, fetcher, budget_cents=args.budget_cents))


if __name__ == "__main__":
    main()