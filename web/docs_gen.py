#!/usr/bin/env python3
"""生成两份可执行的文档：简历投递方案、入职后 90 天适应计划。

原则：内容全部来自约束、方向和知识卡，不编数字。缺数据的段落直接写"没有数据"。
"""
from __future__ import annotations

from datetime import date, timedelta

KNOWLEDGE_KEYWORDS = {
    "resume": ["简历", "投递", "校招"],
    "adapt": ["试用期", "离职", "第一份工作"],
}


def _cons(conn, user_id: str) -> dict:
    return {r["key"]: r["value"] for r in conn.execute(
        "SELECT key,value FROM constraints WHERE user_id=?", (user_id,))}


def _directions(conn, user_id: str) -> list[dict]:
    import json
    out = []
    for r in conn.execute("SELECT * FROM directions WHERE user_id=? ORDER BY rowid", (user_id,)):
        d = dict(r)
        try:
            d["evidence"] = json.loads(d.pop("evidence_json", "[]") or "[]")
        except Exception:
            d["evidence"] = []
        out.append(d)
    return out


def _cards(kb_lookup, keywords: list[str], limit: int = 3) -> list[dict]:
    seen, out = set(), []
    for kw in keywords:
        for c in (kb_lookup(kw, 2) or []):
            if c.get("id") in seen:
                continue
            seen.add(c["id"])
            out.append(c)
        if len(out) >= limit:
            break
    return out[:limit]


def resume_plan(conn, user_id: str, kb_lookup=None) -> str:
    c = _cons(conn, user_id)
    dirs = _directions(conn, user_id)
    today = date.today()
    lines = [f"<!-- generated: {today.isoformat()} -->", "# 简历投递方案", ""]

    lines += ["> 这份方案只解决一件事：用尽量少的投递，换到尽量准的反馈。", ""]

    # 一、现实条件
    lines += ["## 一、你的现实条件", ""]
    for k, label in [("status", "当前状态"), ("education", "学历"), ("major", "专业"),
                     ("economic_buffer_months", "现金能撑"), ("city_lock", "地域"),
                     ("fresh_grad", "应届身份"), ("offers", "手上 offer")]:
        v = c.get(k)
        if v and v not in ("未填",):
            if k == "economic_buffer_months" and str(v).isdigit():
                v = f"{v} 个月"
            lines.append(f"- **{label}**：{v}")
    lines.append("")

    # 二、投什么
    lines += ["## 二、投什么：分三档，不要只投一档", ""]
    lines += [
        "| 档位 | 判断标准 | 每档投几份 | 目的 |",
        "|---|---|---|---|",
        "| 够得着 | 硬条件全符合，经验差一点 | 3 份 | 拿面试，验证简历 |",
        "| 差一点 | 差一条硬条件，但岗位在扩招 | 2 份 | 试边界，看会不会被筛 |",
        "| 跳一跳 | 明显超出你现在条件 | 1 份 | 校准「我到底差多少」 |",
        "",
        "只用同一档投，反馈全是同一种，学不到东西。",
        "",
    ]

    # 三、简历怎么改
    lines += ["## 三、简历只改四处", ""]
    lines += [
        "1. **首屏三行**：写清「我是谁 + 做过什么 + 能做什么」，不要写自我评价。",
        "2. **每段经历写结果**：动作 + 数字 + 影响；没有数字就写范围（几个人、多长时间）。",
        "3. **对着 JD 改关键词**：把 JD 里出现两次以上的名词，原样放进简历。",
        "4. **删掉一半**：超过一页的部分，先删最不相关的。",
        "",
    ]

    # 四、节奏
    lines += ["## 四、接下来的节奏", ""]
    start = today
    for i, (day, what) in enumerate([
        ("第 1–2 天", "选 6 个岗位，逐个确认还在招、条件对不对"),
        ("第 3 天", "按四处改简历，改完只投这 6 个"),
        ("第 4–7 天", "记录反馈：无回复 / 拒 / 面；记录到表里"),
        ("第 8 天", "看反馈分布：卡在筛选还是卡在面试"),
        ("第 9–14 天", "按卡点调整：改简历或改岗位类型，再投 6 个"),
    ]):
        d = start + timedelta(days=i * 2)
        lines.append(f"- **{day}**（约 {d.month}/{d.day}）：{what}")
    lines.append("")

    # 五、记录表
    lines += ["## 五、投递记录表（复制到你的表格里）", ""]
    lines += ["| 日期 | 公司 | 岗位 | 渠道 | 档位 | 反馈 | 卡在哪 |",
              "|---|---|---|---|---|---|---|",
              "|  |  |  |  |  | 无回复/拒/面 |  |", ""]

    # 六、什么时候停
    lines += ["## 六、什么时候该停手重来", ""]
    lines += [
        "- 连续 20 份没有任何面试：先改简历和岗位，不要加量。",
        "- 有面试但全挂在同一轮：问题在那一轮，不在简历。",
        "- 拿到 offer 但不是想要的：回到发展规划，先看三条路还成不成立。",
        "",
    ]

    # 七、证据
    cards = _cards(kb_lookup, KNOWLEDGE_KEYWORDS["resume"]) if kb_lookup else []
    lines += ["## 七、依据", ""]
    if cards:
        for x in cards:
            lvl = x.get("level") or x.get("evidence_level") or ""
            lines.append(f"- [{lvl}] {x.get('claim', '')}")
    else:
        lines.append("- 知识库暂时没有「投递量—回复率」的直接数据，上文的分档与节奏是结构性建议，不是统计结论。")
    lines.append("")

    if dirs:
        lines += ["## 八、和你的三条路的关系", ""]
        for d in dirs:
            lines.append(f"- **{d.get('name', '')}**（{d.get('status', '')}）：{d.get('fit', '')[:60]}")
        lines.append("")
    return "\n".join(lines)


def adapt90(conn, user_id: str, kb_lookup=None) -> str:
    c = _cons(conn, user_id)
    today = date.today()
    lines = [f"<!-- generated: {today.isoformat()} -->", "# 入职后 90 天适应计划", ""]
    lines += ["> 这份计划写给「已经入职，但不确定自己行不行」的那段时间。", ""]

    lines += ["## 一、前 30 天：只做三件事", ""]
    lines += [
        "1. **搞清楚谁给你派活**：直接上级、间接上级、以及实际验收你成果的人，可能不是同一个。",
        "2. **把活接明白**：每次接任务，复述一遍「做什么、什么时候要、什么算完成」，用聊天记录留痕。",
        "3. **认识三个人**：同组一个、隔壁组一个、比你早来一年的人一个。",
        "",
    ]

    lines += ["## 二、31–60 天：从「被安排」到「能交付」", ""]
    lines += [
        "- 主动要一次完整的小项目，从需求到交付走一遍。",
        "- 每周写五行周报：做了什么、卡在哪、下周做什么。不用等别人要。",
        "- 遇到不会的，先自己查 30 分钟，再问人，问的时候带上你查过什么。",
        "",
    ]

    lines += ["## 三、61–90 天：把位置坐稳", ""]
    lines += [
        "- 找上级做一次正式沟通：我现在哪里达标、哪里不达标、下一个季度怎么算好。",
        "- 如果有转正评估，提前两周把所有交付物列成一页。",
        "- 开始记录「这份工作里我做得比一般人好的地方」，这是下一次跳槽的底牌。",
        "",
    ]

    lines += ["## 四、什么时候该考虑离开", ""]
    lines += [
        "- 90 天后仍然没人给你明确反馈：不是你的问题，是管理的问题。",
        "- 长期做的是可替代性极高的重复劳动，且看不到转向路径。",
        "- 出现持续的身体或情绪反应（失眠、躯体不适），先看医生，再谈去留。",
        "",
    ]

    lines += ["## 五、你自己的法律底线（这些是硬规定）", ""]
    cards = _cards(kb_lookup, KNOWLEDGE_KEYWORDS["adapt"]) if kb_lookup else []
    if cards:
        for x in cards:
            lvl = x.get("level") or x.get("evidence_level") or ""
            lines.append(f"- [{lvl}] {x.get('claim', '')}")
    else:
        lines.append("- 试用期时长、提前通知期、竞业限制补偿，这几条去查劳动合同法原文，别听同事转述。")
    lines.append("")

    buf = c.get("economic_buffer_months")
    if buf and buf not in ("未填",):
        lines += [f"> 你现在现金能撑 {buf} 个月。这份工作的最差情况，是你在第 {buf} 个月之前决定走。", ""]
    return "\n".join(lines)


DOCS = {
    "resume": {"title": "简历投递方案", "build": resume_plan},
    "adapt90": {"title": "90 天适应计划", "build": adapt90},
}


def build(conn, user_id: str, doc_id: str, kb_lookup=None) -> str:
    meta = DOCS.get(doc_id)
    if not meta:
        raise ValueError("没有这份文档")
    return meta["build"](conn, user_id, kb_lookup)
