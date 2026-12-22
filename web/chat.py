#!/usr/bin/env python3
"""对话跟进：接住用户第二句话，并把新信息写进记忆与 wiki。

两种后端：
- llm：OpenAI 兼容接口，配置在 .env（LLM_BASE_URL/LLM_API_KEY/LLM_MODEL）。
- rules：没有模型时的确定性追问，不问废话、不编事实。
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from datetime import datetime

import persona  # noqa: E402  同目录模块，web/ 已在 sys.path 上
import voice  # noqa: E402

UNAVAILABLE = voice.UNAVAILABLE

INDUSTRY_PROMPT = """把下面这条信息说给对方听，像你刷到时顺手发过去的一句。
- 一两句，不超过 40 个字。
- 带上出处和日期，说成"人社部今年九月的指引"这种，不要念文件名。
- 日期按给的日期说，别改写成"昨天""最近"；日期不确定就不说日期。
- 不要"刚看到一条""跟你对得上""分享给你"这种开头。
- 说清这条跟他有什么关系；说不清就只说事实。"""

LLM_BASE_URL = os.getenv("LLM_BASE_URL", "").rstrip("/")
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "")
LLM_TIMEOUT = int(os.getenv("LLM_TIMEOUT_SECONDS", "45"))
HISTORY_TURNS = int(os.getenv("CHAT_HISTORY_TURNS", "14"))
HISTORY_CHAR_BUDGET = int(os.getenv("CHAT_HISTORY_CHAR_BUDGET", "9000"))
HISTORY_ITEM_CHARS = int(os.getenv("CHAT_HISTORY_ITEM_CHARS", "1200"))

INTENTS = [
    ("decision", ["要不要", "该不该", "选哪个", "先接", "还是", "纠结", "犹豫"]),
    ("emotion", ["焦虑", "害怕", "不敢", "难受", "撑不住", "崩溃", "没信心", "慌", "怕"]),
    ("fact_update", ["我刚", "我拿到", "我拒了", "我决定", "我辞了", "我考了", "我投了", "面试"]),
    ("info_gap", ["不了解", "不知道", "查不到", "怎么看", "怎么判断"]),
]

SYSTEM_PROMPT = voice.SYSTEM_PROMPT + voice.UPDATE_PROTOCOL


def model_configured() -> bool:
    return bool(LLM_BASE_URL and LLM_MODEL)


def classify(message: str) -> str:
    text = message or ""
    for name, kws in INTENTS:
        if any(k in text for k in kws):
            return name
    return "general"


KB_HINTS = [
    (["焦虑", "不敢", "害怕", "慌", "没信心", "怕"], ["教练", "反馈"]),
    (["简历", "投递", "投简历", "投了", "没人回", "没有回", "石沉大海"], ["简历", "第一份工作"]),
    (["考公", "公务员", "编制", "国考", "省考"], ["国考", "应届"]),
    (["试用期", "转正", "实习"], ["试用期", "离职"]),
    (["辞退", "开除", "解雇", "赔偿", "补偿", "劳动合同", "社保", "公积金", "加班", "年假"],
     ["辞退", "劳动合同", "社保", "加班"]),
    (["竞业", "跳槽", "离职", "辞职"], ["竞业限制", "离职"]),
    (["工资", "薪资", "起薪", "涨薪"], ["工资", "起薪"]),
    (["晋升", "升职", "平台期"], ["晋升", "平台期"]),
    (["第一份工作", "毕业", "校招", "应届"], ["第一份工作", "应届"]),
]


def kb_keywords(message: str) -> list[str]:
    """把用户一句话映射成知识库关键词；找不到就用原句前 8 个字兜底。"""
    text = message or ""
    out: list[str] = []
    for trig, kws in KB_HINTS:
        if any(t in text for t in trig):
            out.extend(kws)
    if not out:
        # 没命中映射时交给语料锚定检索；kb_lookup 已关闭任意 2 字词匹配，
        # 所以泛泛的短句（“我今天那件事是什么”）不会再把无关卡召进来。
        # 少于 4 个字的碎片没有检索价值，直接空。
        out = [text.strip()[:24]] if len(text.strip()) >= 4 else []
    seen, uniq = set(), []
    for k in out:
        if k and k not in seen:
            seen.add(k)
            uniq.append(k)
    return uniq[:3]


def _call_llm(messages: list[dict]) -> str:
    payload = {
        "model": LLM_MODEL,
        "messages": messages,
        "temperature": 0.8,
        "enable_thinking": False,
        "max_tokens": 700,
    }
    req = urllib.request.Request(
        f"{LLM_BASE_URL}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json",
                 **({"Authorization": f"Bearer {LLM_API_KEY}"} if LLM_API_KEY else {})},
    )
    with urllib.request.urlopen(req, timeout=LLM_TIMEOUT) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return (data.get("choices") or [{}])[0].get("message", {}).get("content", "").strip()


def _context_block(constraints: list[dict], cards: list[dict], memories: list[dict]) -> str:
    import memory_agent as memory_mod

    lines = ["【用户现实条件】"]
    for c in constraints[:10]:
        label = memory_mod.CONSTRAINT_LABEL.get(c.get("key"), c.get("key"))
        lines.append(f"- {label}：{c.get('value')}")
    lines.append("")
    lines.append("【知识卡】")
    if cards:
        for c in cards[:4]:
            head = f"- [{c.get('evidence_level') or '未标级'}|{c.get('valid_from') or '无日期'}] {c.get('claim')}"
            srcs = c.get("sources") or []
            if srcs:
                s0 = srcs[0]
                head += f"（来源：{s0.get('source_name') or '未署名'} {s0.get('url') or ''}）"
            lines.append(head)
    else:
        lines.append("- 没有匹配的知识卡。不知道就说不知道，别编，也别说“证据不足”")
    lines.append("")
    lines.append("【你记得的旧事（只在接得上时自然提，不要逐条念）】")
    if memories:
        for m in memories[:8]:
            when = str(m.get("occurred_at") or "")[:10]
            kind = memory_mod.KIND_LABEL.get(m.get("kind") or "fact", "记忆")
            meta = " · ".join(x for x in (when, kind) if x)
            lines.append(f"- [{meta}] {m.get('topic')}：{m.get('content')}")
    else:
        lines.append("- 暂时没有更多旧事。不记得的就问，别编。")
    lines.append("")
    lines.append(memory_mod.MEMORY_RULES)
    return "\n".join(lines)


def strip_update_lines(reply: str) -> str:
    """「需要更新：…」是内部协议，不展示给用户。"""
    lines = [ln for ln in (reply or "").splitlines() if "需要更新" not in ln]
    return "\n".join(lines).strip()


def _extract_updates(reply: str) -> list[dict]:
    """从模型回复里抓「需要更新：字段=值」，一行里多个用；分隔也支持。"""
    out = []
    for line in (reply or "").splitlines():
        if "需要更新" not in line:
            continue
        body = line.split("需要更新", 1)[1].lstrip(":： ")
        for chunk in re.split(r"[；;，,]", body):
            m = re.match(r"\s*([a-zA-Z_]+)\s*=\s*(.+?)\s*$", chunk)
            if m and m.group(2).strip():
                out.append({"key": m.group(1).strip(), "value": m.group(2).strip()})
    return out


RULES_NEXT = {
    "decision": "先把它拆成两条可验证的事实：①这个选项的硬条件你满不满足；②你的缓冲能撑几个月。这两条不清楚，讨论「选哪个」没有意义。",
    "emotion": "先不急着做决定。把「最坏会怎样」写出来一行：如果这个选择失败，你损失什么、还能不能退回。写完通常就没那么慌。",
    "fact_update": "这条信息会改变判断。我把它记下来，同时确认：它有没有让某个方向直接不可行？",
    "info_gap": "先不猜。我们把缺的那条信息写成可查的问题，再决定去哪查、问谁。",
    "general": "把这句话落到一个具体动作上：这周你能做的最小一步是什么？",
}


def rule_reply(message: str, constraints: list[dict], cards: list[dict]) -> str:
    """没有模型时的兜底：说人话，不用小标题，结尾带 if-then。"""
    intent = classify(message)
    buffer = next((c["value"] for c in constraints if c.get("key") == "economic_buffer_months"), "")
    claim = (cards[0].get("claim") if cards else "") or ""
    return voice.fallback_text(intent, buffer=buffer, claim=claim)


def build_messages(message: str, *, constraints: list[dict], cards: list[dict],
                   memories: list[dict], history: list[dict], style_hint: str = "",
                   context_note: str = "") -> list[dict]:
    """拼模型输入。流式与非流式共用，避免两条链路的提示词走偏。"""
    msgs = [{"role": "system", "content": persona.PERSONA + "\n\n" + SYSTEM_PROMPT},
            {"role": "system", "content": persona.today_block()}]
    if style_hint:
        # 贴着对方自己的说话方式；语气可以让步，判断和边界不让步
        style_msg = (
            "【对方平时的说话习惯，仅供参考】" + style_hint +
            "\n照旧说人话：不用小标题、不列点、不复述他的话。"
            "拿不准就说拿不准，别用「证据不足」这种词。"
        )
        msgs.append({"role": "system", "content": style_msg})
    msgs.append({"role": "system", "content": _context_block(constraints, cards, memories)})
    if context_note:
        msgs.append({"role": "system", "content": context_note})
    # 按条数 + 字符预算取最近历史：短对话保持原样，长消息/长对话不会把 prompt 撑爆
    picked: list[dict] = []
    used_chars = 0
    for h in reversed(history[-HISTORY_TURNS:]):
        content = str(h.get("content", ""))[:HISTORY_ITEM_CHARS]
        if picked and used_chars + len(content) > HISTORY_CHAR_BUDGET:
            break
        picked.append({"role": "assistant" if h.get("role") == "mentor" else "user",
                       "content": content})
        used_chars += len(content)
    picked.reverse()
    for h in picked:
        msgs.append(h)
    msgs.append({"role": "user", "content": message})
    return msgs


def compose_industry_line(claim: str, source: str = "", when: str = "") -> str:
    """把知识卡说成人话；模型不可用时返回空串，由调用方兜底。"""
    if not model_configured():
        return ""
    msgs = [{"role": "system", "content": persona.PERSONA + "\n\n" + INDUSTRY_PROMPT},
            {"role": "user", "content": f"信息：{claim}\n出处：{source or '知识库'}\n日期：{when or '未标日期'}"}]
    try:
        return voice.sanitize(_call_llm(msgs)).strip()
    except Exception:
        return ""


def respond(message: str, *, constraints: list[dict], cards: list[dict],
            memories: list[dict], history: list[dict], allow_model: bool = True,
            style_hint: str = "", context_note: str = "") -> dict:
    """返回 {reply, mode, updates}。模型不可用时明确说不可用，不做本地兜底。"""
    if not model_configured():
        return {"reply": voice.UNAVAILABLE, "mode": "unavailable",
                "updates": [], "error": "model not configured"}
    if not allow_model:
        return {"reply": voice.UNAVAILABLE, "mode": "unavailable",
                "updates": [], "error": "quota exhausted"}
    try:
        msgs = build_messages(message, constraints=constraints, cards=cards,
                              memories=memories, history=history, style_hint=style_hint,
                              context_note=context_note)
        reply = _call_llm(msgs)
        if reply:
            return {"reply": voice.sanitize(strip_update_lines(reply)), "mode": "llm",
                    "updates": _extract_updates(reply)}
        return {"reply": voice.UNAVAILABLE, "mode": "unavailable",
                "updates": [], "error": "empty reply"}
    except Exception as exc:  # 网络/鉴权/超时：如实告知，不拿规则话术顶
        return {"reply": voice.UNAVAILABLE, "mode": "unavailable",
                "updates": [], "error": str(exc)[:200]}


KNOWN_KEYS = {
    "status", "education", "major", "city_tier", "economic_buffer_months",
    "family_dependency", "city_lock", "fresh_grad", "offers", "exam_track",
}
_AMBIGUOUS = ("/", "或", "？", "?", "待定", "不确定", "未知", "未填", "是否", "视情况")
# 模型常把字段名当值写回来，这类占位值一律不落库
_FIELD_NOUNS = {
    "status": {"状态", "当前状态", "就业状态"},
    "education": {"学历", "最高学历"},
    "major": {"专业", "所学专业", "专业方向"},
    "city_tier": {"城市", "城市等级"},
    "economic_buffer_months": {"缓冲", "经济缓冲", "存款"},
    "family_dependency": {"家庭", "家庭经济"},
    "city_lock": {"地域", "地域限制"},
    "fresh_grad": {"应届", "应届身份"},
    "offers": {"offer", "offers", "在手 offer"},
    "exam_track": {"考公", "考公进度", "公务员"},
}

# 受控字段：值必须落在已知选项里，否则不写（避免自由文本覆盖结构化档案）
_CONTROLLED = {
    "status": {"在读将毕业", "毕业未就业", "在职想换", "备考公务员", "备考研究生",
               "在读，半年内毕业", "已毕业，尚未就业", "在职，想看机会"},
    "education": {"专科", "普通本科", "普通本科（二本/三本）", "本科", "本科（普通院校）",
                  "双一流", "双一流/985/211", "硕士", "硕士及以上", "高中及以下", "在读"},
    "economic_buffer_months": {"1", "3", "6", "12", "不到1个月", "1-3个月", "3-6个月", "6个月以上"},
    "family_dependency": {"不需出钱", "需每月补贴家里", "需照顾家人", "家里可支持",
                          "需要我每月补贴家里", "各自独立，互不补贴", "家里能支持我一段时间"},
    "fresh_grad": {"应届身份在", "应届身份快到期", "已非应届", "不确定",
                   "有效，尚未使用", "半年内到期", "已失效"},
    "offers": {"0", "1", "2", "3", "0个", "1个", "2个", "3个", "3个及以上", "一个都没有"},
    "exam_track": {"在考虑", "认真备考", "考过未上岸", "不考虑", "已进面",
                   "未开始，只在考虑", "正在备考"},
}

# 模型爱写的占位词
_PLACEHOLDER_HINTS = ("具体", "名称", "待补", "待确认", "未知", "填写", "XX", "xx",
                      "未提供", "暂无", "不详", "没提供")
_PLACEHOLDER_EXACT = {"无", "没有", "空", "略", "同上"}


def _norm_opt(text: str) -> str:
    return str(text or "").replace(" ", "").replace("　", "").strip()


def _intake_options() -> dict[str, list[str]]:
    """建档卡片的选项就是受控字段的合法取值。

    之前这里手抄了一份白名单，和 intake 的选项表各自演化：建档时能选的
    「本科（双一流 / 985 / 211）」在对话里写回时被 "／" 判成含糊而拒掉，
    用户看到的是"她明明听懂了却没记住"。现在只有一份来源。
    """
    import intake  # 局部导入：chat 被 intake 依赖的场景下避免循环

    keys = {
        "status": "status", "education": "education", "buffer": "economic_buffer_months",
        "family": "family_dependency", "fresh": "fresh_grad", "offers": "offers",
        "exam": "exam_track", "city": "city_tier",
    }
    out: dict[str, list[str]] = {}
    for card in intake.QUICK_CARDS:
        key = keys.get(card.get("id", ""), card.get("id", ""))
        values = [o["label"] for o in card.get("options", []) if o.get("label")]
        if values:
            out[key] = values
    return out


INTAKE_OPTIONS = _intake_options()


def is_safe_update(key: str, value: str) -> bool:
    """只接受明确、简短、已知字段的更新；模棱两可的一律不写。"""
    if key not in KNOWN_KEYS:
        return False
    if not value:
        return False
    if key in _CONTROLLED:
        # 先认建档原值再谈长度：建档选项里有「本科（双一流 / 985 / 211）」
        # 这类 17 字的值，长度门槛不能把它挡在外面。
        norm0 = value.replace(" ", "").replace("　", "")
        if norm0 in {_norm_opt(v) for v in INTAKE_OPTIONS.get(key, ())}:
            return True
    if len(value) > 12:
        return False
    if value.strip() in _FIELD_NOUNS.get(key, set()):
        return False  # 把字段名当值写回来，等于没填
    if value.strip() in _PLACEHOLDER_EXACT:
        return False
    if any(h in value for h in _PLACEHOLDER_HINTS):
        return False  # 占位词
    if key in _CONTROLLED:
        # 受控字段：先认建档原值（这里不做含糊词过滤，否则「双一流 / 985 / 211」
        # 会被 "／" 判成含糊，用户会以为她没记住），再退兼容白名单。
        norm = value.replace(" ", "").replace("　", "")
        known = {_norm_opt(v) for v in INTAKE_OPTIONS.get(key, ())}
        if norm in known:
            return True
        if norm not in _CONTROLLED[key]:
            return False  # 既不是建档选项，也不在兼容白名单里：自由描述不写
    return not any(tok in value for tok in _AMBIGUOUS)


def apply_updates(store, conn, user_id: str, updates: list[dict], event_id: str) -> dict:
    """明确的更新直接写；模棱两可的只作为待确认建议返回，不落库。"""
    applied, pending = [], []
    for u in updates:
        key, val = u.get("key", "").strip(), str(u.get("value", "")).strip()
        if not key or not val:
            continue
        if is_safe_update(key, val):
            store.set_constraint(conn, user_id, key, val, evidence_event_id=event_id)
            applied.append({"key": key, "value": val})
        else:
            pending.append({"key": key, "value": val})
    return {"applied": applied, "pending": pending}


DECISION_PROMPT = """你是就业决策的助手。只用给定证据回答，不许补造数字。

## 输出格式（严格三段，不要多写）
### 结论
一句话。有证据就下判断；没有就写"证据不足"，并说明缺哪条证据才能判断。
### 依据
- 逐条列，每条后面标证据等级（E1–E5）。没有依据就写"无"。
### 下一步
- 2 条以内，具体到今天或这周能做完，可验证。

## 约束
- 不许承诺"一定上岸/一定拿到 offer"。
- 不许给性格标签或心理诊断。
- 出现自伤或危机信号，停止分析，提示 12356。
- 不同等级证据冲突时，把冲突写出来，不要取平均。
"""


def decision_draft(question: str, *, cards: list[dict], constraints: list[dict]) -> dict | None:
    """用模型写决策草案；模型不可用时返回 None，由模板兜底。"""
    if not model_configured():
        return None
    ev = []
    for c in cards[:5]:
        ev.append(f"[{c.get('evidence_level')}] {c.get('claim')}"
                  f"（来源：{(c.get('sources') or [{}])[0].get('source_name') or '未标注'}）")
    cons = "；".join(f"{c['key']}={c['value']}" for c in constraints[:10]) or "未提供"
    user = (f"用户的问题：{question}\n\n"
            f"用户已知的硬条件：{cons}\n\n"
            f"可用证据：\n" + ("\n".join(ev) if ev else "（无）"))
    msgs = [{"role": "system", "content": DECISION_PROMPT},
            {"role": "user", "content": user}]
    # 冷启动或网络抖动会失败一次，重试一次再退回模板
    for attempt in range(2):
        try:
            reply = _call_llm(msgs)
        except Exception:
            reply = ""
        if reply:
            return _parse_sections(reply)
    return None


def _parse_sections(text: str) -> dict:
    """把三段式文本拆成字典。"""
    out = {"结论": "", "依据": "", "下一步": ""}
    cur = None
    for line in (text or "").splitlines():
        t = line.strip().lstrip("#").strip()
        if t.startswith("结论"):
            cur = "结论"; out["结论"] = t[2:].strip("：: ") if len(t) > 2 else ""
            continue
        if t.startswith("依据"):
            cur = "依据"; out["依据"] = t[2:].strip("：: ") if len(t) > 2 else ""
            continue
        if t.startswith("下一步"):
            cur = "下一步"; out["下一步"] = t[3:].strip("：: ") if len(t) > 3 else ""
            continue
        if cur:
            out[cur] = (out[cur] + "\n" + line).strip()
    return out


# ---------------------------------------------------------------- 危机兜底
# 只靠提示词不够：模型可能漏、可能被绕过。命中就先给资源，不做分析。

# 硬信号：明确指向伤害自己，直接给资源和路径，不做任何分析
CRISIS_HARD = [
    "自杀", "不想活", "活不下去", "结束生命", "结束自己", "自残", "割腕",
    "跳楼", "跳河", "安眠药", "一了百了", "没有活下去的意义", "不想存在",
    "死了算了", "想吃药睡过去",
]

# 软信号：常见口语夸张，先探一句，别一上来就上纲上线
CRISIS_SOFT = ["想死", "去死", "难受到不行", "撑不下去", "活着没意思", "消失算了"]

CRISIS_REPLY = """### 先说这一句
你刚才的话我认真接住了。不管现在多难，先把这一刻过完。

### 现在可以做的
- 如果手边有任何可能伤害自己的东西，先放远一点，或者交给身边的人。
- 打 **12356**（全国心理援助热线），24 小时有人接。说不出口就只说"我需要人陪我说说话"。
- 如果已经有过具体的动作或计划，直接去最近医院的**心理科/急诊**，或者拨 **120**。

### 我这边
工作、考公、offer 这些，今天都先放着。等你缓过来，我们再一件一件来。你愿意的话，跟我说说现在什么感觉就行，我不分析、不给建议。"""


SOFT_REPLY = """这句话我听到了。

如果你说的只是累到极点那种说法，那我陪你在这儿待一会儿，工作的事今天先不提。

如果你是真的有过伤害自己的念头，哪怕只是一闪而过，请打 **12356**，24 小时有人接；也可以直接去最近医院的心理科。"""


def detect_crisis(message: str) -> str | None:
    """返回 'hard' / 'soft' / None。"""
    t = (message or "").strip()
    if not t:
        return None
    if any(p in t for p in CRISIS_HARD):
        return "hard"
    if any(p in t for p in CRISIS_SOFT):
        return "soft"
    return None


def crisis_reply(level: str = "hard") -> dict:
    return {"reply": CRISIS_REPLY if level == "hard" else SOFT_REPLY,
            "mode": "crisis", "level": level, "updates": [], "crisis": True}

STREAM_DONE = "[DONE]"


def _call_llm_stream(messages: list[dict]):
    """逐块产出模型输出。网关已支持 SSE；失败时由调用方退回规则。"""
    payload = {
        "model": LLM_MODEL,
        "messages": messages,
        "temperature": 0.8,
        "enable_thinking": False,
        "max_tokens": 700,
        "stream": True,
    }
    req = urllib.request.Request(
        f"{LLM_BASE_URL}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json",
                 "Accept": "text/event-stream",
                 **({"Authorization": f"Bearer {LLM_API_KEY}"} if LLM_API_KEY else {})},
    )
    with urllib.request.urlopen(req, timeout=LLM_TIMEOUT) as resp:
        for raw in resp:
            line = raw.decode("utf-8", "ignore").strip()
            if not line.startswith("data:"):
                continue
            chunk = line[5:].strip()
            if not chunk or chunk == STREAM_DONE:
                if chunk == STREAM_DONE:
                    break
                continue
            try:
                obj = json.loads(chunk)
            except json.JSONDecodeError:
                continue
            choices = obj.get("choices") or []
            if not choices:
                continue
            piece = (choices[0].get("delta") or {}).get("content") or ""
            if piece:
                yield piece


PUSH_INTERVAL = 0.12   # 快照推送的最小间隔，避免每个 token 都发一帧


def _visible_text(raw: str) -> str:
    """从"已经收到的原文"里算出"现在可以给用户看的文本"。

    规则：
    - 成行的内容一律过 voice.sanitize（去小标题、去证据编号、去内部词）；
    - 未成行的尾巴：以「需要」开头的是协议行，留着不展示；
      以 # 开头的是可能的标题，等成行再判断；其余尾巴立刻可见。
    这样首字不必等到第一个换行才出现。
    """
    lines = raw.split("\n")
    complete, tail = lines[:-1], (lines[-1] if lines else "")
    out = [voice.sanitize(line) for line in complete]
    stripped = tail.strip()
    if stripped and not stripped.startswith("需要") and not stripped.startswith("#"):
        out.append(voice.sanitize(tail))
    text = "\n".join(x for x in out if x is not None)
    return text.strip()


def respond_stream(message: str, *, constraints: list[dict], cards: list[dict],
                   memories: list[dict], history: list[dict], style_hint: str = "",
                   context_note: str = ""):
    """流式版本：随时推送"当前可见全文"快照，最后给完整结果。

    推全文而不是增量：这样清洗（sanitize）可以在每一帧重新作用于整段文本，
    永远和最终结果一致，客户端也只需要整体替换，不会出现半截句子残留。
    """
    if not model_configured():
        yield {"text": voice.UNAVAILABLE}
        yield {"done": True, "reply": voice.UNAVAILABLE, "mode": "unavailable", "updates": []}
        return
    msgs = build_messages(message, constraints=constraints, cards=cards,
                          memories=memories, history=history, style_hint=style_hint,
                          context_note=context_note)
    raw_parts: list[str] = []
    last_push = 0.0
    sent = ""
    for piece in _call_llm_stream(msgs):
        raw_parts.append(piece)
        now = time.monotonic()
        visible = _visible_text("".join(raw_parts))
        if visible != sent and (now - last_push) >= PUSH_INTERVAL:
            last_push = now
            sent = visible
            yield {"text": visible}
    raw = "".join(raw_parts)
    final = _visible_text(raw)
    if final != sent:
        yield {"text": final}
    yield {"done": True, "reply": final, "mode": "llm", "updates": _extract_updates(raw)}
