#!/usr/bin/env python3
"""每日行业信息采集：参照 AIHOT 的做法，落到就业决策知识库。

借鉴的六件事：
1. 多源接入（列表页 / RSS，可配）
2. 判重（URL 规范化 + 正文指纹）
3. 双次独立评分（同一模型跑两遍，顺序颠倒；分歧大就标待核）
4. 聚簇（同一事件的多个报道归成一簇，只留分值最高的一条）
5. 预算熔断（每天最多几条入库、几次模型调用）
6. 回执（每次抓取都留记录，成功失败都可查）

刻意的改造（不是照抄）：
- 评分轴从「热度」改成「决策价值」：这条信息能不能改变一个毕业生接下来的动作。
- 信源分级用证据等级 E1–E4，不用媒体权重。
- 只有过了阈值的才入库；没过的进 pending，不删，可复查。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import urllib.error
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

try:            # 作为 kb.daily 被导入
    from . import safeurl
except ImportError:   # 在 kb 目录下当顶层脚本跑
    import safeurl

KB = Path(__file__).resolve().parent
DEFAULT_DB = KB / "data" / "kb.sqlite3"

MAX_CARDS_PER_DAY = int(os.getenv("DAILY_MAX_CARDS", "8"))
MAX_LLM_PER_DAY = int(os.getenv("DAILY_MAX_LLM", "60"))
KEEP_SCORE = int(os.getenv("DAILY_KEEP_SCORE", "60"))
DISAGREE_GAP = int(os.getenv("DAILY_DISAGREE_GAP", "20"))

UA = "Mozilla/5.0 (compatible; companion-kb/1.0)"
MAX_FETCH_BYTES = int(os.getenv("INGEST_MAX_BYTES", "3000000"))

# 提示词版本：改了 prompt 就换一格，历史记录能追溯是哪版打的分
SCORE_PROMPT_VERSION = "score-v2"
PROMPT_HASH = hashlib.sha256(SCORE_PROMPT_VERSION.encode()).hexdigest()[:8]

# 每日源：列表页抓链接，或者 RSS。
DAILY_SOURCES = [
    {"id": "D-moe", "name": "教育部 工作动态", "tier": "T1", "level": "E1",
     "kind": "list", "url": "http://www.moe.gov.cn/jyb_xwfb/gzdt_gzdt/",
     "link_re": r'href="(\./[a-z0-9_]+/\d{6}/t\d{8}_\d+\.html)"'},
    {"id": "D-stats", "name": "国家统计局 最新发布", "tier": "T1", "level": "E1",
     "kind": "list", "url": "https://www.stats.gov.cn/sj/zxfb/",
     "link_re": r'href="(\.?/?\d{6}/t\d{8}_\d+\.html)"'},
    # 这一页常有就业、工资口径的解读，关键词过滤后信噪比更好
    {"id": "D-stats-jd", "name": "国家统计局 数据解读", "tier": "T1", "level": "E1",
     "kind": "list", "url": "https://www.stats.gov.cn/sj/sjjd/",
     "link_re": r'href="(\.?/?\d{6}/t\d{8}_\d+\.html)"',
     "focus_kw": ["就业", "工资", "招聘", "毕业生", "劳动力", "求职"]},
]

# 全局关注词：命中这些词的标题优先抓正文、优先评分
FOCUS_WORDS = ["就业", "招聘", "毕业生", "考公", "公务员", "校招", "薪资", "工资",
               "岗位", "求职", "失业", "见习", "社保", "试用期", "劳动"]


def seed_sources(conn) -> None:
    """内置源写进表里；已经有的不覆盖用户改动。"""
    for src in DAILY_SOURCES:
        row = conn.execute("SELECT 1 FROM daily_sources WHERE id=?", (src["id"],)).fetchone()
        if row:
            continue
        conn.execute(
            """INSERT INTO daily_sources(id,name,url,kind,tier,level,link_re,focus_kw,
               builtin,enabled,created_at) VALUES(?,?,?,?,?,?,?,?,1,1,?)""",
            (src["id"], src["name"], src["url"], src["kind"], src["tier"], src["level"],
             src.get("link_re", ""), json.dumps(src.get("focus_kw") or [], ensure_ascii=False),
             _now()))
    conn.commit()


def list_sources(conn, enabled_only: bool = False) -> list[dict]:
    sql = "SELECT * FROM daily_sources"
    if enabled_only:
        sql += " WHERE enabled=1"
    sql += " ORDER BY builtin DESC, created_at"
    out = []
    for r in conn.execute(sql):
        d = dict(r)
        try:
            d["focus_kw"] = json.loads(d["focus_kw"] or "[]")
        except Exception:
            d["focus_kw"] = []
        out.append(d)
    return out


def add_source(conn, *, name: str, url: str, kind: str = "rss", tier: str = "T2",
               level: str = "E2", link_re: str = "", focus_kw: list | None = None) -> str:
    name = (name or "").strip()
    url = (url or "").strip()
    if not name or not url.startswith(("http://", "https://")):
        raise ValueError("名称必填，链接必须是 http(s)")
    if kind not in ("rss", "list"):
        raise ValueError("类型只能是 rss 或 list")
    if kind == "list" and not link_re:
        raise ValueError("列表页必须给提取规则（正则）")
    sid = "U-" + hashlib.sha256((url + name).encode()).hexdigest()[:8]
    conn.execute(
        """INSERT OR REPLACE INTO daily_sources(id,name,url,kind,tier,level,link_re,focus_kw,
           builtin,enabled,created_at) VALUES(?,?,?,?,?,?,?,?,0,1,?)""",
        (sid, name, url, kind, tier if tier in ("T1", "T2", "T3") else "T2",
         level if level in ("E1", "E2", "E3", "E4") else "E2",
         link_re, json.dumps(focus_kw or [], ensure_ascii=False), _now()))
    conn.commit()
    return sid


def set_source_enabled(conn, sid: str, enabled: bool) -> None:
    cur = conn.execute("UPDATE daily_sources SET enabled=? WHERE id=?", (1 if enabled else 0, sid))
    if cur.rowcount != 1:
        raise ValueError("订阅源不存在")
    conn.commit()


def delete_source(conn, sid: str) -> None:
    row = conn.execute("SELECT builtin FROM daily_sources WHERE id=?", (sid,)).fetchone()
    if not row:
        raise ValueError("订阅源不存在")
    if row["builtin"]:
        raise ValueError("内置源不能删，只能停用")
    conn.execute("DELETE FROM daily_sources WHERE id=?", (sid,))
    conn.commit()


def mark_source(conn, sid: str, ok: bool, note: str = "") -> None:
    conn.execute("UPDATE daily_sources SET last_ok=?, last_error=? WHERE id=?",
                 (_now() if ok else "", "" if ok else note[:200], sid))
    conn.commit()


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _today() -> str:
    return date.today().isoformat()


# ---------------------------------------------------------------- 存储

SCHEMA = """
CREATE TABLE IF NOT EXISTS fetch_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id   TEXT NOT NULL,
    url         TEXT NOT NULL,
    fetched_at  TEXT NOT NULL,
    status      TEXT NOT NULL,
    n_items     INTEGER NOT NULL DEFAULT 0,
    note        TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS daily_items (
    fp          TEXT PRIMARY KEY,
    url         TEXT NOT NULL,
    title       TEXT NOT NULL,
    source_id   TEXT NOT NULL,
    published   TEXT NOT NULL DEFAULT '',
    score1      INTEGER,
    score2      INTEGER,
    score_avg   INTEGER,
    disagree    INTEGER NOT NULL DEFAULT 0,
    cluster     TEXT NOT NULL DEFAULT '',
    status      TEXT NOT NULL DEFAULT 'pending',
    card_id     TEXT NOT NULL DEFAULT '',
    claim       TEXT NOT NULL DEFAULT '',
    level       TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_daily_day ON daily_items(created_at);
CREATE TABLE IF NOT EXISTS daily_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS daily_sources (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    url         TEXT NOT NULL,
    kind        TEXT NOT NULL DEFAULT 'list',
    tier        TEXT NOT NULL DEFAULT 'T2',
    level       TEXT NOT NULL DEFAULT 'E2',
    link_re     TEXT NOT NULL DEFAULT '',
    focus_kw    TEXT NOT NULL DEFAULT '[]',
    builtin     INTEGER NOT NULL DEFAULT 0,
    enabled     INTEGER NOT NULL DEFAULT 1,
    last_ok     TEXT NOT NULL DEFAULT '',
    last_error  TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL
);
"""


def connect(db: Path | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(db or DEFAULT_DB)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(daily_items)")}
    if "prompt_hash" not in cols:
        conn.execute("ALTER TABLE daily_items ADD COLUMN prompt_hash TEXT DEFAULT ''")
        conn.commit()
    seed_sources(conn)
    return conn


def _meta_get(conn, key: str, default: str = "0") -> str:
    row = conn.execute("SELECT value FROM daily_meta WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def _meta_set(conn, key: str, value: str) -> None:
    conn.execute("INSERT INTO daily_meta(key,value) VALUES(?,?) "
                 "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
    conn.commit()


def budget_left(conn) -> dict:
    day = _today()
    cards = conn.execute(
        "SELECT COUNT(*) FROM daily_items WHERE created_at LIKE ? AND status='kept'",
        (day + "%",)).fetchone()[0]
    llms = int(_meta_get(conn, f"llm:{day}", "0"))
    return {"cards_left": max(0, MAX_CARDS_PER_DAY - cards),
            "llm_left": max(0, MAX_LLM_PER_DAY - llms),
            "cards_used": cards, "llm_used": llms}


def spend_llm(conn, n: int = 1) -> None:
    day = _today()
    key = f"llm:{day}"
    _meta_set(conn, key, str(int(_meta_get(conn, key, "0")) + n))


# ---------------------------------------------------------------- 抓取

def _safe_opener():
    """只跟随 http(s) 重定向，且每一跳都重新校验目标地址。"""
    class _Redirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            safeurl.check(newurl)          # 重定向到内网直接抛错
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    opener = urllib.request.build_opener(_Redirect)
    return opener


def fetch(url: str, timeout: int = 15) -> str:
    safeurl.check(url)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with _safe_opener().open(req, timeout=timeout) as resp:
        raw = resp.read(MAX_FETCH_BYTES + 1)
        if len(raw) > MAX_FETCH_BYTES:
            raise ValueError(f"内容超过 {MAX_FETCH_BYTES} 字节上限")
        enc = resp.headers.get_content_charset() or "utf-8"
        return raw.decode(enc, "ignore")


def extract(source: dict, html: str) -> list[dict]:
    """从列表页或 RSS 里取候选。"""
    if source["kind"] == "rss":
        return _extract_rss(html, source)
    return _extract_list(html, source)


def _extract_rss(xml: str, source: dict) -> list[dict]:
    items = []
    for m in re.finditer(r"<item>(.*?)</item>", xml, re.S):
        block = m.group(1)
        title = _tag(block, "title")
        link = _tag(block, "link")
        if title and link:
            items.append({"title": title, "url": link, "published": _tag(block, "pubDate")})
    return items


def _tag(block: str, name: str) -> str:
    m = re.search(rf"<{name}[^>]*>(.*?)</{name}>", block, re.S)
    if not m:
        return ""
    return re.sub(r"<!\[CDATA\[(.*?)\]\]>", r"\1", m.group(1), flags=re.S).strip()


def _extract_list(html: str, source: dict) -> list[dict]:
    base = source["url"]
    rx = re.compile(source["link_re"])
    seen, out = set(), []
    for m in rx.finditer(html):
        href = m.group(1)
        url = _absolute(base, href)
        if url in seen:
            continue
        seen.add(url)
        title = _title_near(html, m.start())
        if not title:
            continue
        out.append({"title": title, "url": url, "published": _date_in(href)})
    return out


def _absolute(base: str, href: str) -> str:
    from urllib.parse import urljoin
    return urljoin(base, href)


def _title_near(html: str, pos: int) -> str:
    """在锚点附近取标题文本。"""
    start = html.rfind("<a", 0, pos)
    end = html.find("</a>", pos)
    if start == -1 or end == -1:
        return ""
    frag = html[start:end]
    text = re.sub(r"<[^>]+>", "", frag)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:120]


def _date_in(s: str) -> str:
    m = re.search(r"(\d{4})(\d{2})(\d{2})", s)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    m = re.search(r"/(\d{4})(\d{2})/", s)
    return f"{m.group(1)}-{m.group(2)}-01" if m else ""


# ---------------------------------------------------------------- 判重与聚簇

def fingerprint(title: str, url: str) -> str:
    norm = re.sub(r"[\s\W_]+", "", title or "") + "|" + url
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:24]


def _bigrams(text: str) -> set[str]:
    t = re.sub(r"[\s\W_]+", "", text or "")
    return {t[i:i + 2] for i in range(len(t) - 1)}


def similarity(a: str, b: str) -> float:
    """标题字符二元组 Jaccard，比纯哈希稳。"""
    A, B = _bigrams(a), _bigrams(b)
    if not A or not B:
        return 0.0
    return len(A & B) / len(A | B)


CLUSTER_SIM = float(os.getenv("DAILY_CLUSTER_SIM", "0.62"))


def cluster_key(title: str) -> str:
    """粗聚簇用：标题实词排序后哈希，仍然留着做兜底标识。"""
    stop = set("的 了 和 与 及 在 是 为 对 从 到 年 月 日 关于 情况 通知 公告 发布")
    toks = [t for t in re.split(r"[\s，。、：；（）()《》\-—]+", title or "")
            if t and t not in stop and len(t) > 1]
    toks.sort()
    return hashlib.sha256("".join(toks[:8]).encode()).hexdigest()[:12]


def find_cluster(conn, title: str, day: str) -> str:
    """在同一天的已收条目里找最像的一条，够像就并入它的簇。"""
    best, best_sim = "", 0.0
    for row in conn.execute(
            "SELECT title, cluster FROM daily_items WHERE created_at LIKE ? LIMIT 200",
            (day + "%",)):
        sim = similarity(title, row["title"])
        if sim > best_sim:
            best, best_sim = row["cluster"], sim
    return best if best_sim >= CLUSTER_SIM else ""


# ---------------------------------------------------------------- 评分

SCORE_PROMPT = """你在为一个「毕业生就业决策助手」筛选每日行业信息。

先问一句：一个正在找第一份工作的普通毕业生，看完这条会改变他接下来的动作吗？
（投哪个行业、考不考公、什么时候投、要不要考证、能拿多少钱）

三个标准：
1. 直接关系到岗位供给、招录条件、薪资水平、求职时间窗、行业景气；
2. 是具体可核对的事实（数字、条件、时间），不是观点或情绪；
3. 越不容易过期越好。

跟「毕业生找第一份工作」无关的，一律给 0–20 分，哪怕它本身是重要数据
（比如房地产投资、妇女儿童纲要、艺术展演这类）。

只回一行 JSON，不要别的：
{"score": 0-100 的整数, "level": "E1|E2|E3|E4", "claim": "一句话事实，不超过 60 字，必须含具体数字或条件，不含评价"}
分数低于 40 表示不值得入库。"""


def score_item(title: str, body: str, llm) -> tuple[int, int, str, str]:
    """跑两次，第二次把提示顺序颠倒，减少单次抖动。"""
    def once(swap: bool) -> tuple[int, str, str]:
        user = (f"标题：{title}\n\n正文节选：{body[:1200]}" if not swap
                else f"正文节选：{body[:1200]}\n\n标题：{title}")
        out = llm(SCORE_PROMPT, user) or ""
        m = re.search(r"\{.*\}", out, re.S)
        if not m:
            return (0, "", "")
        try:
            d = json.loads(m.group(0))
        except Exception:
            return (0, "", "")
        try:
            score = int(d.get("score", 0))
        except Exception:
            score = 0
        return (max(0, min(100, score)), str(d.get("level", ""))[:2],
                str(d.get("claim", ""))[:120])

    s1, l1, c1 = once(False)
    s2, l2, c2 = once(True)
    level = l1 or l2
    claim = c1 or c2
    return s1, s2, level, claim


# ---------------------------------------------------------------- 主流程

def run(conn, *, sources=None, fetch_fn=fetch, llm=None, day: str | None = None) -> dict:
    """跑一轮采集。fetch_fn 和 llm 可注入，方便离线测试。

    sources 不传时，从库里的订阅源表读（内置源 + 用户加的），只跑启用的。
    """
    if sources is None:
        seed_sources(conn)
        sources = [s for s in list_sources(conn, enabled_only=True)]
        for s in sources:
            s.setdefault("link_re", s.get("link_re") or "")
    day = day or _today()
    report = {"started": _now(), "sources": [], "kept": [], "dropped": 0,
              "skipped_dup": 0, "budget_hit": False, "budget": budget_left(conn)}

    for src in sources:
        entry = {"id": src["id"], "name": src["name"], "status": "ok", "items": 0, "note": ""}
        try:
            html = fetch_fn(src["url"])
            cands = extract(src, html)
            focus = src.get("focus_kw") or []
            if focus:
                cands = [c for c in cands if any(k in c["title"] for k in focus)]
            # 关注词命中的排前面
            cands.sort(key=lambda c: -sum(1 for k in FOCUS_WORDS if k in c["title"]))
            cands = cands[:6]
            entry["items"] = len(cands)
        except Exception as exc:
            entry["status"] = "failed"
            entry["note"] = str(exc)[:120]
            conn.execute(
                "INSERT INTO fetch_log(source_id,url,fetched_at,status,n_items,note) "
                "VALUES(?,?,?,?,0,?)",
                (src["id"], src["url"], _now(), "failed", entry["note"]))
            conn.commit()
            report["sources"].append(entry)
            continue

        for cand in cands:
            fp = fingerprint(cand["title"], cand["url"])
            if conn.execute("SELECT 1 FROM daily_items WHERE fp=?", (fp,)).fetchone():
                report["skipped_dup"] += 1
                continue

            left = budget_left(conn)
            if left["cards_left"] <= 0 or left["llm_left"] < 2:
                report["budget_hit"] = True
                break

            body = ""
            try:
                body = _plain(fetch_fn(cand["url"]))[:2000]
            except Exception:
                pass

            if llm is None:
                s1 = s2 = 0
                level, claim = src.get("level", "E3"), cand["title"][:60]
            else:
                s1, s2, level, claim = score_item(cand["title"], body or cand["title"], llm)
                spend_llm(conn, 2)

            avg = (s1 + s2) // 2
            disagree = 1 if abs(s1 - s2) >= DISAGREE_GAP else 0
            cluster = find_cluster(conn, cand["title"], day) or cluster_key(cand["title"])
            # 同一簇里已经入过库的，这条不再重复入库
            twin = conn.execute(
                "SELECT card_id, score_avg FROM daily_items WHERE cluster=? AND status='kept' "
                "AND created_at LIKE ? ORDER BY score_avg DESC LIMIT 1",
                (cluster, day + "%")).fetchone()
            if twin and twin["score_avg"] >= 0:
                status = "clustered"
            else:
                status = "kept" if avg >= KEEP_SCORE else "dropped"
            # 分歧大照样按均分判，只是入库时标成待核，不丢内容
            needs_review = disagree
            conn.execute(
                """INSERT INTO daily_items(fp,url,title,source_id,published,score1,score2,
                   score_avg,disagree,cluster,status,claim,level,created_at,prompt_hash)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (fp, cand["url"], cand["title"], src["id"], cand.get("published", ""),
                 s1, s2, avg, disagree, cluster, status,
                 claim, level or src.get("level", ""), _now(), PROMPT_HASH))
            if status == "kept":
                card_id = _write_card(conn, src, cand, claim, level, avg, day, needs_review)
                conn.execute("UPDATE daily_items SET card_id=? WHERE fp=?", (card_id, fp))
                report["kept"].append({"title": cand["title"], "score": avg,
                                       "claim": claim, "url": cand["url"],
                                       "card_id": card_id})
            else:
                report["dropped"] += 1
            if status != "kept":
                report.setdefault("not_kept", []).append(
                    {"title": cand["title"], "score": avg, "status": status})

        conn.execute(
            "INSERT INTO fetch_log(source_id,url,fetched_at,status,n_items,note) VALUES(?,?,?,?,?,?)",
            (src["id"], src["url"], _now(), "ok", entry["items"], ""))
        conn.commit()
        report["sources"].append(entry)
        if report["budget_hit"]:
            break

    _meta_set(conn, f"last_run:{day}", _now())
    report["budget"] = budget_left(conn)
    report["finished"] = _now()
    return report


def _plain(html: str) -> str:
    text = re.sub(r"<script.*?</script>", " ", html, flags=re.S | re.I)
    text = re.sub(r"<style.*?</style>", " ", text, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"&nbsp;|&#160;", " ", text)
    return re.sub(r"\s+", " ", text).strip()


CARD_TYPE_BY_SCORE = [(85, "约定卡"), (70, "事实卡"), (0, "趋势卡")]


def _half_life(level: str, card_type: str) -> int:
    base = {"E1": 365, "E2": 180, "E3": 90, "E4": 45}.get(level, 120)
    return int(base * (0.5 if card_type == "趋势卡" else 1))


def _write_card(conn, src: dict, cand: dict, claim: str, level: str,
                score: int, day: str, needs_review: bool = False) -> str:
    """把过线的一条写进知识库：卡片 + 来源绑定。"""
    import uuid
    level = level if level in ("E1", "E2", "E3", "E4") else "E3"
    card_type = next(t for s, t in CARD_TYPE_BY_SCORE if score >= s)
    cid = "C-D" + uuid.uuid4().hex[:8].upper()
    conn.execute(
        """INSERT OR IGNORE INTO sources(id,name,type,tier,url,interval_days,note)
           VALUES(?,?,?,?,?,?,?)""",
        (src["id"], src["name"],
         "institution" if level == "E1" else "secondary",
         src.get("tier", "T2"), src["url"], 7, "每日采集"))
    conn.execute(
        """INSERT INTO knowledge_cards(id,claim_id,card_type,granularity,claim,evidence_level,
           confidence,valid_from,half_life_days,scope,boundary,status,review_reason,created_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (cid, "CL-" + cid, card_type, "L1", claim[:120], level,
         "high" if score >= 80 else "medium", day,
         _half_life(level, card_type), "macro",
         "每日采集，未人工复核",
         "needs_review" if needs_review else "active",
         "两次评分分歧较大" if needs_review else "", _now()))
    conn.execute(
        "INSERT INTO card_sources(card_id,source_id,quote,url,tier) VALUES(?,?,?,?,?)",
        (cid, src["id"], cand["title"][:120], cand["url"], src.get("tier", "T2")))
    conn.commit()
    return cid


def feed(conn, *, url: str = "", text: str = "", title: str = "",
         source_name: str = "手动投喂", llm=None) -> dict:
    """手动投一条：给链接就抓正文，给文字就直接用。"""
    if not url and not text:
        raise ValueError("url 和 text 至少给一个")
    body = text or ""
    if url and not body:
        try:
            body = _plain(fetch(url))[:3000]
        except Exception as exc:
            return {"status": "failed", "note": str(exc)[:120]}
    title = title or (body[:40] or url)
    fp = fingerprint(title, url or body[:80])
    if conn.execute("SELECT 1 FROM daily_items WHERE fp=?", (fp,)).fetchone():
        return {"status": "dup"}

    left = budget_left(conn)
    if left["cards_left"] <= 0 or (llm and left["llm_left"] < 2):
        return {"status": "budget", "budget": left}

    src = {"id": "MANUAL", "name": source_name, "tier": "T2", "level": "E3",
           "url": url or f"manual://{fingerprint(title, body[:80])}"}
    conn.execute(
        """INSERT OR IGNORE INTO sources(id,name,type,tier,url,interval_days,note)
           VALUES(?,?,?,?,?,?,?)""",
        ("MANUAL", source_name, "secondary", "T2", url or f"manual://{fp}", 30, "手动投喂"))
    if llm:
        s1, s2, level, claim = score_item(title, body, llm)
        spend_llm(conn, 2)
    else:
        s1 = s2 = 0
        level, claim = "E3", title[:80]
    avg = (s1 + s2) // 2
    disagree = 1 if abs(s1 - s2) >= DISAGREE_GAP else 0
    status_ = "kept" if avg >= KEEP_SCORE else "dropped"
    conn.execute(
        """INSERT INTO daily_items(fp,url,title,source_id,published,score1,score2,score_avg,
           disagree,cluster,status,claim,level,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (fp, url or f"manual://{fp}", title, "MANUAL", _today(), s1, s2, avg, disagree,
         cluster_key(title), status_, claim, level, _now()))
    card_id = ""
    if status_ == "kept":
        card_id = _write_card(conn, src, {"title": title, "url": url or ""},
                              claim, level, avg, _today(), bool(disagree))
        conn.execute("UPDATE daily_items SET card_id=? WHERE fp=?", (card_id, fp))
    conn.commit()
    return {"status": status_, "score": avg, "claim": claim, "card_id": card_id}


def test_source(source: dict, fetch_fn=fetch) -> dict:
    """试抓一次，只回报条数和样例，不评分不入库。"""
    try:
        html = fetch_fn(source["url"])
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:160], "items": 0, "sample": []}
    try:
        items = extract(source, html)
    except Exception as exc:
        return {"ok": False, "error": f"解析失败：{exc}"[:160], "items": 0, "sample": []}
    focus = source.get("focus_kw") or []
    if focus:
        items = [c for c in items if any(k in c["title"] for k in focus)]
    items.sort(key=lambda c: -sum(1 for k in FOCUS_WORDS if k in c["title"]))
    return {"ok": bool(items), "items": len(items),
            "error": "" if items else "抓到了页面，但没解析出条目；检查提取规则",
            "sample": [c["title"][:60] for c in items[:5]]}


def pending_items(conn, limit: int = 50) -> list[dict]:
    """两次评分分歧、或没过线但接近的条目，等人看一眼。"""
    rows = conn.execute(
        """SELECT fp,url,title,source_id,published,score1,score2,score_avg,status,claim,level,
                  created_at,prompt_hash
           FROM daily_items
           WHERE status IN ('pending','dropped') AND score_avg >= ?
           ORDER BY created_at DESC, score_avg DESC LIMIT ?""",
        (KEEP_SCORE - 25, limit)).fetchall()
    return [dict(r) for r in rows]


def resolve_pending(conn, fp: str, keep: bool, note: str = "") -> dict:
    """人工处理：留就入库，不留就标记忽略。"""
    row = conn.execute("SELECT * FROM daily_items WHERE fp=?", (fp,)).fetchone()
    if not row:
        raise ValueError("条目不存在")
    if row["status"] == "kept" and keep:
        return {"status": "kept", "card_id": row["card_id"], "note": "已经入库了"}

    item = dict(row)
    if keep:
        if not item["card_id"]:
            src = conn.execute("SELECT * FROM daily_sources WHERE id=?",
                               (item["source_id"],)).fetchone()
            src_d = dict(src) if src else {"id": item["source_id"], "name": item["source_id"],
                                           "tier": "T2", "level": item["level"] or "E3",
                                           "url": item["url"]}
            card_id = _write_card(conn, src_d,
                                  {"title": item["title"], "url": item["url"]},
                                  item["claim"] or item["title"][:60],
                                  item["level"] or "E3", item["score_avg"], _today(), False)
            conn.execute("UPDATE daily_items SET card_id=?, status='kept' WHERE fp=?",
                         (card_id, fp))
            conn.commit()
            return {"status": "kept", "card_id": card_id}

    conn.execute("UPDATE daily_items SET status='ignored' WHERE fp=?", (fp,))
    conn.commit()
    return {"status": "ignored"}


def status(conn) -> dict:
    day = _today()
    rows = [dict(r) for r in conn.execute(
        "SELECT status, COUNT(*) n FROM daily_items WHERE created_at LIKE ? GROUP BY status",
        (day + "%",))]
    counts = {r["status"]: r["n"] for r in rows}
    last = conn.execute(
        "SELECT fetched_at,source_id,status,n_items,note FROM fetch_log "
        "ORDER BY id DESC LIMIT 1").fetchone()
    return {
        "today": {"kept": counts.get("kept", 0), "dropped": counts.get("dropped", 0),
                  "pending": counts.get("pending", 0),
                  "clustered": counts.get("clustered", 0)},
        "prompt_hash": PROMPT_HASH,
        "budget": budget_left(conn),
        "last_run": _meta_get(conn, f"last_run:{day}", ""),
        "last_fetch": dict(last) if last else None,
        "sources": [s["name"] for s in DAILY_SOURCES],
    }
