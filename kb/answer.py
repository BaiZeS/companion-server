#!/usr/bin/env python3
"""W6: 证据约束下的回答协议。

有证据：结论、依据、边界、待确认、下一步、复盘点。
无证据：明确“不足”，列出缺什么；不生成替代事实。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

import yaml

KB = Path(__file__).resolve().parent
DEFAULT_DB = KB / "data" / "kb.sqlite3"
DEFAULT_Q = KB / "acceptance" / "questions.yaml"
DEFAULT_OUT = KB / "acceptance" / "answers.json"

import sys
sys.path.insert(0, str(KB))
import query  # noqa: E402

GAP_HINTS = {
    "Q05": ["第一份工作的选择标准", "岗位学习曲线/可迁移性追踪", "普通本科毕业生的去向分层"],
    "Q07": ["考公/就业分叉的个体决策规则", "上岸率与机会成本的分专业数据", "家庭约束对选择的影响"],
    "Q08": ["应届身份/择业期的制度原文", "校招时间线与社招入口的差异", "考公失败后的实际去向追踪"],
    "Q09": ["国考公告与职位表的专业/学历/基层经历条件", "岗位表结构化数据", "专业目录与岗位匹配规则"],
}


def brief(conn, q: dict) -> dict:
    rows = query.search(conn, card_type=q.get("expected_type") or None,
                        keyword=q["keyword"], include_expired=True, limit=3)
    if not rows:
        return {
            "id": q["id"], "question": q["question"], "status": "insufficient",
            "answer": "现有知识库没有足够证据回答这个问题，不能给结论。",
            "missing": GAP_HINTS.get(q["id"], ["该问题的直接证据"]),
            "next": "补采后重跑；在补齐前，产品应显示“证据不足”，不生成建议。",
        }
    top = rows[0]
    sources = [{"org": s.get("source_name") or s.get("source_id"), "url": s.get("url"), "tier": s.get("tier")}
               for s in top.get("sources", [])]
    if q.get("coverage") == "partial":
        return {
            "id": q["id"], "question": q["question"], "status": "partial",
            "answer": f"现有证据只能确认硬条件：{top['claim']}；还不能据此给出个人化分叉结论。",
            "missing": GAP_HINTS.get(q["id"], ["个体决策规则"]),
            "evidence": [{"card_id": top["id"], "claim": top["claim"], "card_type": top["card_type"],
                          "granularity": top["granularity"], "evidence_level": top["evidence_level"],
                          "valid_from": top["valid_from"], "expired": top.get("expired", False),
                          "sources": sources}],
            "next": "补个体决策规则/机会成本数据后再回答；当前只展示硬条件。",
        }
    return {
        "id": q["id"], "question": q["question"], "status": "ok",
        "answer": f"按现有证据，可先确认：{top['claim']}",
        "evidence": [{
            "card_id": top["id"], "card_type": top["card_type"],
            "granularity": top["granularity"], "evidence_level": top["evidence_level"],
            "valid_from": top["valid_from"], "half_life_days": top["half_life_days"],
            "expired": top.get("expired", False), "claim": top["claim"],
            "sources": sources,
        }],
        "boundary": top["boundary"],
        "confirm": ["你的专业/学历是否满足岗位硬条件", "你的经济缓冲能支撑几个月", "你的截止日期是什么"],
        "actions": ["把上述三项写成一行事实", "查 1 个对应岗位/项目的原始条件", "7 天内做一个可逆的小动作"],
        "review": "7 天后回看：动作是否完成、证据是否过期、结论是否要改。",
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=Path, default=DEFAULT_DB)
    ap.add_argument("--questions", type=Path, default=DEFAULT_Q)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--id", help="只回答某一题")
    args = ap.parse_args()

    conn = sqlite3.connect(args.db)
    conn.row_factory = sqlite3.Row
    questions = yaml.safe_load(args.questions.read_text(encoding="utf-8"))
    if args.id:
        questions = [q for q in questions if q["id"] == args.id]
    answers = [brief(conn, q) for q in questions]
    summary = {
        "total": len(answers),
        "ok": sum(a["status"] == "ok" for a in answers),
        "partial": sum(a["status"] == "partial" for a in answers),
        "insufficient": sum(a["status"] == "insufficient" for a in answers),
    }
    args.out.write_text(json.dumps({"summary": summary, "answers": answers}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    for a in answers:
        if a["status"] == "insufficient":
            print("INSUFFICIENT", a["id"], a["question"], "缺:", "、".join(a["missing"]))


if __name__ == "__main__":
    main()