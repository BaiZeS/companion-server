#!/usr/bin/env python3
"""模型调用的每日配额：防止对话把账单跑飞。

按天计数，跨天自动归零。超出配额不再调模型，退回规则或模板，功能不中断。
"""
from __future__ import annotations

import os
from datetime import date

DAILY_LLM = int(os.getenv("DAILY_LLM_CALLS", "300"))
DAILY_DECISION = int(os.getenv("DAILY_DECISION_CALLS", "600"))

LIMITS = {"llm": DAILY_LLM, "decision": DAILY_DECISION}


def ensure_table(conn) -> None:
    conn.execute(
        """CREATE TABLE IF NOT EXISTS usage_counters (
            user_id TEXT NOT NULL,
            day     TEXT NOT NULL,
            kind    TEXT NOT NULL,
            n       INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (user_id, day, kind)
        )"""
    )
    conn.commit()


def today() -> str:
    return date.today().isoformat()


def used(conn, user_id: str, kind: str) -> int:
    ensure_table(conn)
    row = conn.execute(
        "SELECT n FROM usage_counters WHERE user_id=? AND day=? AND kind=?",
        (user_id, today(), kind)).fetchone()
    return int(row[0]) if row else 0


def remaining(conn, user_id: str, kind: str) -> int:
    return max(0, LIMITS.get(kind, 0) - used(conn, user_id, kind))


def allowed(conn, user_id: str, kind: str) -> bool:
    return remaining(conn, user_id, kind) > 0


def consume(conn, user_id: str, kind: str) -> int:
    ensure_table(conn)
    conn.execute(
        """INSERT INTO usage_counters(user_id,day,kind,n) VALUES(?,?,?,1)
           ON CONFLICT(user_id,day,kind) DO UPDATE SET n=n+1""",
        (user_id, today(), kind))
    conn.commit()
    return used(conn, user_id, kind)


def snapshot(conn, user_id: str) -> dict:
    return {k: {"used": used(conn, user_id, k), "limit": v,
                "remaining": remaining(conn, user_id, k)}
            for k, v in LIMITS.items()}
