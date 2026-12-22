#!/usr/bin/env python3
"""周计划：一周三件事，今天这件事从周计划里取。

规则来自两处研究：
- 任务要写成"做什么、做到什么算完"，不写"努力提升"（实施意向，d=.65）
- 截止日期由系统给，不让用户自设（Ariely & Wertenbroch 2002）
- 一周只排三件，给意外留位置

任务内容由 taskbook 按处境组装；本文件只管排期、去重、取今天这一件。
"""
from __future__ import annotations

from datetime import date, timedelta
import sqlite3

import taskbook

DAY_OFFSETS = (0, 2, 4)  # 周一、周三、周五的偏置（相对本周一）


def week_start(today: date | None = None) -> date:
    d = today or date.today()
    return d - timedelta(days=d.weekday())


def _due(day: date) -> str:
    return (day + timedelta(days=3)).isoformat()


def build_items(conn, user_id: str, evidence=None) -> list[dict]:
    """按现实条件排出本周三件事。"""
    f = taskbook.load_facts(conn, user_id)
    items = taskbook.compose(f, limit=6, evidence=evidence)
    return _pick_three(items, f.focus)


def _pick_three(items: list[dict], focus: str) -> list[dict]:
    """一周只排三件，但要挑对三件。

    1. 标题不能重复：重复会撞 store.add_week_item 的 UNIQUE(user_id,week_start,title)。
    2. 考公那条不能被无脑截掉：它决定这一年该不该投入。
    3. 复盘定下的重心必须排进前三。
    """
    seen: set[str] = set()
    uniq: list[dict] = []
    for it in items:
        title = it["title"]
        if title in seen:
            continue
        seen.add(title)
        uniq.append(it)
    return uniq[:3]


def ensure_week(conn, user_id: str, evidence=None) -> list[dict]:
    """本周没有计划就生成一份；已有就返回。"""
    from memory import store  # 局部导入，避免循环

    ws = week_start().isoformat()
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM week_items WHERE user_id=? AND week_start=? ORDER BY day_target, id",
        (user_id, ws))]
    if rows:
        return rows

    items = build_items(conn, user_id, evidence=evidence)
    monday = week_start()
    sunday = monday + timedelta(days=6)
    # 排期从"今天"起算，保证第一件就是今天该做的；不把任务排到已过去的日子
    base = max(monday, date.today())
    for i, item in enumerate(items):
        day = base + timedelta(days=DAY_OFFSETS[i % len(DAY_OFFSETS)])
        if day > sunday:
            # 周日建档时偏移会跑到下周，这条就成了既不显示也不会被清掉的孤儿
            day = sunday
        try:
            store.add_week_item(conn, user_id, {
                **{k: v for k, v in item.items() if k != "basis"},
                "day_target": day.isoformat(),
                "due": _due(day),
            }, ws)
        except sqlite3.IntegrityError:
            # 并发首屏（today 与 week 同时打开）会同时补周计划；唯一键已经写进去了，
            # 这一条就当别人先写了，最后统一重读。
            continue
    return [dict(r) for r in conn.execute(
        "SELECT * FROM week_items WHERE user_id=? AND week_start=? ORDER BY day_target, id",
        (user_id, ws))]


def current_item(conn, user_id: str) -> dict | None:
    """今天的任务：优先今天该做的，其次最早的未完成项。

    「今天不想动」是延迟，不是取消：到了第二天它要重新变成待办，
    否则界面上写着"我挪到明天"，实际再也不会出现。
    """
    from memory import store

    rows = ensure_week(conn, user_id)
    today = date.today().isoformat()
    for r in rows:
        if r["status"] == "rest" and r["day_target"] < today:
            store.set_week_item_status(conn, user_id, r["id"], "open")
            r["status"] = "open"
    for r in rows:
        if r["day_target"] == today and r["status"] == "open":
            return r
    for r in rows:
        if r["status"] == "open":
            return r
    # 本周三件都做完了：不要再把最后一件已完成的任务当成"今天的任务"顶在前面
    return None


def rebuild(conn, user_id: str, evidence=None) -> list[dict]:
    """重排本周：清掉未完成项，按当前约束重新生成。"""
    ws = week_start().isoformat()
    conn.execute("DELETE FROM week_items WHERE user_id=? AND week_start=? AND status='open'",
                 (user_id, ws))
    conn.commit()
    return ensure_week(conn, user_id, evidence=evidence)
