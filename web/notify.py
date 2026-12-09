#!/usr/bin/env python3
"""提醒：把"该做什么"算出来，并可选地推送到外部。

应用内靠「今天」顶部的提醒条；关掉网页也想被提醒，就配 REMINDER_WEBHOOK_URL，
后台每小时检查一次，一天最多推一条。
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.request
from datetime import date, datetime, timezone

WEBHOOK_URL = os.getenv("REMINDER_WEBHOOK_URL", "").strip()
WEBHOOK_TIMEOUT = int(os.getenv("REMINDER_TIMEOUT_SECONDS", "8"))
CHECK_INTERVAL = max(60, int(os.getenv("REMINDER_CHECK_SECONDS", "3600")))

_last_push: dict[str, str] = {}
_lock = threading.Lock()


def _now() -> datetime:
    return datetime.now(timezone.utc).astimezone()


def _parse_ts(ts: str) -> datetime:
    """解析时间戳；没有时区的按本地时区补上，避免和 _now() 比较时报错。"""
    t = (ts or "").replace(" ", "T").replace("Z", "+00:00")
    dt = datetime.fromisoformat(t)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc).astimezone()
    return dt


def due_reminders(conn, user_id: str) -> list[dict]:
    """算出此刻值得提醒的事。按优先级排序，只取最要紧的一条。"""
    from datetime import datetime as _dt

    import review as review_mod
    import week as week_mod

    out: list[dict] = []

    # 1. 复盘到期
    try:
        for r in review_mod.pending(conn, user_id):
            meta = review_mod.KINDS.get(r["kind"], {})
            out.append({
                "kind": f"review_{r['kind']}",
                "title": f"{meta.get('label', '复盘')}该做了",
                "body": meta.get("intro", ""),
                "due": r["due_at"],
                "priority": 90,
            })
    except Exception:
        pass

    # 2. 今天还有没做的事，且今天还没动过
    try:
        item = week_mod.current_item(conn, user_id)
        if item and item["status"] == "open":
            row = conn.execute(
                "SELECT COUNT(*) FROM week_items WHERE user_id=? AND status='done'", (user_id,)).fetchone()
            out.append({
                "kind": "task_open",
                "title": "今天这件事还没动",
                "body": item["title"],
                "due": item["due"],
                "priority": 50 if row[0] else 70,
            })
    except Exception:
        pass

    # 3. 三天没来说话
    try:
        row = conn.execute(
            "SELECT MAX(created_at) FROM chat_turns WHERE user_id=?", (user_id,)).fetchone()
        last = row[0] if row else None
        if last:
            gap = (_now() - _parse_ts(last)).days
            if gap >= 3:
                out.append({
                    "kind": "quiet",
                    "title": "好几天没聊了",
                    "body": f"上次说话是 {gap} 天前。今天想说什么都行。",
                    "due": date.today().isoformat(),
                    "priority": 40,
                })
    except Exception:
        pass

    out.sort(key=lambda x: -x["priority"])
    return out


def push(conn, user_id: str) -> dict:
    """推一条到 webhook。同一天同一条不重复推。"""
    if not WEBHOOK_URL:
        return {"pushed": False, "reason": "未配置 webhook"}
    items = due_reminders(conn, user_id)
    if not items:
        return {"pushed": False, "reason": "没有要提醒的"}
    top = items[0]
    key = f"{user_id}:{top['kind']}:{date.today().isoformat()}"
    with _lock:
        if _last_push.get(user_id) == key:
            return {"pushed": False, "reason": "今天已经推过"}
        _last_push[user_id] = key
    payload = json.dumps({"user_id": user_id, **top}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        WEBHOOK_URL, data=payload, method="POST",
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=WEBHOOK_TIMEOUT) as resp:
            return {"pushed": True, "status": resp.status, "item": top}
    except Exception as exc:
        with _lock:
            _last_push.pop(user_id, None)
        return {"pushed": False, "reason": str(exc)[:120]}


def run_forever(conn_factory, user_ids) -> None:
    """后台线程：定期检查并推送。没有配置就不启动。"""
    if not WEBHOOK_URL:
        return
    while True:
        try:
            for uid in user_ids():
                conn = None
                try:
                    conn = conn_factory()
                    push(conn, uid)
                except Exception as exc:
                    print(f"reminder failed for {uid}: {exc}", flush=True)
                finally:
                    if conn is not None:
                        try:
                            conn.close()
                        except Exception:
                            pass
        except Exception as exc:
            # 整轮失败也不能让线程死掉，否则提醒永久失效
            print(f"reminder round failed: {exc}", flush=True)
        time.sleep(CHECK_INTERVAL)


def start(conn_factory, user_ids) -> bool:
    if not WEBHOOK_URL:
        return False
    t = threading.Thread(target=run_forever, args=(conn_factory, user_ids),
                         daemon=True, name="reminder")
    t.start()
    return True
