#!/usr/bin/env python3
"""W3/W4: 把 402 条 claim 重切成四类知识卡，写入 SQLite。

用法：
  python3 build_cards.py --db data/kb.sqlite3 --out data/claims_cards.jsonl
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from collections import Counter
from datetime import date
from pathlib import Path

import yaml

BASE = Path(__file__).resolve().parents[2]          # artifacts/
KB = Path(__file__).resolve().parent
DEFAULT_CLAIMS = BASE / "05-证据" / "claims_all.jsonl"
DEFAULT_SOURCES = KB / "sources.yaml"
DEFAULT_DB = KB / "data" / "kb.sqlite3"
DEFAULT_OUT = KB / "data" / "claims_cards.jsonl"
DEFAULT_SUPPLEMENT = KB / "data" / "supplement_claims.jsonl"

INSTITUTION = re.compile(r"全国人大|国务院|人社部|教育部|国家统计局|国资委|银监会|最高人民法院|中国政府网|共产党员网|财政部|卫健委|世界银行|World Bank|国家公务员局|税务总局")
RESEARCH = re.compile(r"pubmed|pmc\.ncbi|doi\.org")
ORG = re.compile(r"官网|公司|集团|招聘|Coursera|Chegg|CoachHub|BetterUp|Rezi|Careerflow|Handshake|简单心理|新精英|前程无忧|猎聘|BOSS")
SECONDARY = re.compile(r"转载|新浪|东方财富|证券之星|中国新闻网|大河网|中工网|中国日报网")
TREND = re.compile(r"增长|下降|营收|规模|同比|环比|渗透率|融资|并购|份额|趋势|增速|收缩|扩张")
LEGAL = re.compile(r"法|条例|规定|办法|不得|应当|必须|有权|无效|责任|处罚|第[一二三四五六七八九十百]+条")
ORG_LEVEL = re.compile(r"公司|集团|央企|国企|银行|阿里|腾讯|华为|字节|组织|单位|学校|医院")
MACRO = {"macro", "newgrad"}
CONSENSUS = {"steady", "growth", "user"}
FACT = {"macro", "newgrad", "tech"}
TREND_TRACKS = {"market", "growthmarket"}

HALF_LIFE = {
    "约定卡": 36500,
    "事实卡": 365,
    "趋势卡": 180,
    "共识卡": 1825,
}


def source_type(org: str, url: str) -> str:
    if RESEARCH.search(url) or re.search(r"Journal|Psychology|University|大学|研究院", org):
        return "research"
    if INSTITUTION.search(org):
        return "institution"
    if ORG.search(org):
        return "organization"
    if SECONDARY.search(org):
        return "secondary"
    return "practitioner"


def card_type(track: str, claim: str) -> str:
    if track == "industry":
        return "约定卡"
    if track == "newgrad" and re.search(r"公告|报考条件|招录|资格条件|服务\s*\d+\s*年", claim):
        return "约定卡"
    if track == "safety":
        return "约定卡" if LEGAL.search(claim) else "共识卡"
    if track in TREND_TRACKS:
        return "趋势卡" if TREND.search(claim) else "事实卡"
    if track in FACT:
        return "事实卡"
    if track in CONSENSUS:
        return "共识卡"
    return "事实卡"


def granularity(track: str, claim: str) -> str:
    if ORG_LEVEL.search(claim):
        return "L3"
    if track in ("macro", "newgrad", "safety"):
        return "L0" if track != "safety" else "L1"
    if track == "industry":
        return "L1"
    if track in ("market", "growthmarket", "tech"):
        return "L1"
    return "L2"


def evidence_level(claim: dict) -> str:
    srcs = claim.get("sources") or []
    if not srcs:
        return "E5"
    orgs = " ".join(str(s.get("org", "")) for s in srcs)
    tiers = [str(s.get("tier", "T3")) for s in srcs]
    if INSTITUTION.search(orgs):
        return "E1"
    if "T1" in tiers:
        return "E2"
    if "T2" in tiers:
        return "E3"
    if "T3" in tiers:
        return "E4"
    return "E5"


def review_reason(claim: dict, ctype: str, gran: str) -> str:
    reasons = []
    if claim.get("single_source"):
        reasons.append("单源")
    if claim.get("confidence") == "low":
        reasons.append("低置信")
    if not claim.get("sources"):
        reasons.append("无来源")
    if gran == "L3" and not ORG_LEVEL.search(claim.get("claim", "")):
        reasons.append("粒度存疑")
    return "；".join(reasons)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--claims", type=Path, default=DEFAULT_CLAIMS)
    ap.add_argument("--sources", type=Path, default=DEFAULT_SOURCES)
    ap.add_argument("--db", type=Path, default=DEFAULT_DB)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--supplement", type=Path, default=DEFAULT_SUPPLEMENT)
    args = ap.parse_args()

    args.db.parent.mkdir(parents=True, exist_ok=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    if args.db.exists():
        args.db.unlink()

    conn = sqlite3.connect(args.db)
    conn.executescript((KB / "schema.sql").read_text(encoding="utf-8"))

    # curated sources (W1)
    curated = {}
    if args.sources.exists():
        for row in yaml.safe_load(args.sources.read_text(encoding="utf-8")) or []:
            curated[row["url"]] = row
            conn.execute(
                "INSERT OR REPLACE INTO sources(id,name,type,tier,url,interval_days,fulltext,note) VALUES(?,?,?,?,?,?,?,?)",
                (row["id"], row["name"], row["type"], row["tier"], row["url"],
                 int(row.get("interval_days", 30)), 1 if row.get("fulltext", True) else 0,
                 row.get("note", "")),
            )

    def ensure_source(src: dict) -> str:
        url = str(src.get("url", "")).strip()
        if url in curated:
            return curated[url]["id"]
        sid = "AUT-" + hashlib.sha1(url.encode("utf-8")).hexdigest()[:10]
        conn.execute(
            "INSERT OR IGNORE INTO sources(id,name,type,tier,url,interval_days,fulltext,note) VALUES(?,?,?,?,?,?,?,?)",
            (sid, str(src.get("org", "")), source_type(str(src.get("org", "")), url),
             str(src.get("tier", "T3")), url, 30, 1, "从 claims 自动补录"),
        )
        curated[url] = {"id": sid}
        return sid

    rows = [json.loads(line) for line in args.claims.read_text(encoding="utf-8").splitlines() if line.strip()]
    if args.supplement.exists():
        rows += [json.loads(line) for line in args.supplement.read_text(encoding="utf-8").splitlines() if line.strip()]
    now = date.today().isoformat()
    stats = Counter()
    out_rows = []
    for claim in rows:
        cid = f"C-{claim['id']}"
        ctype = card_type(claim.get("track", ""), claim.get("claim", ""))
        gran = granularity(claim.get("track", ""), claim.get("claim", ""))
        level = evidence_level(claim)
        srcs = claim.get("sources") or []
        dates = []
        for s in srcs:
            m = re.search(r"\d{4}-\d{2}-\d{2}", str(s.get("date", "")))
            if m:
                dates.append(m.group(0))
        valid_from = sorted(dates)[-1] if dates else now
        reason = review_reason(claim, ctype, gran)
        status = "active" if (claim.get("confidence") in ("high", "medium") and srcs) else "needs_review"
        boundary = str(claim.get("cross_check") or "").strip()
        if claim.get("single_source"):
            boundary = (boundary + "；⚠ 单源，不能单独作为决策依据").strip("；")
        if not boundary:
            boundary = "原始 claim 未给边界，需复核适用范围"
        conn.execute(
            """INSERT INTO knowledge_cards
               (id,claim_id,card_type,granularity,claim,evidence_level,confidence,valid_from,
                half_life_days,scope,boundary,status,review_reason,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (cid, claim["id"], ctype, gran, claim["claim"], level,
             claim.get("confidence", "medium"), valid_from, HALF_LIFE[ctype],
             f"{claim.get('track','')}｜中国" if "中国" in claim.get("claim", "") else str(claim.get("track", "")),
             boundary, status, reason, now),
        )
        conn.execute(
            "INSERT INTO card_revisions(card_id,revision,changed_at,changed_by,change_note) VALUES(?,?,?,?,?)",
            (cid, 1, now, "build_cards.py", "初始重切"),
        )
        for src in srcs:
            sid = ensure_source(src)
            conn.execute(
                "INSERT OR REPLACE INTO card_sources(card_id,source_id,quote,url,tier) VALUES(?,?,?,?,?)",
                (cid, sid, str(src.get("quote", "")), str(src.get("url", "")), str(src.get("tier", "T3"))),
            )
        stats[ctype] += 1
        stats[f"gran:{gran}"] += 1
        stats[f"level:{level}"] += 1
        stats[f"status:{status}"] += 1
        out_rows.append({
            "card_id": cid, "claim_id": claim["id"], "card_type": ctype,
            "granularity": gran, "evidence_level": level,
            "confidence": claim.get("confidence", "medium"),
            "status": status, "review_reason": reason,
            "valid_from": valid_from, "half_life_days": HALF_LIFE[ctype],
            "claim": claim["claim"],
            "sources": [{"url": s.get("url"), "org": s.get("org"), "tier": s.get("tier")} for s in srcs],
        })

    conn.commit()
    conn.close()
    args.out.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in out_rows) + "\n", encoding="utf-8")

    print(f"cards={len(out_rows)}")
    for k, v in sorted(stats.items()):
        print(f"  {k}={v}")
    print(f"db={args.db}")
    print(f"out={args.out}")


if __name__ == "__main__":
    main()