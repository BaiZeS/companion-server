#!/usr/bin/env python3
"""背景调研：把知识库按主题摊开，并说清每条建议的依据来自哪里。

两块内容：
- 行业背景：宏观就业、招聘市场、应届校招、稳定就业、成长与决策、劳动规则；
- 决策依据：你现在这三条方向，各自挂的证据、等级、来源。

只读知识库，不写任何东西。没有数据的主题直接不出现，不拿空话凑。
"""
from __future__ import annotations

EXAM_KW = ["国考", "省考", "考公", "公务员", "事业编", "基层工作经历", "选调"]

THEMES = [
    {"id": "macro", "name": "宏观就业", "scopes": ["macro"],
     "desc": "失业率、青年就业、工作时长这类背景数字，决定一个判断是不是「大环境问题」。"},
    {"id": "newgrad", "name": "应届与校招", "scopes": ["newgrad"],
     "desc": "毕业生规模、校招节奏、应届身份的时间窗，决定你还有几次机会。",
     "exclude_kw": EXAM_KW},
    {"id": "exam", "name": "考公与稳定就业", "scopes": ["newgrad", "macro", "industry"],
     "desc": "招录规模、报考条件、竞争比例，是判断这条路现实不现实的硬依据。",
     "include_kw": EXAM_KW},
    {"id": "market", "name": "招聘市场", "scopes": ["market", "growthmarket"],
     "desc": "平台在卖什么、求职服务怎么收费，决定你花钱买的东西值不值。",
     "include_kw": ["求职", "简历", "招聘", "校招", "投递", "岗位", "面试", "就业"]},
    {"id": "industry", "name": "劳动规则与行业门槛", "scopes": ["industry"],
     "desc": "试用期、竞业限制、违约金这些是硬规定，不因公司不同而变。"},
    {"id": "growth", "name": "成长与决策", "scopes": ["growth", "user", "steady"],
     "desc": "关于选择、目标、反馈、职业中段的研究结论。决定「怎么给建议」，不是「给什么建议」。"},
    {"id": "safety", "name": "安全边界", "scopes": ["safety"],
     "desc": "哪些话不该说、哪些承诺不能给。"},
]

LEVEL_NOTE = {"E1": "官方或原始数据", "E2": "二手引用或机构报告",
              "E3": "媒体报道或个案", "E4": "营销材料或自述"}


def _rows(conn, theme: dict, limit: int) -> list[dict]:
    scopes = theme["scopes"]
    like = " OR ".join("scope LIKE ?" for _ in scopes)
    params = [f"{s}%" for s in scopes]
    where = [f"({like})",
             "NOT (date(c.valid_from, '+' || c.half_life_days || ' days') < date('now'))"]
    inc = theme.get("include_kw") or []
    if inc:
        where.append("(" + " OR ".join("c.claim LIKE ?" for _ in inc) + ")")
        params += [f"%{k}%" for k in inc]
    exc = theme.get("exclude_kw") or []
    if exc:
        where.append("NOT (" + " OR ".join("c.claim LIKE ?" for _ in exc) + ")")
        params += [f"%{k}%" for k in exc]
    rows = conn.execute(
        f"""SELECT c.id,c.claim,c.card_type,c.evidence_level,c.valid_from,c.confidence,c.boundary,
                   c.scope
            FROM knowledge_cards c
            WHERE {' AND '.join(where)}
            ORDER BY CASE c.evidence_level WHEN 'E1' THEN 1 WHEN 'E2' THEN 2
                                           WHEN 'E3' THEN 3 ELSE 4 END,
                     c.confidence DESC
            LIMIT ?""", params + [limit]).fetchall()
    out = []
    for r in rows:
        card = dict(r)
        srcs = conn.execute(
            """SELECT s.name,s.url,cs.tier FROM card_sources cs
               LEFT JOIN sources s ON s.id=cs.source_id WHERE cs.card_id=?""",
            (card["id"],)).fetchall()
        card["sources"] = [dict(s) for s in srcs]
        out.append(card)
    return out


def build(conn, directions: list[dict], constraints: dict) -> dict:
    """返回主题、决策依据、覆盖率三段。"""
    themes = []
    total = 0
    for t in THEMES:
        cards = _rows(conn, t, 4)
        if not cards:
            continue
        total += len(cards)
        themes.append({**t, "cards": cards})

    counts = conn.execute(
        "SELECT evidence_level, COUNT(*) n FROM knowledge_cards GROUP BY evidence_level").fetchall()
    by_level = {r["evidence_level"]: r["n"] for r in counts}
    by_type = {r["card_type"]: r["n"] for r in
               conn.execute("SELECT card_type, COUNT(*) n FROM knowledge_cards GROUP BY card_type")}
    all_n = conn.execute("SELECT COUNT(*) FROM knowledge_cards").fetchone()[0]
    src_n = conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0]

    # 决策依据：每条方向挂了什么证据
    evidence = []
    for d in directions:
        ev = []
        for card in (d.get("evidence") or [])[:3]:
            ev.append({
                "claim": card.get("claim", ""),
                "level": card.get("level") or card.get("evidence_level") or "",
                "valid_from": card.get("valid_from", ""),
            })
        evidence.append({
            "name": d.get("name", ""),
            "status": d.get("status", ""),
            "fit": d.get("fit", ""),
            "cost": d.get("cost", ""),
            "reversible": d.get("reversible", ""),
            "evidence": ev,
        })

    return {
        "themes": themes,
        "evidence": evidence,
        "coverage": {
            "cards": all_n,
            "sources": src_n,
            "by_level": by_level,
            "by_type": by_type,
            "level_note": LEVEL_NOTE,
            "shown": total,
        },
        "constraints": [{k: v} for k, v in list(constraints.items())[:10]],
    }
