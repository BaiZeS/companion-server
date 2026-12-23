#!/usr/bin/env python3
"""按缺口追问：只在关键信息缺、且时机合适时问一句。

三条原则（来自用户要求与前期研究）：
1. 从对话和记忆里自动总结，不靠用户重新填表。
2. 只问核心缺口——缺了会直接影响方向判断的那几项占住了才问。
3. 不生硬：先用一句接住对方刚说的话，再把问题挂在那个具体词上；
   对方情绪高、刚被问过、刚拒绝过，就不问。
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import decision as decision_mod

# 关键缺口：缺了会影响方向判断的那几项，按重要性排序
GAP_TOPICS = [
    {
        "id": "offers", "constraint": "offers", "label": "手上的 offer",
        "weight": 100,
        "why": "有没有 offer 决定是先选择还是先获取",
        "buckets": {"none": "手上没有任何 offer", "one": "只有 1 个 offer",
                    "two": "有 2 个 offer", "three": "有 3 个及以上 offer"},
        "bucket_labels": {"none": "0 个", "one": "1 个", "two": "2 个", "three": "3 个及以上"},
        "templates": [
            "顺便问一句，你手上现在有 offer 吗？一个都没有也算一种情况。",
            "对了，offer 这块你现在是什么状况？",
        ],
    },
    {
        "id": "exam", "constraint": "exam_track", "label": "考公的态度",
        "weight": 90,
        "why": "考公要不要占时间窗，全看这条",
        "buckets": {"no": "不考虑考公", "think": "在考虑，但还没开始",
                    "doing": "已经在备考", "tried": "考过但没上岸"},
        "bucket_labels": {"no": "不考虑", "think": "在考虑", "doing": "认真备考", "tried": "考过未上岸"},
        "templates": [
            "考公这条线你现在还想走吗？想走和随便看看，安排差很多。",
            "顺带确认一下，考公你还在考虑吗？",
        ],
    },
    {
        "id": "focus", "memory_topic": "当前核心问题", "label": "现在最想解决的事",
        "weight": 85,
        "why": "没有这一句，后面给的建议容易答非所问",
        "templates": [
            "如果只能用一句话说，你现在最想解决的是哪件事？",
            "我还没听你说过，眼下最卡的是哪一步？",
        ],
    },
    {
        "id": "major", "constraint": "major", "label": "专业方向",
        "weight": 60,
        "why": "专业影响可投岗位和考证路径",
        "templates": [
            "{anchor}——顺口问一句，你是什么专业的？",
            "说到这个，你学的是什么方向？",
        ],
    },
    {
        "id": "speed", "dimension": "style", "label": "做决定的速度",
        "weight": 55,
        "why": "决定快慢影响该给几个选项、要不要设截止",
        "templates": [
            "你平时做这种决定，是当天就能定，还是会拖上一阵？",
            "像这种选择，你一般想多久能定下来？",
        ],
    },
    {
        "id": "influence", "dimension": "social", "label": "家里和旁人的影响",
        "weight": 50,
        "why": "影响建议该不该考虑家庭意见",
        "templates": [
            "家里对这件事的意见，对你影响大吗？",
            "这件事上，家里的话你一般听几分？",
        ],
    },
    {
        "id": "regret", "dimension": "risk", "label": "更怕哪种后悔",
        "weight": 45,
        "why": "怕错过和怕做错，给的动作不一样",
        "templates": [
            "你更怕哪种？错过一个机会，还是选错一个。",
            "回头看的话，你更受不了哪种结果：错过，还是选错？",
        ],
    },
]

# 情绪浓度高的句子，先接住再说，不问
EMOTION_MARKERS = ["崩溃", "撑不住", "难受", "想哭", "焦虑", "害怕", "绝望", "没意义", "不想活"]

# 用户明确表示不想说的信号
REFUSAL_MARKERS = ["不想说", "别问", "不想聊", "跳过", "以后再说"]

ANCHORS = ["投简历", "投递", "面试", "考公", "家里", "offer", "辞职", "换工作", "考研"]


def _now() -> datetime:
    return datetime.now(timezone.utc).astimezone()


def ensure_table(conn) -> None:
    conn.execute(
        """CREATE TABLE IF NOT EXISTS followups (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            topic TEXT NOT NULL,
            question TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'asked',
            answer TEXT NOT NULL DEFAULT '',
            missed INTEGER NOT NULL DEFAULT 0,
            asked_at TEXT NOT NULL,
            answered_at TEXT NOT NULL DEFAULT ''
        )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_followups_user ON followups(user_id, asked_at)")
    conn.commit()


def summarize(conn, user_id: str) -> dict:
    """从记忆、约束、最近对话里总结当前理解，用于挑缺口和找锚点。"""
    cons = {r["key"]: r["value"] for r in conn.execute(
        "SELECT key,value FROM constraints WHERE user_id=?", (user_id,))}
    mems = [dict(r) for r in conn.execute(
        "SELECT topic,content FROM memory_items WHERE user_id=? AND status='active'",
        (user_id,))]
    turns = [dict(r) for r in conn.execute(
        "SELECT role,content FROM chat_turns WHERE user_id=? ORDER BY id DESC LIMIT 12",
        (user_id,))]
    turns.reverse()

    focus = ""
    for m in mems:
        if m["topic"] == "当前核心问题":
            focus = m["content"]
    themes = []
    for t in turns:
        if t["role"] != "user":
            continue
        for a in ANCHORS:
            if a in t["content"] and a not in themes:
                themes.append(a)
    return {"constraints": cons, "memories": mems, "turns": turns,
            "focus": focus, "themes": themes}


def _asked_recently(conn, user_id: str, topic: str, days: int = 3) -> bool:
    since = (_now() - timedelta(days=days)).isoformat(timespec="seconds")
    row = conn.execute(
        "SELECT COUNT(*) FROM followups WHERE user_id=? AND topic=? AND asked_at>=?",
        (user_id, topic, since)).fetchone()
    return row[0] > 0


# 看起来像在回答"最想解决什么"的句子
FOCUS_MARKERS = ["最想解决", "最想", "纠结", "该不该", "怎么办", "到底", "要不要", "拿不定", "卡在"]
# 说的是别人（我妈想、家里要），不是自己的诉求
THIRD_PARTY = ["我妈", "我爸", "家里想", "家里要", "他们想", "他们觉得", "男朋友", "女朋友"]
# 明显是在延续上一个话题，不是回答新问题
CONTINUATION = ["又", "还是没", "依旧", "还是一样", "还是没消息", "今天也"]


def _context(conn, user_id: str) -> str:
    """给决策模型的背景：最近的对话 + 已知约束，一句话拼接。"""
    summary = summarize(conn, user_id)
    facts = "；".join(f"{k}={v}" for k, v in list(summary["constraints"].items())[:8])
    turns = [t["content"][:40] for t in summary["turns"][-4:] if t["role"] == "user"]
    return f"已知：{facts or '暂无'}。用户最近说过：{'／'.join(turns) or '无'}"


def _model_verdict(topic: dict, text: str, question: str, ctx: str = ""):
    if not decision_mod.configured() or not question:
        return None
    try:
        return decision_mod.is_answer(ctx, question, text)
    except Exception:
        return None


def _model_bucket(topic: dict, text: str, question: str, ctx: str = "") -> str | None:
    buckets = topic.get("buckets")
    if not buckets or not decision_mod.configured():
        return None
    try:
        code = decision_mod.pick_bucket(ctx, question, text, buckets)
    except Exception:
        return None
    if not code:
        return None
    labels = topic.get("bucket_labels") or {}
    return labels.get(code) or code


def _looks_like_answer(topic: dict, text: str, pending_question: str) -> bool:
    """这句话像不像在回答刚才那个问题。不像就别记，免得把无关内容写进档案。"""
    t = (text or "").strip()
    if len(t) < 6:
        return False
    if any(c in t for c in CONTINUATION):
        return False
    if any(t in (p or "") for p in ()):  # 占位，保持结构清晰
        return False
    tid = topic["id"]
    # 这句话明显是在说自己的诉求，就不该当成别的题的回答
    if tid != "focus" and any(k in t for k in FOCUS_MARKERS):
        return False
    if tid == "focus":
        if any(k in t for k in THIRD_PARTY):
            return False
        if any(k in t for k in FOCUS_MARKERS):
            return True
        # 计划/行动句不是“最想解决的事”。“我明天去投三家简历”不能写成当前核心问题。
        soft = ("问题", "卡", "难", "不知道", "迷茫", "纠结", "焦虑", "压力",
                "方向", "选择", "发愁", "担心", "拿不定", "最想", "该不该", "要不要")
        return any(k in t for k in soft) and not any(k in t for k in ("明天要", "今天要", "这周要", "下周要"))
    if tid in ("offers", "exam"):
        kws = ["offer", "0", "一个", "没有", "有", "在考", "备考", "不考虑", "考公", "没考"]
        return any(k in t for k in kws)
    if tid in ("major", "speed", "influence", "regret"):
        return len(t) <= 40
    return True


PENDING_TTL_HOURS = 24   # 超过一天没答，这条追问就作废，不能一直悬着


def _pending(conn, user_id: str) -> dict | None:
    """只认 24 小时内问的。老问题会被标 expired，免得几天后一句话被当成那题的答案。"""
    row = conn.execute(
        "SELECT id,topic,question,asked_at FROM followups WHERE user_id=? AND status='asked' ORDER BY id DESC LIMIT 1",
        (user_id,)).fetchone()
    if not row:
        return None
    try:
        asked = datetime.fromisoformat(str(row["asked_at"]))
    except Exception:
        return dict(row)
    if asked.tzinfo is None:
        asked = asked.replace(tzinfo=timezone.utc)
    age = (datetime.now(timezone.utc) - asked).total_seconds()
    if age > PENDING_TTL_HOURS * 3600:
        conn.execute("UPDATE followups SET status='expired' WHERE id=?", (row["id"],))
        conn.commit()
        return None
    return dict(row)


# 这些值等于没填
_PLACEHOLDER = {"", "未填", "专业", "学历", "状态", "城市", "家庭", "地域", "应届", "考公", "offer"}


def has_pending(conn, user_id: str) -> bool:
    ensure_table(conn)
    return _pending(conn, user_id) is not None


def _missing(conn, user_id: str, summary: dict) -> list[dict]:
    cons = summary["constraints"]
    missing = []
    for t in GAP_TOPICS:
        if "constraint" in t:
            val = cons.get(t["constraint"], "")
            if not val or val.strip() in _PLACEHOLDER:
                missing.append(t)
        elif "memory_topic" in t:
            if not summary["focus"]:
                missing.append(t)
        elif "dimension" in t:
            row = conn.execute(
                "SELECT COUNT(*) FROM profile_dims WHERE user_id=? AND dimension=?",
                (user_id, t["dimension"])).fetchone()
            # 建档时给了默认区间，标记为低置信：来源里没有对应答案
            if row[0] == 0:
                missing.append(t)
    missing.sort(key=lambda x: -x["weight"])
    return missing


def _anchor_from(message: str, summary: dict) -> str:
    for a in ANCHORS:
        if a in (message or ""):
            return a
    return summary["themes"][-1] if summary["themes"] else ""


def should_ask(conn, user_id: str, message: str) -> dict | None:
    """判断现在该不该问，问什么。返回 None 表示不问。"""
    ensure_table(conn)
    if _pending(conn, user_id):
        return None  # 上一个还没答，不叠加
    if any(k in (message or "") for k in REFUSAL_MARKERS):
        return None
    if any(k in (message or "") for k in EMOTION_MARKERS):
        return None  # 先接情绪，不安插问题
    if len((message or "").strip()) < 4:
        return None

    # 连着问了三次都没人答，就先闭嘴，别追着不放
    recent = [dict(r) for r in conn.execute(
        "SELECT status FROM followups WHERE user_id=? ORDER BY id DESC LIMIT 3", (user_id,))]
    if len(recent) >= 3 and all(r["status"] != "answered" for r in recent):
        return None

    summary = summarize(conn, user_id)
    missing = [t for t in _missing(conn, user_id, summary) if not _asked_recently(conn, user_id, t["id"])]
    if not missing:
        return None

    topic = missing[0]
    anchor = _anchor_from(message, summary)
    tpl = topic["templates"][0]
    if "{anchor}" in tpl:
        if not anchor:
            tpl = topic["templates"][1] if len(topic["templates"]) > 1 else tpl.replace("{anchor}——", "")
        else:
            tpl = tpl.format(anchor=anchor)
    return {"topic": topic["id"], "label": topic["label"], "question": tpl, "weight": topic["weight"]}


def ask(conn, user_id: str, message: str) -> dict | None:
    """该问就问，记下来，返回给前端。"""
    picked = should_ask(conn, user_id, message)
    if not picked:
        return None
    cur = conn.execute(
        "INSERT INTO followups(user_id,topic,question,status,asked_at) VALUES(?,?,?,'asked',?)",
        (user_id, picked["topic"], picked["question"], _now().isoformat(timespec="seconds")))
    conn.commit()
    picked["id"] = cur.lastrowid
    return picked


# 画像题的区间：只看关键词，判不准就返回 None，宁可不写也不胡写
_BANDS: dict[str, list[tuple[tuple[str, ...], tuple[float, float]]]] = {
    "speed": [
        (("当天", "马上", "立刻", "一天", "很快", "不纠结"), (0.65, 0.85)),
        (("一周", "几天", "想一想", "琢磨"), (0.40, 0.60)),
        (("一个月", "很久", "拖着", "纠结很久", "反复"), (0.15, 0.35)),
    ],
    "influence": [
        (("很大", "都听", "主要听", "家里说了算", "影响大"), (0.60, 0.85)),
        (("一般", "参考", "会问", "商量"), (0.35, 0.60)),
        (("不听", "自己做主", "影响不大", "没人管"), (0.10, 0.35)),
    ],
    "regret": [
        (("错过", "没试", "不敢投"), (0.60, 0.85)),
        (("选错", "后悔", "踩坑", "走弯路"), (0.10, 0.35)),
    ],
    "uncertainty": [
        (("先试", "试试", "先做", "边做边看"), (0.55, 0.80)),
        (("想清楚", "先弄清", "计划好"), (0.30, 0.55)),
        (("稳妥", "别出错", "尽量保险"), (0.10, 0.30)),
    ],
}


def dimension_band(topic_id: str, text: str):
    """把一句口语回答映射成画像区间；找不到明确信号就返回 None。"""
    body = str(text or "")
    for keys, band in _BANDS.get(topic_id, []):
        if any(k in body for k in keys):
            return band
    return None


def _normalize(topic_id: str, text: str) -> str:
    """把口语回答归到约束表的取值上，档案里就不会出现半句话。"""
    t = text.strip()
    if topic_id == "offers":
        if any(k in t for k in ("一个都没有", "没有", "0", "零", "无")):
            return "0 个"
        if "3" in t or "三" in t:
            return "3 个及以上"
        if "2" in t or "两" in t:
            return "2 个"
        if "1" in t or "一" in t:
            return "1 个"
        return t[:20]
    if topic_id == "exam":
        if "进面" in t:
            return "已进面"
        if "考过" in t or "没上岸" in t:
            return "考过未上岸"
        if "不考" in t or "不考虑" in t:
            return "不考虑"
        if "备考" in t or "在考" in t:
            return "认真备考"
        if "考虑" in t or "想" in t:
            return "在考虑"
        return t[:20]
    return t[:40] if topic_id == "major" else t[:24]


def answer(store, conn, user_id: str, text: str) -> dict | None:
    """把用户这一轮的话当作上一个追问的回答：写事件、写约束或记忆、标记已答。"""
    ensure_table(conn)
    pending = _pending(conn, user_id)
    if not pending:
        return None
    topic = next((t for t in GAP_TOPICS if t["id"] == pending["topic"]), None)
    if not topic:
        return None

    text = (text or "").strip()
    if not text:
        return None

    ctx = _context(conn, user_id)

    verdict = _model_verdict(topic, text, pending.get("question", ""), ctx)
    if verdict is not None:
        is_answer, conf = verdict
        looks = is_answer if conf >= 0.6 else _looks_like_answer(topic, text, pending.get("question", ""))
        # 模型会把“明天去投三家简历”听成对“最想解决什么”的回答；规则否决时以规则为准
        if looks and topic["id"] == "focus" and not _looks_like_answer(topic, text, pending.get("question", "")):
            looks = False
    else:
        looks = _looks_like_answer(topic, text, pending.get("question", ""))
    if not looks:
        # 记一次错过；连着两次没答上就放过，避免问题一直挂着挡住新追问
        conn.execute("UPDATE followups SET missed=missed+1 WHERE id=?", (pending["id"],))
        row = conn.execute("SELECT missed FROM followups WHERE id=?", (pending["id"],)).fetchone()
        if row and row[0] >= 2:
            conn.execute("UPDATE followups SET status='skipped' WHERE id=?", (pending["id"],))
        conn.commit()
        return None

    conn.execute("UPDATE followups SET status='answered',answer=?,answered_at=? WHERE id=?",
                 (text[:500], _now().isoformat(timespec="seconds"), pending["id"]))
    conn.commit()

    eid = store.add_event(conn, user_id, "chat_followup",
                          f"{topic['label']}：{text}", source="对话补全")
    saved_as = ""
    try:
        if topic.get("dimension"):
            # 画像题的答案要落到画像上。原来这类题没写 dimension，
            # 走到 else 分支把 "speed" 当成约束键存进去，留下一条没人读的脏约束，
            # 而六维画像永远缺 4 维。
            band = dimension_band(topic["id"], text)
            if band:
                store.set_dimension(conn, user_id, topic["dimension"], band[0], band[1], [eid])
                saved_as = "dimension"
            else:
                store.add_event(conn, user_id, "dimension_unclear", text[:200], source="对话补全")
        elif topic.get("memory_topic"):
            store.propose_memory(conn, user_id, "medium", topic["memory_topic"],
                                 text[:80], [eid], sensitivity="low", confidence="high")
            saved_as = "memory"
        else:
            key = topic.get("constraint") or topic["id"]
            value = _model_bucket(topic, text, pending.get("question", ""), ctx) or _normalize(topic["id"], text)
            store.set_constraint(conn, user_id, key, value, evidence_event_id=eid)
            saved_as = "constraint"
    except Exception:
        saved_as = ""

    return {"topic": topic["id"], "label": topic["label"], "answer": text[:200],
            "saved_as": saved_as, "event_id": eid,
            "decider": "model" if decision_mod.configured() else "rules"}


def stats(conn, user_id: str) -> dict:
    ensure_table(conn)
    asked = conn.execute("SELECT COUNT(*) FROM followups WHERE user_id=?", (user_id,)).fetchone()[0]
    answered = conn.execute("SELECT COUNT(*) FROM followups WHERE user_id=? AND status='answered'",
                            (user_id,)).fetchone()[0]
    return {"asked": asked, "answered": answered}


def expire_pending(conn) -> int:
    """把历史上还挂着的追问标成 skipped。

    新版聊天不再自动追问；旧 pending 若留着，下一条普通消息会被当成回答。
    启动时调用一次，确保升级后没有残留的自动追问状态。
    """
    ensure_table(conn)
    cur = conn.execute("UPDATE followups SET status='skipped' WHERE status='asked'")
    conn.commit()
    return cur.rowcount
