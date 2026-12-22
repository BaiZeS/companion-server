#!/usr/bin/env python3
"""长期记忆与上下文：从对话里抽取记忆、滚动摘要、检索与记忆感知的上下文。

设计目标（对应星野调研里的用户感知）：
- 她记得具体的事，而不是“你之前说过你压力大”；
- 只在接得上时提，不强行背档案；
- 用户改主意/说错时能更新、能忘掉；
- 记忆有日期、有出处、可看可改可删，不编造。

模块边界：
- 这里只做“抽取、检索、摘要、上下文提示”，不改写主回复；
- 主回复仍由 chat.py + voice.py 负责；
- 所有写入都绑定本轮 user message 的 event id，方便追溯与删除。
"""
from __future__ import annotations

import json
import hashlib
import math
import os
import re
import threading
import time
import urllib.error
import urllib.request
from datetime import date, datetime, time as dtime, timedelta

import proactive

# ---------------------------------------------------------------- 配置

ENABLED = os.getenv("MEMORY_AGENT", "on").strip().lower() not in ("0", "off", "false", "no")
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "").rstrip("/")
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "")
LLM_TIMEOUT = int(os.getenv("MEMORY_AGENT_TIMEOUT_SECONDS", "18"))
RECENT_KEEP = int(os.getenv("CHAT_SUMMARY_KEEP_RECENT", "12"))
MIN_NEW_TURNS = 3
MAX_EXTRACT_MEMORIES = 6
MAX_EXTRACT_COMMITMENTS = 2

KINDS = ("fact", "preference", "event", "goal", "concern", "relationship",
         "boundary", "pattern", "note")
LAYER_BY_KIND = {
    "fact": "long", "preference": "long", "boundary": "long",
    "goal": "long", "relationship": "long", "pattern": "long",
    "event": "medium", "concern": "medium", "note": "short",
}
KIND_LABEL = {
    "fact": "事实", "preference": "偏好", "event": "事件", "goal": "目标",
    "concern": "心事", "relationship": "关系", "boundary": "边界",
    "pattern": "模式", "note": "小事",
}

CONSTRAINT_LABEL = {
    "status": "当前状态", "education": "学历", "major": "专业",
    "city_tier": "城市", "economic_buffer_months": "经济缓冲（月）",
    "family_dependency": "家庭经济", "city_lock": "地域限制",
    "fresh_grad": "应届身份", "offers": "在手 offer", "exam_track": "考公进度",
}

FORGET_RE = re.compile(r"(忘掉|忘记|别记|不要记|删掉|删除|别存|不要存)")
SENSITIVE_RE = re.compile(
    r"(自杀|自残|不想活|活不下去|割腕|跳楼|抑郁|焦虑症|双相|吃药|服药|诊断|"
    r"身份证|银行卡|密码|验证码|手机号|电话|住址|家庭住址|性取向|流产|家暴)")
PII_RE = re.compile(r"(\d{15,}|1[3-9]\d{9}|[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})")

MEMORY_RULES = """【怎么用这些旧事】
- 只有跟当前这句话接得上时才提；一次最多自然带出一件，别列举，也别说“根据我的记忆/档案/记录”。
- 提旧事要具体（时间、地点、他原话里的细节），像熟人顺口想起来；没写在这些材料里的细节就是不知道，别编。
- 他这次说的跟旧事对不上，先指出来或问一句，再按新的来；别硬套旧判断。
- 记忆是底，不是台词：不要每轮都用“你上次说”开头，也不要为了显得记得而硬提旧事。
- 他记不清、忘了某件旧事时，直接告诉他，别用“你自己说的”“这才几天”这类话挤兑；忘了很正常。
- 他明确说“忘掉/别记”时，回一句自然的应下；之后不再提那件事。"""


def model_configured() -> bool:
    return bool(LLM_BASE_URL and LLM_MODEL)


def enabled() -> bool:
    return ENABLED and model_configured()


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _today(today: date | None = None) -> date:
    return today or date.today()


def _msg(role: str, content: str) -> dict:
    return {"role": role, "content": content}


# ---------------------------------------------------------------- LLM

def _call_llm(messages: list[dict], *, max_tokens: int = 700, temperature: float = 0.15,
              timeout: int | None = None) -> str:
    payload = {
        "model": LLM_MODEL,
        "messages": messages,
        "temperature": temperature,
        "enable_thinking": False,
        "max_tokens": max_tokens,
    }
    req = urllib.request.Request(
        f"{LLM_BASE_URL}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json",
                 **({"Authorization": f"Bearer {LLM_API_KEY}"} if LLM_API_KEY else {})},
    )
    with urllib.request.urlopen(req, timeout=timeout or LLM_TIMEOUT) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return (data.get("choices") or [{}])[0].get("message", {}).get("content", "").strip()


def _parse_json(text: str) -> dict:
    t = (text or "").strip()
    if not t:
        return {}
    if t.startswith("```"):
        t = re.sub(r"^```(?:json)?\s*", "", t)
        t = re.sub(r"\s*```$", "", t)
    try:
        val = json.loads(t)
        return val if isinstance(val, dict) else {}
    except Exception:
        pass
    i, j = t.find("{"), t.rfind("}")
    if i >= 0 and j > i:
        try:
            val = json.loads(t[i:j + 1])
            return val if isinstance(val, dict) else {}
        except Exception:
            return {}
    return {}


# ---------------------------------------------------------------- 文本工具

def _norm(text: str) -> str:
    return re.sub(r"[\s\u3000，。！？、；：,.!?;:'\"“”‘’（）()\[\]【】…—\-~～]", "", str(text or "")).lower()


def _clean(text, limit: int) -> str:
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    return t[:limit]


def _quote_supported(quote: str, message: str) -> bool:
    q, m = _norm(quote), _norm(message)
    if len(q) < 2:
        return False
    return q in m


_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
_WORD_RE = re.compile(r"[a-z0-9]{2,}")
_STOP = {
    "今天", "明天", "昨天", "现在", "什么", "怎么", "这个", "那个", "就是", "还是", "可以",
    "不是", "没有", "一个", "一下", "自己", "觉得", "知道", "然后", "但是", "因为", "所以",
    "如果", "真的", "有点", "比较", "已经", "开始", "时候", "问题", "事情", "现在", "感觉",
    "我们", "你们", "他们", "这个", "那个", "一样", "还有", "可能", "应该", "需要", "想要",
    "一些", "很多", "这些", "那些", "这样", "那样", "其实", "反正", "而且", "不过", "只是",
}


def _tokens(text: str) -> set[str]:
    """中文二元组 + 英文数字词，够用且不依赖分词器。"""
    t = str(text or "").lower()
    out: set[str] = set()
    for w in _WORD_RE.findall(t):
        if w not in _STOP:
            out.add(w)
    for seg in _CJK_RE.findall(t):
        if len(seg) == 1:
            continue
        for i in range(len(seg) - 1):
            bg = seg[i:i + 2]
            if bg not in _STOP:
                out.add(bg)
        if 2 <= len(seg) <= 4:
            out.add(seg)
    return out


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _parse_date(s, today: date) -> str:
    t = str(s or "").strip()
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})$", t)
    if not m:
        return ""
    try:
        d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return ""
    if d < today - timedelta(days=365 * 10) or d > today + timedelta(days=730):
        return ""
    return d.isoformat()


def _fmt_when(ts: str) -> str:
    if not ts:
        return ""
    return str(ts)[:10]


# ---------------------------------------------------------------- 抽取

def _existing_lines(memories: list[dict], limit: int = 70) -> str:
    if not memories:
        return "（还没有旧记忆）"
    lines = []
    for m in memories[:limit]:
        when = _fmt_when(m.get("occurred_at") or m.get("created_at") or "")
        line = f"- id={m.get('id')} | {m.get('kind') or 'fact'} | {m.get('topic')} | {m.get('content')}"
        if when:
            line += f" | {when}"
        lines.append(line)
    return "\n".join(lines)


def _constraint_option_lines() -> str:
    # 延迟导入，避免和 chat → voice 的导入顺序纠缠
    try:
        import chat as chat_mod
        opts = getattr(chat_mod, "INTAKE_OPTIONS", {})
    except Exception:
        opts = {}
    parts = []
    for key, vals in opts.items():
        if vals:
            parts.append(f"{key}（{' / '.join(vals[:8])}）")
    return "；".join(parts)


def _extraction_prompt(today: date) -> str:
    week = "一二三四五六日"[today.weekday()]
    opts = _constraint_option_lines()
    return f"""你是长期记忆整理员。你只从「用户这一轮说的话」里，抽取以后对话真正用得上的信息，写成给知夏看的记忆。
不是写对话摘要，不做心理分析，不推断，不替他把话说满。

今天：{today.isoformat()}（周{week}）。time 换算都用这个日期。

只抽这些 kind：
- fact：稳定事实（专业、城市、公司、学历、家庭结构、身体情况等他明确说出的）
- preference：他喜欢/不喜欢什么、希望被怎么对待、沟通偏好、兴趣
- event：发生了什么或将发生什么（面试、被拒、offer、考试、搬家、截止），尽量带日期
- goal：他想做成的事、正在考虑的方向、已经做的决定
- concern：他明确说出的反复压力/担心（只描述，不诊断、不贴标签）
- relationship：对他有具体影响的人（如“妈妈一直催考公”）
- boundary：明确不想聊的话题、不喜欢的称呼或语气
- pattern：至少出现两次、他本人也承认的重复模式（证据不足不要写）
- note：其他以后用得上的小事

铁律：
1. 只写他明确说过的；不要从她的回复里补全，不要把她的猜测当事实。
2. 每条必须带 quote：原文里连续的一段（2–30 字），不能改写；quote 不在原文里的，不要输出。
3. 没有值得记的就全部返回空数组；寒暄、纯情绪发泄、“嗯/哈哈/好的”都不记。
   同一轮里同一件事只输出一条，不要拆成两条重复的。
4. 旧记忆里已有的不要重复；新信息更正/补充旧记忆时，用 op=update + 对应 id，content 写更新后的完整一句；只有他明确说“忘掉/别记/删掉”才用 op=forget + id。
   **改变主意、计划变更、状态变化**（例如“不考公了”“找到工作了”“面试过了”“决定留在杭州”）必须 update 或 forget 对应的旧记忆，不能只新增一条，让旧说法继续有效。
5. 不记录身份证/银行卡/密码/详细住址/手机号等；不记录自伤或危机细节；不贴人格或心理诊断标签。严重疾病、心理/咨询细节、家庭冲突、性取向等隐私标 sensitivity=high；普通提到家人身体的小毛病、复查等可记 low。
6. 相对时间（明天/周五/下个月）换算为 YYYY-MM-DD；不确定就留空。
7. importance 1–5：5=直接影响后续判断（offer、经济缓冲、重要截止）；3=有用的个人事实/偏好；1=可有可无。
8. commitments：只抽“用户自己明确答应要做、且有明确时间或截止”的事。action 写成不含时间的动作（≤24 字），due_date 换算日期；没有明确时间不要抽；最多 2 条。
9. commitment_updates：若他明确说某条已有约定做完了/取消了，填 id 和 outcome（done/cancelled）。
10. constraints：只有他明确更新这些结构化条件才填，值必须来自这些选项：{opts or '（无）'}；不确定就不填。
11. concern 只记会持续影响决定的担心/压力（如“怕选错方向”“怕回老家”），不记一时的心情（“今天很累/有点紧张”）；pattern 需要至少两次出现或有他本人承认，不要凭一次推断。
12. preferences：只在他明确说“以后叫我XX/你可以叫我XX/别叫我XX”或“以后你叫XX”时填；key 只能是 user_address（他对自己的称呼）或 mentor_name（他对你的称呼），value ≤8 字，quote 必须在原文里；其他情况不要填。

只输出 JSON，不要 markdown、不要解释：
{{"memories":[{{"op":"add|update|forget","id":"","kind":"event","topic":"≤12字","content":"≤80字，完整一句","occurred_at":"YYYY-MM-DD或空","importance":3,"sensitivity":"low|high","quote":"原文片段"}}],"commitments":[{{"action":"≤24字","due_date":"YYYY-MM-DD","quote":"原文片段"}}],"commitment_updates":[{{"id":1,"outcome":"done|cancelled","quote":"原文片段"}}],"preferences":[{{"key":"user_address|mentor_name","value":"≤8字","quote":"原文片段"}}],"constraints":{{}}}}
"""


def _validate_extraction(data: dict, *, message: str, existing: list[dict],
                         open_commitments: list[dict], today: date) -> dict:
    ids = {str(m.get("id")) for m in existing if m.get("id")}
    open_ids = {int(c["id"]) for c in open_commitments if c.get("id") is not None}
    out = {"memories": [], "commitments": [], "commitment_updates": [], "preferences": [], "constraints": {}}

    for raw in (data.get("memories") or [])[:MAX_EXTRACT_MEMORIES]:
        if not isinstance(raw, dict):
            continue
        op = str(raw.get("op") or "add").strip().lower()
        if op not in ("add", "update", "forget"):
            op = "add"
        mid = str(raw.get("id") or "").strip()
        quote = _clean(raw.get("quote"), 60)
        if op == "forget":
            if mid not in ids or not FORGET_RE.search(message) or not _quote_supported(quote, message):
                continue
            out["memories"].append({"op": "forget", "id": mid, "quote": quote})
            continue
        if op == "update":
            if mid not in ids:
                op = "add"  # id 不存在就退回新增
            elif not _quote_supported(quote, message):
                continue
        content = _clean(raw.get("content"), 120)
        if len(content) < 2 or not _quote_supported(quote, message):
            continue
        if PII_RE.search(content + " " + quote):
            continue
        kind = str(raw.get("kind") or "fact").strip().lower()
        if kind not in KINDS:
            kind = "note"
        topic = _clean(raw.get("topic"), 16) or KIND_LABEL.get(kind, "记忆")
        occurred = _parse_date(raw.get("occurred_at"), today) if raw.get("occurred_at") else ""
        try:
            importance = max(1, min(5, int(raw.get("importance", 3))))
        except Exception:
            importance = 3
        sensitivity = "high" if str(raw.get("sensitivity") or "").lower() == "high" else "low"
        if SENSITIVE_RE.search(content + " " + quote):
            sensitivity = "high"
        subject = _clean(raw.get("subject_key"), 40)
        out["memories"].append({
            "op": op, "id": mid if op == "update" else "", "kind": kind, "topic": topic,
            "content": content, "occurred_at": occurred, "importance": importance,
            "sensitivity": sensitivity, "subject_key": subject, "quote": quote,
        })

    for raw in (data.get("commitments") or [])[:MAX_EXTRACT_COMMITMENTS]:
        if not isinstance(raw, dict):
            continue
        quote = _clean(raw.get("quote"), 60)
        action = _clean(raw.get("action"), 30).strip("，,。.！! ")
        due = _parse_date(raw.get("due_date"), today) if raw.get("due_date") else ""
        if len(action) < 2 or not due or not _quote_supported(quote, message):
            continue
        if due < today.isoformat() or due > (today + timedelta(days=45)).isoformat():
            continue
        out["commitments"].append({"action": action, "due_date": due, "quote": quote})

    for raw in (data.get("commitment_updates") or [])[:4]:
        if not isinstance(raw, dict):
            continue
        try:
            cid = int(raw.get("id"))
        except Exception:
            continue
        outcome = str(raw.get("outcome") or "").strip().lower()
        quote = _clean(raw.get("quote"), 60)
        if cid in open_ids and outcome in ("done", "cancelled") and _quote_supported(quote, message):
            out["commitment_updates"].append({"id": cid, "outcome": outcome, "quote": quote})

    cons = data.get("constraints")
    if isinstance(cons, dict):
        for k, v in cons.items():
            if isinstance(v, (str, int, float)) and str(v).strip():
                out["constraints"][str(k).strip()] = str(v).strip()

    for raw in (data.get("preferences") or [])[:2]:
        if not isinstance(raw, dict):
            continue
        key = str(raw.get("key") or "").strip()
        value = _clean(raw.get("value"), 8).strip()
        quote = _clean(raw.get("quote"), 60)
        if key in ("user_address", "mentor_name") and value and _quote_supported(quote, message):
            if not any(p["key"] == key for p in out["preferences"]):
                out["preferences"].append({"key": key, "value": value, "quote": quote})

    return out


def extract_turn(message: str, *, existing_memories: list[dict], open_commitments: list[dict],
                 today: date | None = None) -> dict:
    """从本轮用户消息里抽取记忆/承诺。只返回校验过的结构，不写库。"""
    if not enabled():
        return {}
    msg = (message or "").strip()
    if len(msg) < 4:
        return {}
    today = _today(today)
    sys_prompt = _extraction_prompt(today)
    user_prompt = (
        "【已有记忆】\n" + _existing_lines(existing_memories) +
        "\n\n【还挂着的约定】\n" +
        ("\n".join(f"- id={c['id']} | {c.get('text')} | {c.get('due_date')}" for c in open_commitments)
         if open_commitments else "（无）") +
        "\n\n【用户这一轮说的话】\n" + msg +
        "\n\n只输出 JSON。"
    )
    try:
        raw = _call_llm([_msg("system", sys_prompt), _msg("user", user_prompt)],
                        max_tokens=700, temperature=0.1)
    except Exception as exc:
        return {"error": str(exc)[:160]}
    data = _parse_json(raw)
    if not data:
        return {"error": "extract json parse failed"}
    return _validate_extraction(data, message=msg, existing=existing_memories,
                               open_commitments=open_commitments, today=today)


class ExtractionJob:
    """在后台线程里抽取本轮记忆，和主回复并行，不拖慢首字。"""

    def __init__(self, message: str, *, existing_memories: list[dict],
                 open_commitments: list[dict], today: date | None = None):
        self.message = message
        self.existing = existing_memories
        self.open_commitments = open_commitments
        self.today = today
        self.done = threading.Event()
        self.result: dict | None = None
        self.thread = threading.Thread(target=self._run, daemon=True, name="memory-extract")
        self.thread.start()

    def _run(self):
        try:
            self.result = extract_turn(self.message, existing_memories=self.existing,
                                       open_commitments=self.open_commitments, today=self.today)
        except Exception as exc:  # 永远不让抽取异常冒泡
            self.result = {"error": str(exc)[:160]}
        finally:
            self.done.set()

    def get(self, timeout: float | None = None) -> dict:
        self.done.wait(timeout if timeout is not None else LLM_TIMEOUT + 2)
        return self.result or {}


def start_extraction(message: str, *, existing_memories: list[dict],
                     open_commitments: list[dict], today: date | None = None) -> ExtractionJob:
    return ExtractionJob(message, existing_memories=existing_memories,
                         open_commitments=open_commitments, today=today)


# ---------------------------------------------------------------- 落库

def active_memories(conn, user_id: str, limit: int = 100) -> list[dict]:
    rows = [dict(r) for r in conn.execute(
        "SELECT id,layer,kind,topic,content,confidence,status,sensitivity,importance,"
        "occurred_at,subject_key,source_turn_id,created_at,updated_at,last_used_at,use_count "
        "FROM memory_items WHERE user_id=? AND status='active' "
        "ORDER BY importance DESC, updated_at DESC LIMIT ?", (user_id, limit))]
    return rows


def all_memories(conn, user_id: str, limit: int = 100) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT id,layer,kind,topic,content,confidence,status,sensitivity,importance,"
        "occurred_at,subject_key,source_turn_id,created_at,updated_at,last_used_at,use_count "
        "FROM memory_items WHERE user_id=? AND status IN ('active','proposed') "
        "ORDER BY importance DESC, updated_at DESC LIMIT ?", (user_id, limit))]


def open_commitments(conn, user_id: str, limit: int = 8) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT id,text,due_date,status,created_at FROM p_commitments "
        "WHERE user_id=? AND status IN ('open','asked') ORDER BY due_date LIMIT ?",
        (user_id, limit))]


def _find_dup(conn, user_id: str, *, kind: str, topic: str, content: str,
              subject_key: str) -> dict | None:
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM memory_items WHERE user_id=? AND status IN ('active','proposed') "
        "ORDER BY updated_at DESC", (user_id,))]
    ncontent, big = _norm(content), _tokens(content)
    for r in rows:
        if subject_key and r.get("subject_key") == subject_key:
            return r
        if _norm(r.get("content")) == ncontent:
            return r
    for r in rows:
        if r.get("kind") == kind and r.get("topic") == topic:
            if _jaccard(big, _tokens(r.get("content") or "")) >= 0.72:
                return r
    return None


def _schedule_event_reminder(conn, user_id: str, memory_id: str, topic: str,
                             importance: int, occurred_at: str) -> None:
    """未来 1–14 天的重要事件（面试/考试/截止），在前一天早上主动问一句。

    只进 p_outbox，由 proactive.tick 发送；同一条记忆只留最新一条待发提醒。
    不记 p_events，避免系统消息混进“他说过的事”。
    """
    reason = f"event_reminder:{memory_id}"
    try:
        conn.execute("DELETE FROM p_outbox WHERE user_id=? AND status='queued' AND reason=?",
                     (user_id, reason))
        conn.commit()
        if not occurred_at or int(importance or 0) < 3:
            return
        d = date.fromisoformat(str(occurred_at)[:10])
        now = datetime.now().astimezone()
        today = now.date()
        days = (d - today).days
        if days < 0 or days > 14:
            return
        due_day = d - timedelta(days=1)
        due_dt = datetime.combine(due_day, dtime(9, 0)).astimezone()
        if due_dt <= now:
            if now.hour < 21:
                due_dt = now + timedelta(minutes=1)
            elif d > today:
                due_dt = datetime.combine(d, dtime(8, 30)).astimezone()
            else:
                return
        label = topic or "那件事"
        if days == 0:
            text = f"今天就是{label}了。准备得怎么样，要不要过一遍？"
        else:
            text = f"明天就是{label}了。准备得怎么样，要不要过一遍？"
        proactive.enqueue(conn, user_id, text, reason=reason,
                          due_at=due_dt.isoformat(timespec="seconds"))
    except Exception:
        return


def apply_extraction(conn, user_id: str, event_id: str, extraction: dict, *,
                     message: str = "", source_turn_id: int | None = None) -> dict:
    """把抽取结果落库。返回可放进 meta 的计数与动作列表。"""
    from memory import store  # 局部导入，避免上层导入顺序问题

    result = {"constraints": [], "added": [], "updated": [], "forgotten": [],
              "proposed": [], "commitments_added": [], "commitments_updated": [],
              "preferences": [], "skipped": 0}
    if not extraction or extraction.get("error"):
        return result

    # 1) 结构化条件（与模型回复里的「需要更新」走同一套白名单）
    for key, val in (extraction.get("constraints") or {}).items():
        try:
            import chat as chat_mod
            if chat_mod.is_safe_update(key, str(val)):
                store.set_constraint(conn, user_id, key, str(val), evidence_event_id=event_id)
                result["constraints"].append({"key": key, "value": str(val)})
        except Exception:
            continue

    # 1b) 称呼偏好（只有明确说“以后叫我 XX”才会进来）
    for pref in extraction.get("preferences") or []:
        try:
            import prefs as prefs_mod
            if pref.get("key") in ("user_address", "mentor_name") and pref.get("value"):
                prefs_mod.save(conn, user_id, {pref["key"]: pref["value"]})
                result["preferences"].append({"key": pref["key"], "value": pref["value"]})
        except Exception:
            continue

    # 2) 记忆
    for item in extraction.get("memories") or []:
        op = item.get("op") or "add"
        try:
            if op == "forget":
                mid = item.get("id") or ""
                # 纵深防御：即使抽取结果没经过校验，没有明确“忘掉/别记”也不能删
                if not FORGET_RE.search(message):
                    result["skipped"] += 1
                    continue
                if not forget_memory(conn, user_id, mid, "用户明确要求忘记"):
                    result["skipped"] += 1
                    continue
                result["forgotten"].append(mid)
                continue

            kind = item.get("kind") if item.get("kind") in KINDS else "note"
            topic = _clean(item.get("topic"), 16) or KIND_LABEL.get(kind, "记忆")
            content = _clean(item.get("content"), 120)
            if len(content) < 2:
                result["skipped"] += 1
                continue
            subject = _clean(item.get("subject_key"), 40)
            importance = max(1, min(5, int(item.get("importance") or 3)))
            occurred = item.get("occurred_at") or ""
            sensitivity = item.get("sensitivity") if item.get("sensitivity") in ("low", "high") else "low"

            if op == "update" and item.get("id"):
                row = conn.execute(
                    "SELECT * FROM memory_items WHERE id=? AND user_id=? AND status IN ('active','proposed')",
                    (item["id"], user_id)).fetchone()
                if not row:
                    result["skipped"] += 1
                    continue
                if _norm(row["content"]) != _norm(content):
                    store.revise_memory(conn, user_id, row["id"], content,
                                        "对话里更新", changed_by="assistant", event_id=event_id)
                    result["updated"].append(row["id"])
                store.set_memory_meta(conn, user_id, row["id"], kind=kind, topic=topic,
                                      importance=importance, occurred_at=occurred or row["occurred_at"],
                                      subject_key=subject or row["subject_key"],
                                      evidence_quote=item.get("quote") or row["evidence_quote"])
                if kind == "event":
                    _schedule_event_reminder(conn, user_id, row["id"], topic,
                                             importance, occurred or row["occurred_at"])
                if sensitivity == "high" and row["sensitivity"] == "low":
                    store.set_memory_meta(conn, user_id, row["id"], sensitivity="high")
                continue

            dup = _find_dup(conn, user_id, kind=kind, topic=topic, content=content,
                            subject_key=subject)
            if dup:
                # 相似但不完全一样：当成对旧记忆的补充，更新而不是再长一条
                if _norm(dup.get("content")) != _norm(content) and dup.get("status") == "active":
                    store.revise_memory(conn, user_id, dup["id"], content, "对话里补充",
                                        changed_by="assistant", event_id=event_id)
                    store.set_memory_meta(conn, user_id, dup["id"], kind=kind, topic=topic,
                                          importance=max(int(dup.get("importance") or 1), importance),
                                          occurred_at=occurred or dup.get("occurred_at") or "",
                                          subject_key=subject or dup.get("subject_key") or "",
                                          evidence_quote=item.get("quote") or dup.get("evidence_quote") or "")
                    if kind == "event":
                        _schedule_event_reminder(conn, user_id, dup["id"], topic,
                                                 max(int(dup.get("importance") or 1), importance),
                                                 occurred or dup.get("occurred_at") or "")
                    result["updated"].append(dup["id"])
                else:
                    result["skipped"] += 1
                continue

            layer = LAYER_BY_KIND.get(kind, "short")
            confidence = "high" if kind in ("event", "fact") else "medium"
            mid = store.propose_memory(
                conn, user_id, layer, topic, content, [event_id],
                sensitivity=sensitivity, confidence=confidence, kind=kind,
                importance=importance, occurred_at=occurred, subject_key=subject,
                source_turn_id=source_turn_id, evidence_quote=item.get("quote") or "")
            if sensitivity == "high":
                result["proposed"].append(mid)
            else:
                result["added"].append(mid)
                if kind == "event":
                    _schedule_event_reminder(conn, user_id, mid, topic, importance, occurred)
        except Exception as exc:
            result["skipped"] += 1
            print(f"[memory] apply item failed: {exc}", flush=True)

    # 3) 用户自己的承诺（许愿池同一张表，proactive.tick 到点会来问）
    for c in extraction.get("commitments") or []:
        action, due = c.get("action") or "", c.get("due_date") or ""
        if not action or not due:
            continue
        exists = conn.execute(
            "SELECT 1 FROM p_commitments WHERE user_id=? AND text=? AND due_date=? "
            "AND status IN ('open','asked')", (user_id, action, due)).fetchone()
        if exists:
            continue
        try:
            cid = proactive.add_commitment(conn, user_id, action, due)
            proactive.log_event(conn, user_id, "commitment", f"{action}（{due}）")
            result["commitments_added"].append({"id": cid, "text": action, "due_date": due})
        except Exception:
            continue

    for u in extraction.get("commitment_updates") or []:
        try:
            cid = int(u.get("id"))
        except Exception:
            continue
        status = "done" if u.get("outcome") == "done" else "cancelled"
        cur = conn.execute(
            "UPDATE p_commitments SET status=? WHERE id=? AND user_id=? AND status IN ('open','asked')",
            (status, cid, user_id))
        if cur.rowcount:
            conn.commit()
            proactive.log_event(conn, user_id, "commitment_" + status, str(u.get("quote") or "")[:80])
            result["commitments_updated"].append({"id": cid, "status": status})

    return result


# ---------------------------------------------------------------- 检索

def _recency_score(m: dict, now: date) -> float:
    when = (m.get("occurred_at") or "")[:10] or (m.get("updated_at") or "")[:10]
    if not when:
        return 0.0
    try:
        d = date.fromisoformat(when)
    except ValueError:
        return 0.0
    delta = (now - d).days
    if delta < 0:              # 未来事件（面试/截止）
        days_ahead = -delta
        return 1.2 if days_ahead <= 14 else 0.6 if days_ahead <= 45 else 0.2
    if delta <= 7:
        return 0.9
    if delta <= 30:
        return 0.5
    if delta <= 90:
        return 0.2
    return 0.0


def retrieve(conn, user_id: str, message: str, history: list[dict] | None = None,
             *, limit: int = 8) -> tuple[list[dict], list[str]]:
    """按当前消息 + 最近用户话检索记忆：核心偏好/边界 + 相关旧事 + 最近事。"""
    rows = active_memories(conn, user_id, limit=160)
    if not rows:
        return [], []
    now = date.today()
    qweights: dict[str, float] = {}
    for tok in _tokens(message or ""):
        qweights[tok] = max(qweights.get(tok, 0), 2.0)
    prior_users = [t.get("content", "") for t in (history or []) if t.get("role") == "user"][-2:]
    for txt in prior_users:
        for tok in _tokens(txt):
            qweights.setdefault(tok, 1.0)

    wants_recall = bool(re.search(r"(记得|还记得|上次|之前|那天|说过|我跟你说过)", message or ""))
    scored = []
    for m in rows:
        mt = _tokens((m.get("topic") or "") + " " + (m.get("content") or ""))
        overlap = sum(w for tok, w in qweights.items() if tok in mt)
        score = overlap * 1.8
        score += (int(m.get("importance") or 2) - 2) * 0.35
        score += _recency_score(m, now)
        kind = m.get("kind") or "fact"
        if kind == "boundary":
            score += 0.7
        elif kind == "preference":
            score += 0.35
        elif kind == "goal":
            score += 0.25
        if wants_recall:
            score += 0.6 if kind in ("event", "concern", "goal", "fact") else 0.2
        scored.append({"m": m, "score": score, "overlap": overlap, "kind": kind})
    scored.sort(key=lambda x: x["score"], reverse=True)

    picked: list[dict] = []
    picked_ids: set[str] = set()

    def add(m: dict):
        if m["id"] in picked_ids or len(picked) >= limit:
            return
        picked_ids.add(m["id"])
        picked.append(m)

    # 1) 明确相关的旧事（至少共享一个关键词，避免把无关记忆硬塞）
    for it in scored:
        if it["overlap"] <= 0 or len(picked) >= max(3, limit - 3):
            continue
        add(it["m"])
    # 2) 边界/偏好 & 高重要度：长期有效，最多 2 条
    core_added = 0
    for it in scored:
        if core_added >= 2 or len(picked) >= limit:
            break
        if it["m"]["id"] in picked_ids:
            continue
        if it["kind"] in ("boundary", "preference") or int(it["m"].get("importance") or 2) >= 4:
            add(it["m"])
            core_added += 1
    # 3) 补最近的事，让她知道上次聊到哪（最多 2 条）
    recent_added = 0
    for it in scored:
        if recent_added >= 2 or len(picked) >= limit:
            break
        if it["m"]["id"] in picked_ids:
            continue
        if _recency_score(it["m"], now) > 0:
            add(it["m"])
            recent_added += 1
    return picked, [m["id"] for m in picked]


def record_use(conn, user_id: str, turn_id: int | None, memory_ids: list[str]) -> None:
    if not memory_ids:
        return
    now = _now()
    try:
        for mid in memory_ids:
            conn.execute("UPDATE memory_items SET last_used_at=?, use_count=COALESCE(use_count,0)+1 "
                         "WHERE id=? AND user_id=?", (now, mid, user_id))
        conn.execute("INSERT INTO memory_uses(user_id,turn_id,memory_ids_json,created_at) VALUES(?,?,?,?)",
                     (user_id, turn_id, json.dumps(memory_ids, ensure_ascii=False), now))
        conn.commit()
    except Exception:
        pass


# ---------------------------------------------------------------- 滚动摘要

def get_summary(conn, user_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM conversation_summaries WHERE user_id=?", (user_id,)).fetchone()
    if not row:
        return None
    d = dict(row)
    for k in ("topics_json", "open_loops_json"):
        try:
            d[k] = json.loads(d.get(k) or "[]")
        except Exception:
            d[k] = []
    d["topics"] = d.get("topics_json") or []
    d["open_loops"] = d.get("open_loops_json") or []
    return d


def _save_summary(conn, user_id: str, up_to: int, content: str,
                  topics: list[str], open_loops: list[str]) -> None:
    now = _now()
    conn.execute(
        """INSERT INTO conversation_summaries(user_id,up_to_turn_id,content,topics_json,open_loops_json,created_at,updated_at)
           VALUES(?,?,?,?,?,?,?)
           ON CONFLICT(user_id) DO UPDATE SET up_to_turn_id=excluded.up_to_turn_id,
             content=excluded.content, topics_json=excluded.topics_json,
             open_loops_json=excluded.open_loops_json, updated_at=excluded.updated_at""",
        (user_id, int(up_to), content, json.dumps(topics, ensure_ascii=False),
         json.dumps(open_loops, ensure_ascii=False), now, now))
    conn.commit()


def get_forgotten(conn, user_id: str) -> list[dict]:
    """用户明确要求忘掉的事（只用于防止摘要/主动消息再提，不作为记忆注入）。"""
    row = conn.execute("SELECT value FROM settings WHERE user_id=? AND key='forgotten_v1'",
                       (user_id,)).fetchone()
    if not row:
        return []
    try:
        data = json.loads(row["value"])
        if not isinstance(data, list):
            return []
        out = []
        for item in data:
            if not isinstance(item, dict):
                continue
            # 兼容旧格式：老版本存了原文；读出时转成 token 哈希，不再使用明文
            if not item.get("hashes") and item.get("content"):
                item = {"topic": item.get("topic", ""), "hashes": _token_hashes(item.get("content", "")),
                        "at": item.get("at", "")}
            out.append(item)
        return out
    except Exception:
        return []


def _token_hashes(text: str) -> list[str]:
    """把被忘掉的话拆成不可反查的词哈希：只够用来判断“是否提到同一件事”，不留原文。"""
    return sorted({hashlib.sha1(t.encode("utf-8")).hexdigest()[:12] for t in _tokens(text)})[:60]


def _matches_forgotten(text: str, forgotten: list[dict]) -> bool:
    if not text or not forgotten:
        return False
    th = set(_token_hashes(text))
    if not th:
        return False
    for f in forgotten:
        fh = set(f.get("hashes") or [])
        if not fh:
            if f.get("content"):  # 兼容旧格式
                fh = set(_token_hashes(f["content"]))
            else:
                continue
        ov = len(th & fh)
        if ov >= 2 or (ov >= 1 and ov / max(1, len(th)) >= 0.34):
            return True
    return False


def _add_forgotten(conn, user_id: str, item: dict) -> None:
    from memory import store
    items = get_forgotten(conn, user_id)
    # 只留词哈希与时间：被忘掉的原文不留在 settings/导出里
    items.append({"hashes": _token_hashes(item.get("content", "")), "at": _now()})
    items = items[-30:]
    store.set_setting(conn, user_id, "forgotten_v1", json.dumps(items, ensure_ascii=False))


def _scrub_summary(conn, user_id: str, forgotten_text: str) -> None:
    """把刚被忘掉的事从已有摘要里拿掉，避免下轮又从摘要里被说出来。"""
    s = get_summary(conn, user_id)
    if not s:
        return
    hashes = _token_hashes(forgotten_text)
    if not hashes:
        return
    spec = [{"hashes": hashes}]
    def keep(part: str) -> bool:
        return not _matches_forgotten(part, spec)
    content = s.get("content") or ""
    # 按句号/换行切句，尽量保留其它记忆
    pieces = re.split(r"(?<=[。！？；\n])", content)
    kept = "".join(p for p in pieces if keep(p)).strip()
    loops = [x for x in (s.get("open_loops") or []) if keep(x)]
    topics = s.get("topics") or []
    _save_summary(conn, user_id, int(s.get("up_to_turn_id") or 0), kept, topics, loops)


def forget_memory(conn, user_id: str, memory_id: str, reason: str = "用户要求忘记") -> bool:
    """统一的“忘掉”：删记忆 + 写忘掉标记 + 清洗摘要 + 取消待发提醒。

    网页删除和聊天里说“忘掉”都必须走这里，保证“之后不再提”不是一句空话。
    """
    from memory import store
    row = conn.execute("SELECT topic,content FROM memory_items WHERE id=? AND user_id=?",
                       (memory_id, user_id)).fetchone()
    if not row:
        return False
    store.delete_memory(conn, memory_id, user_id, reason)
    _add_forgotten(conn, user_id, {"topic": row["topic"], "content": row["content"]})
    try:
        _scrub_summary(conn, user_id, row["content"])
    except Exception:
        pass
    try:
        conn.execute("DELETE FROM p_outbox WHERE user_id=? AND status='queued' AND reason=?",
                     (user_id, f"event_reminder:{memory_id}"))
        conn.commit()
    except Exception:
        pass
    return True


def _transcript(turns: list[dict], forgotten: list[dict] | None = None) -> str:
    lines = []
    for t in turns:
        role = "他" if t.get("role") == "user" else "你"
        when = str(t.get("created_at") or "")[:16].replace("T", " ")
        text = _clean(t.get("content"), 350)
        if forgotten and _matches_forgotten(text, forgotten):
            pieces = re.split(r"(?<=[。！？；\n])", text)
            text = "".join(p for p in pieces if not _matches_forgotten(p, forgotten)).strip()
        if text:
            lines.append(f"[{when}] {role}：{text}")
    return "\n".join(lines)


SUMMARY_PROMPT = """你在帮知夏维护“你们之间的旧对话摘要”。只根据给定记录写，不补造事实。
输出 JSON：{"summary":"...","topics":["..."],"open_loops":["..."]}
要求：
- summary 120–260 字，用第二人称“他/你”的记录口吻或平实第三人称均可，但别写成知夏的回信。
- 保留：他的事实与变化、做的决定、你们的约定、还没下文的事、反复提到的主题；省略寒暄和重复。
- 不写心理诊断、不贴标签、不编造记录里没有的细节。
- topics 2–5 个（每个 2–8 字）；open_loops 0–3 条（每条 ≤30 字，明确是“还没下文/待确认”的事）。
- 只输出 JSON，不要 markdown。"""


def maybe_summarize(conn, user_id: str, latest_turn_id: int, *, force: bool = False) -> dict | None:
    """当旧对话超出最近窗口时，滚动更新摘要；失败不影响聊天。"""
    if not enabled():
        return None
    try:
        latest = int(latest_turn_id)
    except Exception:
        return None
    prev = get_summary(conn, user_id)
    prev_up = int(prev.get("up_to_turn_id") or 0) if prev else 0
    cutoff = latest - RECENT_KEEP
    if cutoff <= prev_up:
        return None
    rows = [dict(r) for r in conn.execute(
        "SELECT id,role,content,created_at FROM chat_turns WHERE user_id=? AND id>? AND id<=? ORDER BY id",
        (user_id, prev_up, cutoff))]
    if len(rows) < MIN_NEW_TURNS and not force:
        return None
    if not rows:
        return None
    old = prev.get("content", "") if prev else ""
    user = ""
    forgotten = get_forgotten(conn, user_id)
    if old:
        user += "【之前的摘要】\n" + old + "\n\n"
    if forgotten:
        user += "【注意】他明确要求忘掉过一些事；如果新增对话里还出现相关话题，不要写进摘要，也不要再提。\n\n"
    user += "【新增对话】\n" + _transcript(rows, forgotten) + "\n\n只输出 JSON。"
    try:
        raw = _call_llm([_msg("system", SUMMARY_PROMPT), _msg("user", user)],
                        max_tokens=500, temperature=0.2)
    except Exception:
        return None
    data = _parse_json(raw)
    content = _clean(data.get("summary"), 600)
    if len(content) < 8:
        # 模型偶尔返回纯文本；够短就把它当摘要，总比没有强
        plain = _clean(raw, 600)
        if len(plain) < 8:
            return None
        content = plain
    topics = [_clean(x, 12) for x in (data.get("topics") or []) if _clean(x, 12)][:5]
    loops = [_clean(x, 40) for x in (data.get("open_loops") or []) if _clean(x, 40)][:3]
    if forgotten:
        def safe(part: str) -> bool:
            return not _matches_forgotten(part, forgotten)
        content = "".join(p for p in re.split(r"(?<=[。！？；\n])", content) if safe(p)).strip()
        loops = [x for x in loops if safe(x)]
    _save_summary(conn, user_id, cutoff, content, topics, loops)
    return {"up_to_turn_id": cutoff, "content": content, "topics": topics, "open_loops": loops}


# ---------------------------------------------------------------- 上下文提示

def _relationship_line(conn, user_id: str, history: list[dict]) -> str:
    row = conn.execute("SELECT created_at FROM users WHERE id=?", (user_id,)).fetchone()
    first = None
    if row and row["created_at"]:
        first = str(row["created_at"])[:10]
    ev = conn.execute("SELECT MIN(occurred_at) AS m FROM events WHERE user_id=?", (user_id,)).fetchone()
    if ev and ev["m"]:
        e = str(ev["m"])[:10]
        if not first or e < first:
            first = e
    lines = []
    if first:
        try:
            days = max(1, (date.today() - date.fromisoformat(first)).days + 1)
            lines.append(f"今天是你和他说上话的第 {days} 天。")
        except ValueError:
            pass
    if history:
        last = history[-1].get("created_at") or ""
        try:
            dt = datetime.fromisoformat(str(last))
            now = datetime.now().astimezone()
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=now.tzinfo)
            gap = now - dt
            if gap.days >= 2:
                lines.append(f"上次聊天是 {gap.days} 天前。")
            elif gap.days == 1:
                lines.append("上次聊天是昨天。")
            elif gap.total_seconds() >= 6 * 3600:
                lines.append(f"上次聊天是约 {int(gap.total_seconds() // 3600)} 小时前。")
        except Exception:
            pass
    return " ".join(lines)


def _plan_note(conn, user_id: str) -> str:
    """眼下的计划：今天/本周/方向。只给她一个接话的底，不是让她汇报。"""
    bits: list[str] = []
    today = date.today()
    try:
        task = conn.execute(
            "SELECT title,status FROM daily_tasks WHERE user_id=? AND day=? ORDER BY rowid DESC LIMIT 1",
            (user_id, today.isoformat())).fetchone()
        if task and task["title"]:
            st = {"open": "还没做", "done": "已经做了", "rest": "今天不想动"}.get(task["status"], task["status"])
            bits.append(f"今天那件事：{task['title']}（{st}）")
        ws = (today - timedelta(days=today.weekday())).isoformat()
        wk = []
        for r in conn.execute(
                "SELECT title,status FROM week_items WHERE user_id=? AND week_start=? ORDER BY day_target, rowid",
                (user_id, ws)):
            if r["title"]:
                mark = "做了" if r["status"] == "done" else "还没做"
                wk.append(f"{r['title']}（{mark}）")
        if wk:
            bits.append("本周三件事：" + "；".join(wk))
        dirs = [r["name"] for r in conn.execute(
            "SELECT name FROM directions WHERE user_id=? AND status IN ('open','kept','adjusted') ORDER BY rowid",
            (user_id,)) if r["name"]]
        if dirs:
            bits.append("还没放下的方向：" + "、".join(dirs[:3]))
    except Exception:
        return ""
    return ("【你们眼下的计划（只作背景；他提到或接得上时再用，别逐条汇报）】\n" + "\n".join(bits)) if bits else ""


def context_note(conn, user_id: str, *, message: str, summary: dict | None,
                 history: list[dict], used_memories: list[dict] | None = None) -> str:
    """关系连续性 + 旧对话摘要 + 开放话题。只当上下文，不是给用户看的清单。"""
    parts: list[str] = []
    rel = _relationship_line(conn, user_id, history)
    if rel:
        parts.append("【你们的时间】" + rel)
    plan = _plan_note(conn, user_id)
    if plan:
        parts.append(plan)
    if summary and summary.get("content"):
        block = "【更早之前聊过的（只是你的记忆，不要照念）】\n" + summary["content"]
        loops = summary.get("open_loops") or []
        if loops:
            block += "\n当时还没下文的事：" + "；".join(loops)
        parts.append(block)
    if get_forgotten(conn, user_id):
        parts.append("他明确让你别再提某些旧事；如果他这轮没主动提起，就不要主动提，也不要追问。")
    return "\n\n".join(parts)
