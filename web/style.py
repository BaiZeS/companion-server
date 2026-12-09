#!/usr/bin/env python3
"""表达习惯分析：让回复贴着用户自己的说话方式，而不是一套模板腔。

只看用户自己发的消息，不看助手的。指标都落在可见的行为上（句长、标点、语气词、表情），
不做心理推断，也不打人格标签。
"""
from __future__ import annotations

import json
import re

EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF]")
COLLOQUIAL = ("就", "吧", "啊", "呗", "反正", "其实", "有点", "挺", "啥", "咋", "咱",
              "嘛", "呗", "哈", "呐", "诶", "靠", "搞", "整", "弄")
FORMAL = ("因此", "综上", "鉴于", "以便", "予以", "进行", "相关", "方面", "由于")
PUNCT = "。！？!?…~～"


def _clean(t: str) -> str:
    return (t or "").strip()


def analyze(messages: list[str]) -> dict:
    """messages 是用户自己发的话，从旧到新。"""
    texts = [_clean(m) for m in messages if _clean(m)]
    if not texts:
        return {}
    n = len(texts)
    lens = [len(t) for t in texts]
    avg = sum(lens) / n
    has_punct = sum(1 for t in texts if any(c in t for c in PUNCT)) / n
    emoji = sum(1 for t in texts if EMOJI.search(t)) / n
    colloq = sum(sum(1 for w in COLLOQUIAL if w in t) for t in texts) / n
    formal = sum(sum(1 for w in FORMAL if w in t) for t in texts) / n
    asks = sum(1 for t in texts if "?" in t or "？" in t or t.endswith("吗")) / n

    if avg <= 12:
        brief = "short"
    elif avg <= 24:
        brief = "medium"
    else:
        brief = "long"

    if formal >= 0.4:
        voice = "formal"
    elif colloq >= 0.8 or emoji >= 0.3:
        voice = "casual"
    else:
        voice = "neutral"

    return {
        "n": n,
        "avg_len": round(avg, 1),
        "brief": brief,
        "voice": voice,
        "punctuation_rate": round(has_punct, 2),
        "emoji_rate": round(emoji, 2),
        "colloquial": round(colloq, 2),
        "formal": round(formal, 2),
        "ask_rate": round(asks, 2),
    }


def hint(p: dict) -> str:
    """把指标翻成给模型的一句话要求。"""
    if not p or p.get("n", 0) < 3:
        return ""
    bits = []
    brief = p.get("brief")
    if brief == "short":
        bits.append("对方说话很短，多数一句话十来个字。回复也短：一次不超过两句，能一句说完就一句。")
    elif brief == "long":
        bits.append("对方习惯把话说完整。可以适度展开，但仍然先说结论。")
    else:
        bits.append("对方说话中等长度。回复控制在三句左右。")

    voice = p.get("voice")
    if voice == "casual":
        bits.append("对方用口语，带语气词。回复用口语，可以用“行”“嗯”“那就”，不要用书面词。")
    elif voice == "formal":
        bits.append("对方用词偏正式。回复保持简洁专业，不用网络词。")

    if p.get("punctuation_rate", 1) < 0.3:
        bits.append("对方很少用句号，你也别把每句都写成完整句子。")
    if p.get("emoji_rate", 0) >= 0.3:
        bits.append("对方会用表情，你可以偶尔跟一个，别多。")
    if p.get("ask_rate", 0) >= 0.5:
        bits.append("对方常提问。回答完可以直接给一个判断，不用反问回去。")
    return "".join(bits)


def load(conn, user_id: str) -> dict:
    row = conn.execute(
        "SELECT value FROM settings WHERE user_id=? AND key='style_profile'", (user_id,)).fetchone()
    if not row:
        return {}
    try:
        return json.loads(row["value"])
    except Exception:
        return {}


def save(conn, user_id: str, profile: dict) -> None:
    from datetime import datetime, timezone
    ts = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    conn.execute(
        """INSERT INTO settings(user_id,key,value,updated_at) VALUES(?,'style_profile',?,?)
           ON CONFLICT(user_id,key) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at""",
        (user_id, json.dumps(profile, ensure_ascii=False), ts))
    conn.commit()


def refresh(conn, user_id: str, min_turns: int = 6, every: int = 4) -> dict:
    """用户消息够多了就重算一次；不够就返回缓存。"""
    rows = [r[0] for r in conn.execute(
        "SELECT content FROM chat_turns WHERE user_id=? AND role='user' ORDER BY id", (user_id,))]
    if len(rows) < min_turns:
        return load(conn, user_id)
    cached = load(conn, user_id)
    if cached and len(rows) - cached.get("n", 0) < every:
        return cached
    profile = analyze(rows[-40:])
    if profile:
        save(conn, user_id, profile)
    return profile
