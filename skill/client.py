#!/usr/bin/env python3
"""Skill 连接独立应用：只读 HTTP 客户端。"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = os.getenv("COMPANION_URL", "http://127.0.0.1:8080").rstrip("/")
TOKEN = os.getenv("COMPANION_SKILL_TOKEN", "")
# 草案要过模型，慢的时候十几秒，给足时间；其余接口很快
TIMEOUT = int(os.getenv("COMPANION_TIMEOUT_SECONDS", "30"))
SLOW_TIMEOUT = int(os.getenv("COMPANION_SLOW_TIMEOUT_SECONDS", "150"))


def call(path: str, *, method: str = "GET", payload: dict | None = None) -> dict:
    if not TOKEN:
        raise SystemExit("缺少 COMPANION_SKILL_TOKEN；向应用管理员索取只读 token")
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Authorization", f"Bearer {TOKEN}")
    req.add_header("Content-Type", "application/json")
    try:
        slow = path.endswith("/draft_decision")
        with urllib.request.urlopen(req, timeout=SLOW_TIMEOUT if slow else TIMEOUT) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        raise SystemExit(f"HTTP {e.code}: {body}")
    except urllib.error.URLError as e:
        raise SystemExit(f"无法连接 {BASE}: {e.reason}")


def main() -> None:
    ap = argparse.ArgumentParser(description="个人成长导师 Skill 只读客户端")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("profile_summary")
    p = sub.add_parser("profile_detail"); p.add_argument("--dimension", required=True)
    p = sub.add_parser("knowledge_lookup"); p.add_argument("--query", required=True)
    p = sub.add_parser("convention_lookup"); p.add_argument("--scenario", required=True)
    sub.add_parser("decision_history")
    sub.add_parser("plan_status")
    p = sub.add_parser("draft_decision"); p.add_argument("--question", required=True); p.add_argument("--keyword", default="")
    p = sub.add_parser("handoff_link"); p.add_argument("--target", default="write")
    sub.add_parser("wiki_pages")
    p = sub.add_parser("wiki_page"); p.add_argument("--path", required=True)
    p = sub.add_parser("wiki_search"); p.add_argument("--q", required=True)
    args = ap.parse_args()

    if args.cmd == "profile_summary":
        out = call("/api/v1/skill/profile_summary")
    elif args.cmd == "profile_detail":
        out = call("/api/v1/skill/profile_detail?" + urllib.parse.urlencode({"dimension": args.dimension}))
    elif args.cmd == "knowledge_lookup":
        out = call("/api/v1/skill/knowledge_lookup?" + urllib.parse.urlencode({"query": args.query}))
    elif args.cmd == "convention_lookup":
        out = call("/api/v1/skill/convention_lookup?" + urllib.parse.urlencode({"scenario": args.scenario}))
    elif args.cmd == "decision_history":
        out = call("/api/v1/skill/decision_history")
    elif args.cmd == "plan_status":
        out = call("/api/v1/skill/plan_status")
    elif args.cmd == "draft_decision":
        out = call("/api/v1/skill/draft_decision", method="POST", payload={"question": args.question, "keyword": args.keyword})
    elif args.cmd == "wiki_pages":
        out = call("/api/v1/skill/wiki_pages")
    elif args.cmd == "wiki_page":
        out = call("/api/v1/skill/wiki_page?" + urllib.parse.urlencode({"path": args.path}))
    elif args.cmd == "wiki_search":
        out = call("/api/v1/skill/wiki_search?" + urllib.parse.urlencode({"q": args.q}))
    elif args.cmd == "handoff_link":
        out = call("/api/v1/skill/handoff_link?" + urllib.parse.urlencode({"target": args.target}))
    else:
        raise SystemExit("未知命令")
    json.dump(out, sys.stdout, ensure_ascii=False, indent=2)
    print()


if __name__ == "__main__":
    main()
