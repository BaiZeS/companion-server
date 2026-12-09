#!/usr/bin/env python3
"""今天这件事：按处境从任务簿里取候选，用户可挑可自己写，截止日由系统给。

依据：Ariely & Wertenbroch 2002 发现自设截止日期不如外部均匀设定；
Gollwitzer & Brandstätter 1997 发现"何时/何地/做什么"只对困难任务有增益。
所以这里只给 7 天内的具体动作，不写"努力提升"这类空目标。

组装逻辑在 taskbook.py；本文件只负责取数、加截止日、处理用户自选。
"""
from __future__ import annotations

from datetime import date, timedelta

import facts
import taskbook

COST_MIN = {"投5份": (180, 300), "算支出": (20, 40), "查条件": (40, 90),
            "问从业者": (20, 40), "改简历": (60, 120), "查岗位": (30, 60)}


def _due(days: int = 7) -> str:
    return (date.today() + timedelta(days=days)).isoformat()


def candidates(conn, user_id: str, evidence=None) -> list[dict]:
    """按现实条件挑出 4 条可今天做的动作；第一条是建议。"""
    f = taskbook.load_facts(conn, user_id)
    out = taskbook.compose(f, limit=4, evidence=evidence)
    due = _due(7)
    for item in out:
        item.setdefault("due", due)
    return out


def pick(conn, user_id: str, task_id: str = "", own_text: str = "") -> dict:
    """用户选一条，或自己写一条。截止日一律由系统给。"""
    if own_text.strip():
        return {
            "id": "own",
            "title": own_text.strip()[:80],
            "why": "这是你自己定的。截止日我替你定在 7 天后，不是不信任你，是自设的期限往往比外部给的松。",
            "cost": "你估的时间", "verify": "你自己",
            "done_def": "做完回来说一声结果",
            "due": _due(7),
            "source": "own",
        }
    for c in candidates(conn, user_id):
        if c["id"] == task_id:
            c["source"] = "system"
            return c
    raise ValueError("任务不存在")
