#!/usr/bin/env python3
"""15 题建档：用户只回答问题，系统自动落库。

设计约束：
- 题目全部可选（除最后一题一句话），不要求用户填写内部字段。
- 画像只给区间 + 证据，不给标签；区间是初值，需后续对话校准。
- 方向假设是结构性选项，证据状态必须如实标注；没有证据就说没有。
"""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from typing import Any

# ---------------------------------------------------------------- 题库

QUESTIONS: list[dict[str, Any]] = [
    {
        "id": "status", "group": "现状", "q": "你现在是什么状态？",
        "why": "决定入口：校招、社招、考公还是继续读书。",
        "options": [
            {"v": "student", "label": "还在读书，快毕业"},
            {"v": "unemployed", "label": "已毕业，还没定下来"},
            {"v": "employed", "label": "已工作，想换"},
            {"v": "exam_civil", "label": "在备考公务员/事业单位"},
            {"v": "exam_grad", "label": "在备考研究生"},
        ],
    },
    {
        "id": "education", "group": "现状", "q": "你的最高学历？",
        "why": "很多岗位和考试有学历硬门槛，先卡这一层。",
        "options": [
            {"v": "college", "label": "专科"},
            {"v": "bachelor_ordinary", "label": "普通本科（二本/三本）"},
            {"v": "bachelor_good", "label": "一本，但不是双一流"},
            {"v": "bachelor_top", "label": "双一流 / 985 / 211"},
            {"v": "master", "label": "硕士及以上"},
        ],
    },
    {
        "id": "major", "group": "现状", "q": "你的专业大致属于哪类？",
        "why": "专业决定可报考岗位和专业壁垒，不是兴趣问题。",
        "options": [
            {"v": "liberal", "label": "文科（中文/历史/法学/教育等）"},
            {"v": "stem", "label": "理工科"},
            {"v": "business", "label": "商科（经管/会计/金融）"},
            {"v": "medical", "label": "医学/药学/护理"},
            {"v": "art", "label": "艺术/设计/传媒"},
            {"v": "other", "label": "其他"},
        ],
    },
    {
        "id": "city", "group": "现状", "q": "你现在主要在哪类城市？",
        "why": "同样的背景，不同城市的岗位密度差很多。",
        "options": [
            {"v": "tier1", "label": "一线（北上广深）"},
            {"v": "newtier1", "label": "新一线（杭州/成都/武汉等）"},
            {"v": "tier2", "label": "二线"},
            {"v": "tier3", "label": "三四线"},
            {"v": "county", "label": "县城/乡镇"},
        ],
    },
    {
        "id": "buffer", "group": "约束", "q": "不工作的话，你的钱能撑多久？",
        "why": "缓冲决定你能承担多长的空窗和备考，不是意志力问题。",
        "options": [
            {"v": "m0", "label": "基本撑不住，一个月内要有收入"},
            {"v": "m1_3", "label": "1–3 个月"},
            {"v": "m3_6", "label": "3–6 个月"},
            {"v": "m6p", "label": "6 个月以上"},
        ],
    },
    {
        "id": "family", "group": "约束", "q": "家里对你的经济期待是？",
        "why": "需要补贴家里时，先就业的压力通常大于“选对”。",
        "options": [
            {"v": "none", "label": "不需要我出钱"},
            {"v": "support", "label": "需要我每月补贴家里"},
            {"v": "care", "label": "需要我照顾家人（时间/精力）"},
            {"v": "backed", "label": "家里还能支持我一段时间"},
        ],
    },
    {
        "id": "lock", "group": "约束", "q": "地域上有限制吗？",
        "why": "地域锁定会直接砍掉一半选项，必须先说清。",
        "options": [
            {"v": "free", "label": "没有，去哪都行"},
            {"v": "hometown", "label": "希望回老家/本省"},
            {"v": "fixed", "label": "必须留在某个城市"},
            {"v": "abroad", "label": "考虑出国/境外"},
        ],
    },
    {
        "id": "fresh", "group": "约束", "q": "你的应届身份还在吗？",
        "why": "应届身份决定校招和部分岗位能不能报，过期不补。",
        "options": [
            {"v": "yes", "label": "在，还没交过社保"},
            {"v": "expiring", "label": "快到期了"},
            {"v": "no", "label": "已经不是应届"},
            {"v": "unknown", "label": "不确定"},
        ],
    },
    {
        "id": "offers", "group": "现状", "q": "你手里现在有几个 offer？",
        "why": "有 offer 和没 offer，是完全不同的问题。",
        "options": [
            {"v": "0", "label": "一个都没有"},
            {"v": "1", "label": "1 个"},
            {"v": "2", "label": "2 个"},
            {"v": "3p", "label": "3 个及以上"},
        ],
    },
    {
        "id": "exam", "group": "现状", "q": "考公/考编这件事，你在什么位置？",
        "why": "这是最常见的一条分叉，不能假装它不存在。",
        "options": [
            {"v": "preparing", "label": "在认真备考"},
            {"v": "considering", "label": "在考虑，还没开始"},
            {"v": "tried", "label": "考过，没上岸"},
            {"v": "no", "label": "不考虑"},
        ],
    },
    {
        "id": "speed", "group": "决策风格", "q": "最近一次重要决定，你花了多久？",
        "why": "决策速度影响建议的节奏：给你三天还是一周。",
        "options": [
            {"v": "same_day", "label": "当天就定了"},
            {"v": "week", "label": "一周内"},
            {"v": "month", "label": "拖了一个月左右"},
            {"v": "longer", "label": "更久"},
            {"v": "stuck", "label": "到现在还没定"},
        ],
    },
    {
        "id": "uncertainty", "group": "风险", "q": "面对不确定，你更像哪种？",
        "why": "决定建议是“先试再说”还是“先想清楚”。",
        "options": [
            {"v": "try", "label": "先做起来，边做边改"},
            {"v": "think", "label": "想清楚再动"},
            {"v": "avoid", "label": "尽量不动，怕出错"},
        ],
    },
    {
        "id": "influence", "group": "社会参照", "q": "家里/同辈的意见对你影响多大？",
        "why": "影响大时，建议必须把“怎么跟家里说”写进去。",
        "options": [
            {"v": "high", "label": "很大，基本要听"},
            {"v": "mid", "label": "会参考，但自己定"},
            {"v": "low", "label": "基本不听"},
        ],
    },
    {
        "id": "regret", "group": "风险", "q": "你更怕哪种后悔？",
        "why": "怕错过和怕做错，对应完全不同的行动建议。",
        "options": [
            {"v": "miss", "label": "怕错过机会"},
            {"v": "wrong", "label": "怕做错选择"},
        ],
    },
    {
        "id": "focus", "group": "诉求", "q": "用一句话说，你现在最想解决什么？",
        "why": "这句话决定先聊哪件事。",
        "type": "text",
        "placeholder": "例：先接这个 offer，还是全职考公",
    },
]

# ---------------------------------------------------------------- 评分表

# 每维用 [低, 高] 区间表示；分数越高表示该维越强/越偏右。
RISK_MAP = {"try": (0.55, 0.75), "think": (0.35, 0.55), "avoid": (0.15, 0.35)}
TIME_MAP = {"m0": (0.1, 0.3), "m1_3": (0.25, 0.45), "m3_6": (0.45, 0.65), "m6p": (0.6, 0.85)}
EFFICACY_MAP = {"0": (0.2, 0.4), "1": (0.4, 0.6), "2": (0.55, 0.75), "3p": (0.65, 0.85)}
STYLE_MAP = {"same_day": (0.65, 0.85), "week": (0.45, 0.65), "month": (0.3, 0.5),
             "longer": (0.15, 0.35), "stuck": (0.05, 0.25)}
SOCIAL_MAP = {"high": (0.6, 0.85), "mid": (0.35, 0.6), "low": (0.1, 0.35)}
REVERSIBILITY_MAP = {"try": (0.6, 0.85), "think": (0.35, 0.6), "avoid": (0.1, 0.35)}

DIM_LABEL = {
    "risk": "风险承受", "time": "时间偏好", "efficacy": "自我效能",
    "style": "决策风格", "social": "社会参照", "reversibility": "可逆性",
}

BUFFER_MONTHS = {"m0": "1", "m1_3": "3", "m3_6": "6", "m6p": "12"}
FAMILY_LABEL = {"none": "不需要出钱", "support": "需每月补贴家里",
                "care": "需照顾家人", "backed": "家里可支持"}
LOCK_LABEL = {"free": "无地域限制", "hometown": "希望回老家/本省",
              "fixed": "必须留某城", "abroad": "考虑出国/境外"}
FRESH_LABEL = {"yes": "应届身份在", "expiring": "应届身份快到期",
               "no": "已非应届", "unknown": "应届身份不确定"}
EXAM_LABEL = {"preparing": "认真备考", "considering": "在考虑", "tried": "考过未上岸", "no": "不考虑"}

STATUS_LABEL = {"student": "在读将毕业", "unemployed": "毕业未就业",
                "employed": "在职想换", "exam_civil": "备考公务员",
                "exam_grad": "备考研究生"}
EDU_LABEL = {"college": "专科", "bachelor_ordinary": "普通本科（二本/三本）",
             "bachelor_good": "一本（非双一流）", "bachelor_top": "双一流/985/211",
             "master": "硕士及以上"}
MAJOR_LABEL = {"liberal": "文科", "stem": "理工科", "business": "商科",
               "medical": "医学/药学/护理", "art": "艺术/设计/传媒", "other": "其他"}
CITY_LABEL = {"tier1": "一线", "newtier1": "新一线", "tier2": "二线",
              "tier3": "三四线", "county": "县城/乡镇"}
OFFERS_LABEL = {"0": "0 个", "1": "1 个", "2": "2 个", "3p": "3 个及以上"}


def _pick(answers: dict, key: str, mapping: dict, default):
    return mapping.get(str(answers.get(key, "")), default)


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def score_profile(answers: dict) -> dict[str, dict]:
    """把答案映射成六维区间；每维带来源题目，便于用户追问“凭什么是这个”。"""
    risk_lo, risk_hi = _pick(answers, "uncertainty", RISK_MAP, (0.3, 0.5))
    if answers.get("regret") == "miss":          # 怕错过 → 更愿意承受风险
        risk_lo, risk_hi = min(0.95, risk_lo + 0.1), min(0.95, risk_hi + 0.1)
    elif answers.get("regret") == "wrong":
        risk_lo, risk_hi = max(0.05, risk_lo - 0.1), max(0.05, risk_hi - 0.1)

    time_lo, time_hi = _pick(answers, "buffer", TIME_MAP, (0.3, 0.5))
    if answers.get("family") == "support":
        time_lo, time_hi = max(0.05, time_lo - 0.15), max(0.05, time_hi - 0.15)

    eff_lo, eff_hi = _pick(answers, "offers", EFFICACY_MAP, (0.3, 0.5))
    if answers.get("speed") in ("same_day", "week"):
        eff_lo, eff_hi = min(0.95, eff_lo + 0.05), min(0.95, eff_hi + 0.05)

    style_lo, style_hi = _pick(answers, "speed", STYLE_MAP, (0.35, 0.55))
    social_lo, social_hi = _pick(answers, "influence", SOCIAL_MAP, (0.3, 0.5))
    rev_lo, rev_hi = _pick(answers, "uncertainty", REVERSIBILITY_MAP, (0.3, 0.5))

    raw = {
        "risk": (risk_lo, risk_hi, ["uncertainty", "regret"]),
        "time": (time_lo, time_hi, ["buffer", "family"]),
        "efficacy": (eff_lo, eff_hi, ["offers", "speed"]),
        "style": (style_lo, style_hi, ["speed"]),
        "social": (social_lo, social_hi, ["influence"]),
        "reversibility": (rev_lo, rev_hi, ["uncertainty"]),
    }
    out = {}
    for dim, (lo, hi, sources) in raw.items():
        lo, hi = max(0.0, min(1.0, round(lo, 2))), max(0.0, min(1.0, round(hi, 2)))
        if lo > hi:
            lo, hi = hi, lo
        out[dim] = {"low": lo, "high": hi, "evidence_from": sources}
    return out


def derive_constraints(answers: dict) -> list[dict]:
    items = [
        {"key": "status", "value": STATUS_LABEL.get(answers.get("status", ""), "未填")},
        {"key": "education", "value": EDU_LABEL.get(answers.get("education", ""), "未填")},
        {"key": "major", "value": MAJOR_LABEL.get(answers.get("major", ""), "未填")},
        {"key": "city_tier", "value": CITY_LABEL.get(answers.get("city", ""), "未填")},
        {"key": "economic_buffer_months", "value": BUFFER_MONTHS.get(answers.get("buffer", ""), "未填")},
        {"key": "family_dependency", "value": FAMILY_LABEL.get(answers.get("family", ""), "未填")},
        {"key": "city_lock", "value": LOCK_LABEL.get(answers.get("lock", ""), "未填")},
        {"key": "fresh_grad", "value": FRESH_LABEL.get(answers.get("fresh", ""), "未填")},
        {"key": "offers", "value": OFFERS_LABEL.get(answers.get("offers", ""), "未填")},
        {"key": "exam_track", "value": EXAM_LABEL.get(answers.get("exam", ""), "未填")},
    ]
    return items


# ---------------------------------------------------------------- 方向假设

def _kb_lookup(kb_lookup, keyword: str, limit: int = 2) -> list[dict]:
    try:
        rows = kb_lookup(keyword, limit) or []
    except Exception:
        return []
    out = []
    for r in rows:
        out.append({"id": r.get("id"), "claim": r.get("claim"),
                    "type": r.get("card_type"), "level": r.get("evidence_level"),
                    "valid_from": r.get("valid_from")})
    return out


def _q(answers: dict, keyword_fn, kb_lookup, limit: int = 3) -> list[dict]:
    """按关键词检索，并按相关性排序。

    规则：
    1. 卡片正文必须命中至少一个关键词，否则丢弃（避免检索噪声进依据）；
    2. 命中关键词越多分越高；证据等级 E1/E2 加分；
    3. 同一来源只保留一张，避免依据看起来重复。
    """
    kws = [k for k in keyword_fn if k]
    scored: dict[str, tuple[int, dict]] = {}
    for kw in kws:
        for card in _kb_lookup(kb_lookup, kw, limit) or []:
            cid = card.get("id")
            if not cid:
                continue
            text = str(card.get("claim", ""))
            hits = sum(1 for k in kws if k in text)
            if hits == 0:
                continue
            score = hits * 10
            level = str(card.get("level") or card.get("evidence_level") or "")
            if level.startswith("E1"):
                score += 3
            elif level.startswith("E2"):
                score += 2
            if cid in scored:
                score = max(score, scored[cid][0])
            scored[cid] = (score, card)

    ranked = sorted(scored.values(), key=lambda x: -x[0])
    out, sources = [], set()
    for _, card in ranked:
        src = card.get("source_id") or card.get("source") or card.get("id")
        if src in sources:
            continue
        sources.add(src)
        out.append(card)
        if len(out) >= 3:
            break
    return out


def build_directions(answers: dict, kb_lookup) -> list[dict]:
    """3 个方向：由约束推导，证据来自知识库；没有证据就明确写“不足”。"""
    status = answers.get("status", "")
    exam = answers.get("exam", "")
    offers = answers.get("offers", "0")
    fresh = answers.get("fresh", "")
    buffer_m = int(BUFFER_MONTHS.get(answers.get("buffer", ""), "0") or 0)
    major = answers.get("major", "")
    has_offer = offers in ("1", "2", "3p")

    dirs: list[dict] = []

    # 方向 1：取决于手里有没有 offer
    if has_offer:
        dirs.append({
            "name": "先接住眼前的 offer，再谈优化",
            "fit": f"手里已有 {OFFERS_LABEL.get(offers, offers)} offer，缓冲 {buffer_m or '未知'} 个月",
            "first_step": "把这份 offer 的试用期、转正条件、违约金、离职提前几天写成一行事实",
            "window": "offer 答复截止日前",
            "cost": "放弃其他可能性；试用期内换岗成本较低",
            "reversible": "半可逆",
            "exit": "入职 3 个月内持续出现角色不清、无人带、学不到东西，启动换岗评估",
            "evidence": _q(answers, ["试用期", "竞业限制", "离职"], kb_lookup),
        })
    else:
        dirs.append({
            "name": "先扩大投递面，用真实反馈校准方向",
            "fit": f"还没有 offer；{MAJOR_LABEL.get(major, '专业')}背景，需要先拿到市场信号",
            "first_step": "本周投 5 个不同梯度的岗位，记录每一份的反馈类型（无回复/拒/面）",
            "window": "校招或社招窗口期内，通常 4–8 周",
            "cost": "时间成本为主，金钱成本低",
            "reversible": "可逆",
            "exit": "连续 20 份无任何面试反馈，说明简历或方向有问题，先修简历再投",
            # 知识库目前没有「投递量—回复率」的直接数据，这里不硬凑
            "evidence": _q(answers, ["投递量", "回复率"], kb_lookup),
        })

    # 方向 2：考公并行线 / 或补硬技能
    if exam in ("preparing", "considering", "tried"):
        dirs.append({
            "name": "把考公当一条并行线，但设死线",
            "fit": f"考公状态：{EXAM_LABEL.get(exam, exam)}；缓冲 {buffer_m or '未知'} 个月",
            "first_step": "查清目标岗位的专业、学历、基层经历三条硬条件，缺一条就换岗",
            "window": "下一次省考/国考报名前",
            "cost": "备考期无法全职工作；机会成本随缓冲月数上升",
            "reversible": "不可逆（时间）",
            "exit": "连续两次未进面，或缓冲低于 3 个月，转回就业线",
            "evidence": _q(answers, ["国考"], kb_lookup),
        })
    else:
        dirs.append({
            "name": "先补一项可验证的硬技能，再投递",
            "fit": "方向不清、投递无反馈，需要一个能拿出手的证明",
            "first_step": "选一个 4 周能交付的小项目，找 1 位从业者给一次反馈",
            "window": "4–6 周",
            "cost": "时间为主；报班费用差异极大，先用免费资源验证",
            "reversible": "可逆",
            "exit": "4 周做不出可展示的产出，说明选题太大，缩小一半",
            "evidence": _q(answers, ["教练"], kb_lookup),
        })

    # 方向 3：校招入口 / 社招入口
    if fresh in ("yes", "expiring") or buffer_m >= 6:
        dirs.append({
            "name": "用应届身份再冲一次校招",
            "fit": f"应届身份：{FRESH_LABEL.get(fresh, fresh)}；缓冲 {buffer_m or '未知'} 个月",
            "first_step": "列出仍接受本届毕业生的岗位，逐个确认截止时间",
            "window": "应届身份失效前",
            "cost": "放弃社招的即时收入",
            "reversible": "不可逆（身份过期不补）",
            "exit": "身份到期仍未拿到 offer，转社招",
            "evidence": _q(answers, ["校招", "应届"], kb_lookup),
        })
    else:
        dirs.append({
            "name": "走社招入口，先积累 12 个月可迁移经验",
            "fit": f"应届身份：{FRESH_LABEL.get(fresh, fresh)}，校招入口基本关闭",
            "first_step": "把过往经历改写成「做过什么、结果如何、被谁验证」三段",
            "window": "全年，社招窗口更分散",
            "cost": "起薪通常低于校招同岗",
            "reversible": "可逆",
            "exit": "12 个月内没有可写进简历的成果，说明岗位选错",
            "evidence": _q(answers, ["第一份工作", "试用期"], kb_lookup),
        })

    return dirs[:3]


def build_actions(answers: dict) -> list[dict]:
    buffer_m = int(BUFFER_MONTHS.get(answers.get("buffer", ""), "0") or 0)
    has_offer = answers.get("offers") in ("1", "2", "3p")
    due = (date.today() + timedelta(days=7)).isoformat()

    if has_offer:
        first = {
            "title": "把 offer 的关键条款写成一行事实",
            "done": "写清试用期时长、转正条件、违约金、离职提前几天",
            "cost": "1 小时",
            "reversible": "可逆",
            "verifier": "自己复核一遍合同原文",
            "fallback": "条款看不懂就问 HR 要书面说明",
            "due_at": due,
        }
    else:
        first = {
            "title": "投 5 个不同梯度的岗位并记录反馈",
            "done": "5 份投递记录，每份写明岗位、渠道、反馈类型",
            "cost": "3–5 小时",
            "reversible": "可逆",
            "verifier": "投递记录表",
            "fallback": "投不满 5 个，说明岗位池太窄，先扩关键词",
            "due_at": due,
        }

    second = {
        "title": "找 1 位从业者问 3 个具体问题",
        "done": "拿到 3 条可核对的信息（不是感受）",
        "cost": "1 次对话，30 分钟",
        "reversible": "可逆",
        "verifier": "把回答记成三行事实",
        "fallback": "找不到人，就去翻该岗位的公开招聘要求",
        "due_at": (date.today() + timedelta(days=10)).isoformat(),
    }

    third = {
        "title": "算清自己的空窗成本",
        "done": f"写出每月固定支出和可支撑月数（当前自评 {buffer_m or '未填'} 个月）",
        "cost": "30 分钟",
        "reversible": "可逆",
        "verifier": "和银行流水对一遍",
        "fallback": "算不清就先记一个月账",
        "due_at": (date.today() + timedelta(days=5)).isoformat(),
    }
    return [first, second, third]


# ---------------------------------------------------------------- 落库

def apply_intake(store, conn: sqlite3.Connection, user_id: str, answers: dict, kb_lookup) -> dict:
    """一次 intake 写入：事件、约束、画像初值、计划与动作卡。

    先校验再写：没命中任何一题就拒绝，避免把约束表覆盖成「未填」之后才报错。
    """
    known = {q["id"] for q in QUESTIONS}
    if not any(k in known and v not in (None, "") for k, v in (answers or {}).items()):
        raise ValueError("没有可用的答案")
    ts = now_iso()
    event_ids: list[str] = []
    qid_to_eid: dict[str, str] = {}

    for q in QUESTIONS:
        qid = q["id"]
        val = answers.get(qid)
        if val in (None, ""):
            continue
        label = val
        if q.get("options"):
            for opt in q["options"]:
                if opt["v"] == val:
                    label = opt["label"]
                    break
        sensitive = "high" if qid in ("family", "buffer") else "low"
        eid = store.add_event(conn, user_id, f"intake_{qid}",
                              f"{q['q']} → {label}", source="15 题建档", sensitivity=sensitive)
        event_ids.append(eid)
        qid_to_eid[qid] = eid

    # 约束图
    for item in derive_constraints(answers):
        store.set_constraint(conn, user_id, item["key"], str(item["value"]))

    # 画像初值：证据挂在对应题目的回答事件上
    dims = score_profile(answers)
    for dim, d in dims.items():
        # 按题号取值：之前用「在题库里的下标」去索引「答过的题」，两边长度不同就挂错事件
        evidence = [qid_to_eid[q] for q in d["evidence_from"] if q in qid_to_eid]
        if not evidence:
            continue          # 这维没有可指的证据，宁可不写，也不挂一条不相干的
        store.set_dimension(conn, user_id, dim, d["low"], d["high"], evidence)

    # 方向假设（不落画像，作为本次结果返回）
    directions = build_directions(answers, kb_lookup)
    actions = build_actions(answers)

    # 计划 + 动作卡
    pid = store.create_plan(conn, user_id, "接下来的 30 天")
    for a in actions:
        store.add_action(conn, pid, a["title"], a["due_at"])

    # 中期记忆：这次建档的核心诉求
    focus = str(answers.get("focus", "")).strip()
    if focus:
        # 低敏记忆写入即 active，无需再确认；只有高敏才需要用户确认
        store.propose_memory(conn, user_id, "medium", "当前核心问题", focus,
                             event_ids[-1:], sensitivity="low", confidence="high")

    return {
        "user_id": user_id,
        "created_events": len(event_ids),
        "dimensions": dims,
        "constraints": derive_constraints(answers),
        "directions": directions,
        "actions": actions,
        "plan_id": pid,
        "focus": focus,
        "disclaimer": "画像是初值，来自这次回答；后续对话会补充证据和反证，区间可能变化。",
    }


def load_state(store, conn: sqlite3.Connection, user_id: str) -> dict:
    """读取当前建档状态，给前端决定显示向导还是结果页。"""
    dims = [dict(r) for r in conn.execute(
        "SELECT dimension,low,high,evidence_json,counter_json,updated_at FROM profile_dims WHERE user_id=?", (user_id,))]
    cons = [dict(r) for r in conn.execute(
        "SELECT key,value,updated_at FROM constraints WHERE user_id=?", (user_id,))]
    focus_rows = [dict(r) for r in conn.execute(
        "SELECT content FROM memory_items WHERE user_id=? AND topic='当前核心问题' AND status='active'", (user_id,))]
    n_events = conn.execute(
        "SELECT COUNT(*) FROM events WHERE user_id=? AND kind LIKE 'intake_%'", (user_id,)).fetchone()[0]
    plans = store.plan_status(conn, user_id)

    return {
        "user_id": user_id,
        "onboarded": bool(dims and cons and n_events >= 8),
        "answered": n_events,
        "dimensions": dims,
        "constraints": cons,
        "focus": focus_rows[0]["content"] if focus_rows else "",
        "plans": plans.get("plans", []),
    }


def answers_from_events(store, conn: sqlite3.Connection, user_id: str) -> dict:
    """从 intake 事件里还原答案，用于刷新后重建结果页。"""
    rows = conn.execute(
        "SELECT kind, content FROM events WHERE user_id=? AND kind LIKE 'intake_%' ORDER BY occurred_at",
        (user_id,)).fetchall()
    label_to_value: dict[str, dict[str, str]] = {}
    for q in QUESTIONS:
        if q.get("options"):
            label_to_value[q["id"]] = {opt["label"]: opt["v"] for opt in q["options"]}
    answers: dict[str, str] = {}
    for kind, content in rows:
        qid = kind.replace("intake_", "", 1)
        if " → " not in content:
            continue
        label = content.split(" → ", 1)[1]
        answers[qid] = label_to_value.get(qid, {}).get(label, label)
    return answers


# ---------------------------------------------------------------- 建档卡片（8 张）

# 卡片选项直接携带系统内部码，前端只显示 label。
# 8 张卡覆盖决策所必需的事实；其余维度留空，由 score_profile 的默认区间兜底。
QUICK_CARDS = [
    {"id": "status", "label": "就业状态", "title": "你目前的就业状态",
     "hint": "用来判断校招、社招、考公三条入口哪条还开着。",
     "options": [
         {"v": "student", "label": "在读，半年内毕业"},
         {"v": "student_later", "label": "在读，一年以后毕业"},
         {"v": "unemployed", "label": "已毕业，尚未就业"},
         {"v": "employed", "label": "在职，想看机会"},
         {"v": "employed_switch", "label": "在职，想转行"},
         {"v": "exam_civil", "label": "全职备考，暂不找工作"},
         {"v": "freelance", "label": "自由职业 / 灵活就业"},
     ],
     "react": {"student": ["还在读啊。", "那我们聊的是毕业前怎么定。"],
               "student_later": ["时间还早。", "今天先把方向摸清楚。"],
               "unemployed": ["毕业之后这段时间挺难的。", "别人一见你就问在干嘛。"],
               "employed": ["在职找，压力小一点。"],
               "employed_switch": ["转行要看的不是勇气，是能不能接受降薪。"],
               "exam_civil": ["嗯。那账得先算清楚。"],
               "freelance": ["收入不固定，现金流这条得看仔细点。"]}},
    {"id": "education", "label": "学历", "title": "最高学历",
     "hint": "部分岗位对学历有硬性门槛，这一项决定可投范围。",
     "options": [
         {"v": "highschool", "label": "高中及以下"},
         {"v": "college", "label": "专科"},
         {"v": "bachelor_ordinary", "label": "本科（普通院校）"},
         {"v": "bachelor_top", "label": "本科（双一流 / 985 / 211）"},
         {"v": "master", "label": "硕士及以上"},
         {"v": "in_school", "label": "在读，尚未取得"},
     ],
     "react": {"highschool": ["能投的岗位确实少，但不是没有。"],
               "college": ["有些岗位会卡这一条。", "绕不过去的我不劝你，能绕的我告诉你。"],
               "bachelor_ordinary": ["最常见的一档。"],
               "bachelor_top": ["这一条能开不少门。"],
               "master": ["学历这块你不用操心。"],
               "in_school": ["还没拿到，那按在读算。"]}},
    {"id": "buffer", "label": "现金缓冲", "title": "没有收入的情况下，手头现金能支撑多久",
     "hint": "决定你可以承受多长的空窗期与试错次数。",
     "options": [
         {"v": "m0", "label": "不到 1 个月"},
         {"v": "m1_3", "label": "1–3 个月"},
         {"v": "m3_6", "label": "3–6 个月"},
         {"v": "m6p", "label": "6 个月以上"},
     ],
     "react": {"m0": ["一个月。", "那先保现金，别碰长周期的事。"],
               "m1_3": ["三个月以内。", "不算宽裕。"],
               "m3_6": ["还行，够试一轮。"],
               "m6p": ["比多数人宽裕。"]}},
    {"id": "family", "label": "家庭经济", "title": "家里的经济状况",
     "hint": "影响你可支配现金，以及能否承受低收入起步。",
     "options": [
         {"v": "support", "label": "需要我每月补贴家里"},
         {"v": "care", "label": "家里需要长期负担（医疗、房贷等）"},
         {"v": "none", "label": "各自独立，互不补贴"},
         {"v": "backed", "label": "家里能支持我一段时间"},
     ],
     "react": {"support": ["那你的余地会窄一些。", "这是事实，跟你够不够努力没关系。"],
               "care": ["这条最沉。", "它会把你的可选项压缩得很厉害。"],
               "none": ["没负担，好。"],
               "backed": ["有后盾。", "但别当成没期限的。"]}},
    {"id": "fresh", "label": "应届身份", "title": "应届毕业生身份状态",
     "hint": "校招、部分公考岗位、落户政策都以这一条为前提。",
     "options": [
         {"v": "yes", "label": "有效，尚未使用"},
         {"v": "expiring", "label": "半年内到期"},
         {"v": "no", "label": "已失效"},
         {"v": "unknown", "label": "不确定，需要查"},
     ],
     "react": {"yes": ["这条还值钱。"],
               "expiring": ["这条最急。"],
               "no": ["那按社招来算。"],
               "unknown": ["学信网能查到确切日期。", "这条别猜。"]}},
    {"id": "offers", "label": "在手 offer", "title": "目前手上的 offer 数量",
     "hint": "决定现在是「选择」问题还是「获取」问题。",
     "options": [
         {"v": "0", "label": "0 个"},
         {"v": "1", "label": "1 个"},
         {"v": "2", "label": "2 个"},
         {"v": "3p", "label": "3 个及以上"},
         {"v": "oral", "label": "有口头意向，还没发正式 offer"},
     ],
     "react": {"0": ["现在这个行情，正常。"],
               "1": ["有一个垫底，说话就有底气。"],
               "2": ["可以挑了。"],
               "3p": ["是你在挑。"],
               "oral": ["口头的不算数。", "等书面 offer 到手再谈别的。"]}},
    {"id": "exam", "label": "考公进度", "title": "公务员 / 事业单位备考进度",
     "hint": "影响是否需要为它预留时间窗与现金。",
     "options": [
         {"v": "considering", "label": "未开始，只在考虑"},
         {"v": "preparing", "label": "正在备考"},
         {"v": "tried", "label": "考过，未上岸"},
         {"v": "interview", "label": "已进面，等结果"},
         {"v": "no", "label": "不考虑"},
     ],
     "react": {"considering": ["先别急着投入。"],
               "preparing": ["那我们得给它定个截止时间。"],
               "tried": ["差在哪一环，得单独看。"],
               "interview": ["那这段时间先别做别的决定。"],
               "no": ["那就把力气全放在就业上。"]}},
    {"id": "city", "label": "地域", "title": "地域上的限制",
     "hint": "影响可投岗位池大小，以及是否需要异地成本。",
     "options": [
         {"v": "hometown", "label": "只考虑本省 / 老家"},
         {"v": "newtier1", "label": "可接受新一线"},
         {"v": "free", "label": "全国都可以"},
         {"v": "fixed", "label": "已锁定某个城市"},
     ],
     "react": {"hometown": ["池子小一点，稳一些。"],
               "newtier1": ["选择面打开了。"],
               "free": ["池子最大。"],
               "fixed": ["锁定城市的话，得看这座城市的行业结构。"]}},
]

# 卡片 id → 约束表字段
CONSTRAINT_KEY = {
    "status": "status", "education": "education", "buffer": "economic_buffer_months",
    "family": "family_dependency", "fresh": "fresh_grad", "offers": "offers",
    "exam": "exam_track", "city": "city_lock",
}

# 卡片 id → 建档答案 id
CARD_TO_ANSWER = {
    "status": "status", "education": "education", "buffer": "buffer",
    "family": "family", "fresh": "fresh", "offers": "offers",
    "exam": "exam", "city": "lock",
}

# 值归一：个别卡片选项在评分表里没有同码，映射到最近的一档
VALUE_ALIAS = {
    "student_later": "student", "employed_switch": "employed",
    "freelance": "employed", "highschool": "college", "in_school": "student",
    "care": "support", "oral": "0", "interview": "tried",
    "newtier1": "free", "fixed": "fixed",
}


# 约束表里存的值 → 对应卡片的选项（用于档案页显示）
_CONSTRAINT_LABEL = {
    "status": STATUS_LABEL, "education": EDU_LABEL, "buffer": BUFFER_MONTHS,
    "family": FAMILY_LABEL, "fresh": FRESH_LABEL, "offers": OFFERS_LABEL,
    "exam": EXAM_LABEL, "lock": LOCK_LABEL, "city": CITY_LABEL,
}


def card_option_for(card: dict, constraint_value: str) -> tuple[str, str]:
    """把约束表里的值翻译回卡片选项，返回 (选项码, 选项文案)。"""
    answer_key = CARD_TO_ANSWER.get(card["id"], card["id"])
    table = _CONSTRAINT_LABEL.get(answer_key, {})
    for opt in card["options"]:
        code = VALUE_ALIAS.get(opt["v"], opt["v"])
        if (opt["label"] == constraint_value or table.get(code) == constraint_value
                or code == constraint_value or opt["v"] == constraint_value):
            return opt["v"], opt["label"]
    return constraint_value, constraint_value


def cards_payload() -> list[dict]:
    """给前端的卡片定义（不含内部评分）。"""
    return [{"id": c["id"], "label": c["label"], "title": c["title"], "hint": c["hint"],
             "options": c["options"]} for c in QUICK_CARDS]


MAX_OWN_TEXT = 40  # 用户自己写的答案上限


def _clean_own_text(text: str) -> str:
    """自己写的答案：去标签、去控制字符、限长。不是选项的全部按自由文本处理。"""
    import re as _re
    t = _re.sub(r"<[^>]{0,200}>", "", str(text or ""))
    t = _re.sub(r"[\x00-\x1f\x7f]", " ", t)
    return t.strip()[:MAX_OWN_TEXT]


def _valid_codes(card_id: str) -> set[str]:
    card = next((c for c in QUICK_CARDS if c["id"] == card_id), None)
    if not card:
        return set()
    return {o["v"] for o in card["options"]} | {VALUE_ALIAS.get(o["v"], o["v"]) for o in card["options"]}


def quick_to_answers(cards: dict) -> dict:
    """把 8 张卡的作答转成建档答案。

    - 已知选项码：直接用；
    - 别的字符串：当作「自己写的」，去标签限长后保留；
    - 空值：跳过，由默认区间兜底。
    """
    answers: dict = {}
    for cid, raw in (cards or {}).items():
        target = CARD_TO_ANSWER.get(cid)
        if not target or raw in (None, ""):
            continue
        val = str(raw)
        if val in _valid_codes(cid):
            answers[target] = VALUE_ALIAS.get(val, val)
            continue
        cleaned = _clean_own_text(val)
        if cleaned:
            answers[target] = cleaned
    # 城市档位缺失时给一个中性默认，避免约束表出现「未填」
    answers.setdefault("city", "newtier1")
    return answers


def apply_quick_intake(store, conn, user_id: str, cards: dict, kb_lookup) -> dict:
    """8 张卡建档：事件、约束、画像、方向、动作、wiki 一次写全。"""
    answers = quick_to_answers(cards)
    result = apply_intake(store, conn, user_id, answers, kb_lookup)
    result["answers"] = answers
    result["cards"] = cards
    return result
