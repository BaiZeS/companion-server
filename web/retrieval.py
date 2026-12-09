#!/usr/bin/env python3
"""本地检索：用 SQLite FTS5（中文二元组）替代 SAG 子进程。

为什么换：
- 原路径每次查询 spawn 两次 sag 子进程，实测 3.5s，最坏链路 250s；
- 解析逻辑把 CLI 输出逐行当命中，一次真实结果被拆成 5 条假命中；
- 容器里还常驻一个 21 线程的 sag 服务，只为这条产品不调的路径。

做法：把中文切成二元组当词（"现金缓冲" -> 现金 金缓 缓冲），
用 FTS5 的 phrase 查询还原连续匹配。索引 167 个文件约 15ms，查询 <5ms。
"""
from __future__ import annotations

import re
import sqlite3
import threading
from pathlib import Path

CJK = re.compile(r"[\u4e00-\u9fff]")
WORD = re.compile(r"[A-Za-z0-9_]+")
HEADING = re.compile(r"^(#{1,4})\s*(.+?)\s*$")

_LOCK = threading.Lock()


def available(conn: sqlite3.Connection) -> bool:
    try:
        conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS _p USING fts5(x)")
        conn.execute("DROP TABLE IF EXISTS _p")
        return True
    except sqlite3.Error:
        return False


def tokens(text: str) -> str:
    """中文按二元组切，英文数字按词切，中间用空格分开。"""
    out: list[str] = []
    for run in re.findall(r"[\u4e00-\u9fff]+|[A-Za-z0-9_]+", text or ""):
        if CJK.match(run):
            if len(run) == 1:
                out.append(run)
            else:
                out.extend(run[i:i + 2] for i in range(len(run) - 1))
        else:
            out.append(run.lower())
    return " ".join(out)


def phrase_query(text: str) -> str:
    """把查询变成 FTS5 phrase：相邻词必须连续出现，等价于子串匹配。"""
    toks = tokens(text)
    if not toks:
        return ""
    return '"' + toks.replace('"', "") + '"'


def _split_sections(text: str) -> list[tuple[str, str]]:
    sections: list[tuple[str, str]] = []
    heading, buf = "", []
    for line in text.splitlines():
        m = HEADING.match(line)
        if m:
            if heading or buf:
                sections.append((heading, "\n".join(buf).strip()))
            heading, buf = m.group(2), []
        else:
            buf.append(line)
    if heading or buf:
        sections.append((heading, "\n".join(buf).strip()))
    return [(h, b) for h, b in sections if (h or b)]


def build_index(conn: sqlite3.Connection, root: Path) -> int:
    conn.execute("DROP TABLE IF EXISTS wiki_fts")
    conn.execute("CREATE VIRTUAL TABLE wiki_fts USING fts5(path, heading, body, body_tok)")
    rows = []
    for path in sorted(root.rglob("*.md")):
        if any(part.startswith(".") for part in path.parts):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        rel = str(path.relative_to(root))
        for heading, body in _split_sections(text):
            if not body and not heading:
                continue
            rows.append((rel, heading, body, tokens(body + " " + heading)))
    if rows:
        conn.executemany(
            "INSERT INTO wiki_fts(path, heading, body, body_tok) VALUES(?,?,?,?)", rows)
    conn.commit()
    return len(rows)


def _signature(root: Path) -> tuple:
    files = [p for p in root.rglob("*.md") if not any(x.startswith(".") for x in p.parts)]
    if not files:
        return (0, 0.0, 0)
    mtimes, total = [], 0
    for p in files:
        try:
            st = p.stat()
        except OSError:
            continue
        # 纳秒级：同一秒内改两次也要能被识别，否则索引会拿到旧内容
        mtimes.append(st.st_mtime_ns)
        total += st.st_size
    return (len(files), max(mtimes) if mtimes else 0, total)


class WikiIndex:
    """按目录缓存的内存索引；文件变了才重建。"""

    def __init__(self) -> None:
        self._conn: sqlite3.Connection | None = None
        self._sig: tuple | None = None

    def ensure(self, root: Path) -> tuple[sqlite3.Connection | None, int]:
        sig = _signature(root)
        with _LOCK:
            if self._conn is not None and self._sig == sig:
                return self._conn, 0
            conn = sqlite3.connect(":memory:")
            if not available(conn):
                conn.close()
                return None, 0
            n = build_index(conn, root)
            self._conn, self._sig = conn, sig
            return conn, n

    def invalidate(self) -> None:
        with _LOCK:
            self._sig = None

    def _query(self, conn: sqlite3.Connection, expr: str, k: int) -> list[dict]:
        try:
            rows = conn.execute(
                "SELECT path, heading, body, rank FROM wiki_fts "
                "WHERE body_tok MATCH ? ORDER BY rank LIMIT ?", (expr, k)).fetchall()
        except sqlite3.Error:
            return []
        return [{"file": r[0], "heading": r[1], "text": (r[2] or "")[:400],
                 "score": round(-float(r[3] or 0), 4)} for r in rows]

    def search(self, root: Path, query: str, k: int = 5) -> list[dict]:
        conn, _ = self.ensure(root)
        if conn is None:
            return []
        expr = phrase_query(query)
        if not expr:
            return []
        hits = self._query(conn, expr, k)
        if hits:
            return hits
        # 一次没命中就重建再试一次：某些文件系统的时间戳精度只有秒级，
        # 刚写进去的内容可能还不在索引里。只重建一次，成本可控。
        self.invalidate()
        conn, _ = self.ensure(root)
        return self._query(conn, expr, k) if conn is not None else []


WIKI_INDEX = WikiIndex()


_CARD_CACHE: dict[str, sqlite3.Connection] = {}
_CARD_LOCK = threading.Lock()


def card_index(conn: sqlite3.Connection) -> sqlite3.Connection | None:
    """知识库是只读的，索引建一次就够（418 张卡，约 5ms）。"""
    key = str(id(conn))
    with _CARD_LOCK:
        if key in _CARD_CACHE:
            return _CARD_CACHE[key]
        rows = conn.execute("SELECT rowid, claim FROM knowledge_cards").fetchall()
        fts = sqlite3.connect(":memory:")
        try:
            fts.execute("CREATE VIRTUAL TABLE c USING fts5(tok)")
            fts.executemany("INSERT INTO c(rowid, tok) VALUES(?,?)",
                            [(r[0], tokens(r[1] or "")) for r in rows])
        except sqlite3.Error:
            fts.close()
            return None
        _CARD_CACHE[key] = fts
        return fts


def search_cards(conn: sqlite3.Connection, text: str, k: int = 4) -> list[dict]:
    """按一句话在知识库里找卡（二元组 phrase 匹配）。"""
    expr = phrase_query(text)
    if not expr:
        return []
    fts = card_index(conn)
    if fts is None:
        return []
    try:
        hits = [h[0] for h in fts.execute(
            "SELECT rowid FROM c WHERE tok MATCH ? ORDER BY rank LIMIT ?", (expr, k)).fetchall()]
    except sqlite3.Error:
        return []
    if not hits:
        return []
    marks = ",".join("?" for _ in hits)
    fetched = {r["rowid"]: dict(r) for r in conn.execute(
        f"SELECT rowid,* FROM knowledge_cards WHERE rowid IN ({marks})", hits)}
    return [fetched[h] for h in hits if h in fetched]

STOP_BIGRAMS = set("""
我的 你的 他的 她的 我们 你们 他们 这个 那个 一个 一下 一些 什么 怎么 为什么 可以 应该
就是 还是 但是 因为 所以 如果 现在 最近 有点 一点 真的 觉得 感觉 已经 没有 不是 有点
""".split())


def _bigrams(text: str) -> list[str]:
    out = []
    for run in re.findall(r"[\u4e00-\u9fff]+", text or ""):
        if len(run) == 1:
            continue
        out.extend(run[i:i + 2] for i in range(len(run) - 1))
    for w in re.findall(r"[A-Za-z0-9_]+", text or ""):
        if len(w) >= 2:
            out.append(w.lower())
    return [t for t in out if t not in STOP_BIGRAMS]


_CARD_DOCS: tuple[str, list[list[str]], dict[str, float]] | None = None


def _card_corpus(conn: sqlite3.Connection):
    """418 张卡的二元组倒排 + idf，进程内只算一次。"""
    global _CARD_DOCS
    key = str(id(conn))
    if _CARD_DOCS and _CARD_DOCS[0] == key:
        return _CARD_DOCS[1], _CARD_DOCS[2]
    rows = conn.execute("SELECT rowid, claim FROM knowledge_cards").fetchall()
    docs: list[list[str]] = []
    df: dict[str, int] = {}
    for _, claim in rows:
        grams = set(_bigrams(claim or ""))
        docs.append(sorted(grams))
        for g in grams:
            df[g] = df.get(g, 0) + 1
    n = max(1, len(rows))
    idf = {g: __import__("math").log(1 + n / (1 + c)) for g, c in df.items()}
    _CARD_DOCS = (key, docs, idf)
    return docs, idf


TERM_CACHE: dict[str, set[str]] = {}


def _card_terms(conn: sqlite3.Connection) -> set[str]:
    """语料里出现过的全部中文片段（2–5 字）与英文词。

    不做分词，用「语料里出现过的片段」当词典：用户句子里能命中语料的片段，
    就是这张卡能接住的词。这比汉字二元组准得多（二元组会把「心理治疗」
    和「试用期」里的「理」「期」混在一起）。
    """
    key = str(id(conn))
    if key in TERM_CACHE:
        return TERM_CACHE[key]
    terms: set[str] = set()
    for (claim,) in conn.execute("SELECT claim FROM knowledge_cards"):
        text = claim or ""
        for run in re.findall(r"[\u4e00-\u9fff]+", text):
            for n in (2, 3, 4, 5):
                for i in range(len(run) - n + 1):
                    terms.add(run[i:i + n])
        for w in re.findall(r"[A-Za-z][A-Za-z0-9_]{1,}", text):
            terms.add(w.lower())
    TERM_CACHE[key] = terms
    return terms


def search_cards_scored(conn: sqlite3.Connection, text: str, k: int = 4,
                        min_score: float = 1.0, allow_short: bool = False) -> list[dict]:
    """按「语料锚定的最长匹配词」打分取卡。

    整句 phrase 几乎必然 0 命中（实测 0/8）；纯二元组又会把噪声词算进来。
    这里取两者之间：只用语料里真实出现过的片段，长度越长权重越高。
    """
    vocab = _card_terms(conn)
    raw = []
    for run in re.findall(r"[\u4e00-\u9fff]+", text or ""):
        for n in (5, 4, 3, 2):
            for i in range(len(run) - n + 1):
                piece = run[i:i + n]
                if piece in vocab and piece not in STOP_BIGRAMS:
                    raw.append(piece)
    for w in re.findall(r"[A-Za-z][A-Za-z0-9_]{1,}", text or ""):
        if w.lower() in vocab:
            raw.append(w.lower())
    terms = sorted(set(raw), key=lambda t: -len(t))[:12]
    # 只有「够长」或「够专」的词才算命中：否则「公司」「工作」这类通用词
    # 会把任何一句话都接到一张无关卡上。
    SPECIFIC_2 = {"简历", "试用", "竞业", "考公", "应届", "工资", "离职", "面试",
                  "违约", "社保", "户口", "租房", "跳槽", "实习", "转正", "加班"}
    if not allow_short and not any(len(t) >= 3 or t in SPECIFIC_2 for t in terms):
        return []
    if not terms:
        return []
    rows = conn.execute("SELECT rowid, claim FROM knowledge_cards").fetchall()
    scored = []
    for rowid, claim in rows:
        body = claim or ""
        hits = [t for t in terms if t in body]
        if not hits:
            continue
        score = sum(len(t) ** 1.5 for t in hits)
        scored.append((score, rowid, hits))
    scored.sort(reverse=True)
    best = scored[0][0] if scored else 0
    if not scored or best < min_score:
        return []
    ids = [s[1] for s in scored[:k] if s[0] >= best * 0.5]
    marks = ",".join("?" for _ in ids)
    fetched = {r["rowid"]: dict(r) for r in conn.execute(
        f"SELECT rowid,* FROM knowledge_cards WHERE rowid IN ({marks})", ids)}
    return [fetched[i] for i in ids if i in fetched]
