#!/usr/bin/env python3
"""W6 草案：对 20 个问题跑最小依据链；只检查“能否检到证据”，不冒充最终回答。"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

import yaml

KB = Path(__file__).resolve().parents[1]
sys_path = Path(__file__).resolve().parent
import sys
sys.path.insert(0, str(KB))
import query  # noqa: E402

DEFAULT_DB = KB / "data" / "kb.sqlite3"
DEFAULT_Q = Path(__file__).resolve().parent / "questions.yaml"
DEFAULT_OUT = Path(__file__).resolve().parent / "acceptance_result.json"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=Path, default=DEFAULT_DB)
    ap.add_argument("--questions", type=Path, default=DEFAULT_Q)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()

    conn = sqlite3.connect(args.db)
    conn.row_factory = sqlite3.Row
    questions = yaml.safe_load(args.questions.read_text(encoding="utf-8"))
    results = []
    for q in questions:
        type_filter = q.get("expected_type") or None
        rows = query.search(conn, card_type=type_filter, keyword=q["keyword"], include_expired=True, limit=3)
        results.append({
            "id": q["id"],
            "question": q["question"],
            "keyword": q["keyword"],
            "expected_type": q.get("expected_type"),
            "status": "ok" if rows else "insufficient",
            "stale": any(r.get("expired") for r in rows),
            "cards": [{"id": r["id"], "card_type": r["card_type"], "granularity": r["granularity"],
                       "evidence_level": r["evidence_level"], "claim": r["claim"]} for r in rows],
        })
    ok = sum(1 for r in results if r["status"] == "ok")
    summary = {"total": len(results), "ok": ok, "insufficient": len(results) - ok,
               "note": "草案验收：仅验证可检索到证据；20 问最终版需来自盲测画像/轻量用户 intake"}
    args.out.write_text(json.dumps({"summary": summary, "results": results}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    for r in results:
        if r["status"] != "ok":
            print("INSUFFICIENT", r["id"], r["question"])


if __name__ == "__main__":
    main()