#!/usr/bin/env python3
"""记忆 wiki：把记忆写成可读、可改、可检索的 Markdown 页面，交给 SAG-Wiki 索引。

设计：
- SQLite 仍是事实源；wiki 是「给人看 + 给检索用」的投影。
- 每次写入留快照，用户能回看「三个月前导师怎么看我的」。
- 检索优先用 sag；sag 不可用时退回本地逐行匹配，保证不会因为缺组件而不可用。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import retrieval
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

WIKI_DIR = Path(os.getenv("WIKI_DIR", str(Path(__file__).resolve().parent / "memory-wiki")))

# 每个用户一个根目录：/data/memory-wiki/<user>/。不隔离会互相看到别人的档案。
_tls = threading.local()


def migrate_legacy_root() -> None:
    """老版本 wiki 直接写在根目录下；第一次升级时把内容收进 _default，别让用户觉得数据没了。"""
    import shutil
    legacy = ("档案", "决策", "成长", "对话", "行为", "计划")
    target = WIKI_DIR / "_default"
    for name in legacy:
        src = WIKI_DIR / name
        if not src.is_dir():
            continue
        dst = target / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not dst.exists():
            try:
                shutil.move(str(src), str(dst))
            except Exception:
                pass


def set_user(user_id: str) -> None:
    _tls.user = user_id or "_default"


DEFAULT_USER = os.getenv("COMPANION_USER_ID", "me")


def current_root() -> Path:
    uid = getattr(_tls, "user", None) or DEFAULT_USER
    # 默认用户沿用 _default：老版本的内容迁移后就放在这里，不能让它看不见
    name = "_default" if uid == DEFAULT_USER else _safe(uid)
    return WIKI_DIR / name
WIKI_AUTO_INDEX = os.getenv("WIKI_AUTO_INDEX", "true").strip().lower() in ("1", "true", "yes", "on")
# 检索后端已换成同进程 FTS5（retrieval.py），SAG_BIN 只留给旧数据卷的兼容读取
SAG_HOME = os.getenv("SAG_HOME", os.getenv("HOME", str(Path.home())))

DIM_LABEL = {
    "risk": "风险承受", "time": "时间偏好", "efficacy": "自我效能",
    "style": "决策风格", "social": "社会参照", "reversibility": "可逆性",
}
CONS_LABEL = {
    "status": "当前状态", "education": "学历", "major": "专业", "city_tier": "城市",
    "economic_buffer_months": "能撑几个月", "family_dependency": "家庭经济",
    "city_lock": "地域限制", "fresh_grad": "应届身份", "offers": "手里 offer",
    "exam_track": "考公状态",
}
CONS_ORDER = ["status", "education", "major", "city_tier", "economic_buffer_months",
              "family_dependency", "city_lock", "fresh_grad", "offers", "exam_track"]


def now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def today() -> str:
    return datetime.now().astimezone().strftime("%Y-%m-%d")


def _safe(name: str) -> str:
    return re.sub(r"[^\w\u4e00-\u9fa5\-.]+", "-", name).strip("-")[:60] or "page"


def write_page(rel: str, content: str, *, note: str = "") -> Path:
    """写页面；写完立刻让检索索引失效，避免读到旧内容。"""
    """写页面；旧内容进 .history，保留可回看的历史。只在当前用户的目录下。"""
    retrieval.WIKI_INDEX.invalidate()
    root = current_root()
    path = (root / rel).resolve()
    if root.resolve() not in path.parents:
        raise ValueError("路径越界")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        old = path.read_text(encoding="utf-8")
        if old == content:
            return path
        hist = path.parent / ".history" / path.name
        hist.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")
        (hist / f"{stamp}.md").write_text(old, encoding="utf-8")
    header = f"<!-- updated: {now()} -->\n"
    if note:
        header += f"<!-- note: {note} -->\n"
    path.write_text(header + content, encoding="utf-8")
    return path


def render_constraints(conn: sqlite3.Connection, user_id: str) -> str:
    rows = {r["key"]: r["value"] for r in conn.execute(
        "SELECT key,value FROM constraints WHERE user_id=?", (user_id,))}
    lines = ["# 约束图", "", "> 硬条件优先于性格。这些比「你适合什么」更能决定哪条路现实。", ""]
    for key in CONS_ORDER:
        if key in rows:
            lines.append(f"- **{CONS_LABEL.get(key, key)}**：{rows[key]}")
    for key, val in rows.items():
        if key not in CONS_ORDER:
            lines.append(f"- **{key}**：{val}")
    if not rows:
        lines.append("- 还没有记录。")
    SYNONYM = {
        "status": "当前状态、毕业、待业、在职",
        "education": "学历、本科、专科、硕士",
        "major": "专业、文科、理工",
        "city_tier": "城市、一线、新一线",
        "economic_buffer_months": "经济缓冲、存款、积蓄、能撑多久、空窗期",
        "family_dependency": "家庭、补贴家里、家里给钱",
        "city_lock": "地域、回老家、本省、异地",
        "fresh_grad": "应届、应届生、择业期",
        "offers": "offer、录用、意向",
        "exam_track": "考公、公务员、事业编、省考、国考",
    }
    aliases = "、".join(
        f"{CONS_LABEL.get(k, k)}（{k}；{SYNONYM[k]}）" for k in CONS_ORDER if k in rows)
    if aliases:
        lines += ["", "## 检索别名", "", aliases, ""]
    lines += [f"_更新于 {now()}_", ""]
    return "\n".join(lines)


def render_profile(conn: sqlite3.Connection, user_id: str) -> str:
    rows = [dict(r) for r in conn.execute(
        "SELECT dimension,low,high,evidence_json,counter_json,updated_at FROM profile_dims WHERE user_id=?",
        (user_id,))]
    lines = ["# 画像初值", "",
             "> 只给区间和证据，不给标签。「保守型」这类词不写进档案。", ""]
    for r in rows:
        name = DIM_LABEL.get(r["dimension"], r["dimension"])
        ev = json.loads(r.get("evidence_json") or "[]")
        ct = json.loads(r.get("counter_json") or "[]")
        lines.append(f"## {name}")
        lines.append(f"- 区间：{r['low']:.2f} – {r['high']:.2f}")
        lines.append(f"- 证据：{len(ev)} 条" + (f"（{', '.join(ev[:3])}）" if ev else ""))
        lines.append(f"- 反证：{len(ct)} 条" + ("" if ct else "（暂无，需要补充）"))
        lines.append("")
    if not rows:
        lines.append("- 还没有记录。")
    lines += [f"_更新于 {now()}_", ""]
    return "\n".join(lines)


def render_decisions(conn: sqlite3.Connection, user_id: str) -> str:
    rows = [dict(r) for r in conn.execute(
        """SELECT id,topic,content,confidence,created_at FROM memory_items
           WHERE user_id=? AND layer='medium' AND status='active' ORDER BY created_at DESC LIMIT 50""",
        (user_id,))]
    lines = ["# 决策档案", "", "> 每个决定留下：当时有哪些选项、为什么选、后来怎么样。", ""]
    if not rows:
        lines.append("- 还没有决策记录。")
    for r in rows:
        lines.append(f"## {r['topic']}")
        lines.append(f"- 内容：{r['content']}")
        lines.append(f"- 置信度：{r['confidence']}")
        lines.append(f"- 记录于：{r['created_at']}")
        lines.append("")
    lines += [f"_更新于 {now()}_", ""]
    return "\n".join(lines)


def render_growth(conn: sqlite3.Connection, user_id: str) -> str:
    rows = [dict(r) for r in conn.execute(
        """SELECT topic,content,confidence,created_at FROM memory_items
           WHERE user_id=? AND layer='long' AND status='active' ORDER BY topic, created_at""",
        (user_id,))]
    lines = ["# 成长档案", "", "> 长期层只增版本，不改写；每次修改保留旧值。", ""]
    if not rows:
        lines.append("- 还没有长期记录。")
    for r in rows:
        lines.append(f"## {r['topic']}")
        lines.append(f"- {r['content']}（{r['created_at']}）")
        lines.append("")
    lines += [f"_更新于 {now()}_", ""]
    return "\n".join(lines)


BEHAVIOR_LABEL = {
    "pick": "选了选项", "write": "自己写", "skip": "跳过", "revise": "改了答案",
    "entry_edit": "改档案", "entry_delete": "删档案", "pick_task": "换任务",
    "task_done": "做完", "task_rest": "今天不动", "rename": "改称呼",
    "chat": "说话", "intake_done": "建档完成",
}


def render_behavior_month(conn: sqlite3.Connection, user_id: str, month: str) -> str:
    rows = [dict(r) for r in conn.execute(
        """SELECT kind,detail,chars,created_at FROM behavior_events
           WHERE user_id=? AND substr(created_at,1,7)=? ORDER BY id""", (user_id, month))]
    lines = [f"# {month} 行为记录", "",
             "> 你改了什么、删了什么、跳过什么。只用来调整问你的方式，不做人格判断。", ""]
    if not rows:
        lines.append("- 这个月没有记录。")
    else:
        lines += ["| 时间 | 事件 | 内容 |", "| --- | --- | --- |"]
        for r in rows:
            t = r["created_at"][11:16]
            label = BEHAVIOR_LABEL.get(r["kind"], r["kind"])
            detail = (r["detail"] or "").replace("|", "／")
            if r["chars"]:
                detail += f"（{r['chars']} 字）"
            lines.append(f"| {t} | {label} | {detail} |")
    lines += ["", f"_共 {len(rows)} 条 · 更新于 {now()}_", ""]
    return "\n".join(lines)


def _as_int(value, default: int = 0) -> int:
    """行为字段是自由文本落库的，脏值不能把整条投影链路打死。

    之前 int(r["chars"]) 遇到一条 chars='abc' 就让 sync_user 抛错，
    而调用方又把异常吞掉，表现为"档案页永远不更新"且没有任何提示。
    """
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def render_behavior_overview(conn: sqlite3.Connection, user_id: str) -> str:
    rows = [dict(r) for r in conn.execute(
        "SELECT kind,detail,chars,created_at FROM behavior_events WHERE user_id=? ORDER BY id",
        (user_id,))]
    total = len(rows)
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["kind"]] = counts.get(r["kind"], 0) + 1
    writes = [r for r in rows if r["kind"] == "write"]
    avg_chars = (sum(_as_int(r["chars"]) for r in writes) / len(writes)) if writes else 0
    done = counts.get("task_done", 0)
    rest = counts.get("task_rest", 0)
    finish_rate = (done / (done + rest) * 100) if (done + rest) else 0
    row = conn.execute("SELECT value FROM settings WHERE user_id=? AND key='behavior_log'",
                       (user_id,)).fetchone()
    enabled = "开" if (row["value"] if row else "on") == "on" else "关"

    lines = ["# 行为总览", "",
             f"- 记录开关：**{enabled}**",
             f"- 累计事件：**{total}** 条",
             f"- 自己写：**{counts.get('write', 0)}** 次，平均 {avg_chars:.0f} 字",
             f"- 跳过：**{counts.get('skip', 0)}** 次",
             f"- 改档案：**{counts.get('entry_edit', 0)}** 次；删档案：**{counts.get('entry_delete', 0)}** 次",
             f"- 做完 / 今天不动：**{done} / {rest}**，完成率 {finish_rate:.0f}%",
             "", "## 这些数字怎么用", "",
             "- 只用来决定：问几题、给几个选项、什么时候追问。",
             "- 不用来判断你适合什么职业，也不用来给你分类。",
             "", f"_更新于 {now()}_", ""]
    return "\n".join(lines)


def render_index(conn: sqlite3.Connection, user_id: str, focus: str = "") -> str:
    n_mem = conn.execute(
        "SELECT COUNT(*) FROM memory_items WHERE user_id=? AND status='active'", (user_id,)).fetchone()[0]
    n_ev = conn.execute("SELECT COUNT(*) FROM events WHERE user_id=?", (user_id,)).fetchone()[0]
    lines = [
        "# 记忆 wiki 索引", "",
        f"- 用户：`{user_id}`",
        f"- 当前核心问题：{focus or '未填写'}",
        f"- 原始事件：{n_ev} 条；生效记忆：{n_mem} 条",
        f"- 更新于：{now()}", "",
        "## 页面", "",
        "- [约束图](档案/约束图.md)",
        "- [画像初值](档案/画像.md)",
        "- [决策档案](决策/决策档案.md)",
        "- [成长档案](成长/成长档案.md)",
        "- [行为总览](行为/行为总览.md)",
        "",
        "> 这些页面由应用生成，可读、可改。改完应用会在下一次同步时读到；冲突以应用内的证据为准。",
        "",
    ]
    return "\n".join(lines)


def sync_user(conn: sqlite3.Connection, user_id: str, focus: str = "") -> dict[str, str]:
    """把当前记忆投影成页面；返回写出的相对路径。"""
    out = {}
    out["档案/约束图.md"] = str(write_page("档案/约束图.md", render_constraints(conn, user_id)))
    out["档案/画像.md"] = str(write_page("档案/画像.md", render_profile(conn, user_id)))
    out["决策/决策档案.md"] = str(write_page("决策/决策档案.md", render_decisions(conn, user_id)))
    out["成长/成长档案.md"] = str(write_page("成长/成长档案.md", render_growth(conn, user_id)))
    out["行为/行为总览.md"] = str(write_page("行为/行为总览.md", render_behavior_overview(conn, user_id)))
    months = [r[0] for r in conn.execute(
        "SELECT DISTINCT substr(created_at,1,7) FROM behavior_events WHERE user_id=? ORDER BY 1",
        (user_id,))]
    for m in months:
        rel = f"行为/{m}.md"
        out[rel] = str(write_page(rel, render_behavior_month(conn, user_id, m)))
    for rel, path in sync_docs(conn, user_id):
        out[rel] = path
    out["README.md"] = str(write_page("README.md", render_index(conn, user_id, focus)))
    return out


def append_dialogue(date: str, title: str, body: str) -> Path:
    rel = f"对话/{date}.md"
    path = current_root() / rel
    if path.exists():
        old = path.read_text(encoding="utf-8")
        content = old + f"\n\n## {title}\n\n{body}\n"
    else:
        content = f"# {date} 对话纪要\n\n## {title}\n\n{body}\n"
    return write_page(rel, content, note="追加对话")


# ---------------------------------------------------------------- 检索

def ensure_indexed() -> dict:
    """确保当前用户 wiki 的内存索引是最新的。

    原来是 spawn sag 子进程建索引（一次 356ms 起，最坏 250s），现在用同进程
    的 FTS5 二元组索引：167 个文件约 15ms，文件没变则直接复用。
    """
    root = current_root()
    root.mkdir(parents=True, exist_ok=True)
    if not WIKI_AUTO_INDEX:
        return {"indexed": False, "reason": "WIKI_AUTO_INDEX=false"}
    conn, built = retrieval.WIKI_INDEX.ensure(root)
    if conn is None:
        return {"indexed": False, "reason": "SQLite 缺少 FTS5"}
    return {"indexed": True, "built": built}


def sag_available() -> bool:
    """保留这个函数名给 /wiki/status 用；现在报告的是本地索引是否可用。"""
    try:
        conn, _ = retrieval.WIKI_INDEX.ensure(current_root())
        return conn is not None
    except Exception:
        return False


def search(query: str, k: int = 5) -> dict:
    """本地索引检索；索引不可用时退到逐行扫描。"""
    query = (query or "").strip()
    if not query:
        return {"mode": "none", "hits": []}
    root = current_root()
    root.mkdir(parents=True, exist_ok=True)

    hits = retrieval.WIKI_INDEX.search(root, query, k)
    if hits:
        return {"mode": "index", "hits": hits}
    fallback = _local_scan(query, k)
    if fallback:
        return {"mode": "local", "hits": fallback}
    return {"mode": "index", "hits": []}


def _local_scan(query: str, k: int) -> list[dict]:
    root = current_root()
    hits = []
    if not root.exists():
        return hits
    for path in sorted(root.rglob("*.md")):
        if ".history" in path.parts:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except Exception:
            continue
        for i, line in enumerate(text.splitlines(), 1):
            if query in line:
                hits.append({"file": str(path.relative_to(root)), "line": i, "text": line.strip()[:300]})
                if len(hits) >= k:
                    return hits
    return hits


def read_page(rel: str) -> str | None:
    root = current_root()
    path = (root / rel).resolve()
    if root.resolve() not in path.parents:
        return None
    if not path.exists():
        return None
    return path.read_text(encoding="utf-8")


def list_pages() -> list[dict]:
    root = current_root()
    out = []
    if not root.exists():
        return out
    for path in sorted(root.rglob("*.md")):
        if ".history" in path.parts:
            continue
        st = path.stat()
        out.append({"path": str(path.relative_to(root)),
                    "bytes": st.st_size,
                    "updated": datetime.fromtimestamp(st.st_mtime).astimezone().isoformat(timespec="seconds")})
    return out


def history_of(rel: str) -> list[dict]:
    path = (current_root() / rel).resolve()
    hist = path.parent / ".history" / path.name
    if not hist.exists():
        return []
    return [{"stamp": p.stem, "bytes": p.stat().st_size}
            for p in sorted(hist.glob("*.md"), reverse=True)]


def wipe_user(user_id: str) -> int:
    """只删这个用户自己的 wiki 目录。"""
    import shutil
    uid = user_id or DEFAULT_USER
    # 默认用户实际落在 _default（老卷迁移后的位置），不能用 _safe(uid)
    root = WIKI_DIR / ("_default" if uid == DEFAULT_USER else _safe(uid))
    if not root.exists():
        return 0
    removed = 0
    for name in ("档案", "决策", "成长", "对话", "行为", "计划"):
        d = root / name
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)
            removed += 1
    return removed


def sync_docs(conn, user_id: str) -> list[tuple[str, str]]:
    """把两份生成文档写进 wiki 的「计划」目录。"""
    if not current_root().exists():
        return []
    import docs_gen
    written = []
    for doc_id, meta in docs_gen.DOCS.items():
        try:
            text = docs_gen.build(conn, user_id, doc_id)
        except Exception:
            continue
        rel = f"计划/{meta['title']}.md"
        written.append((rel, str(write_page(rel, text))))
    return written


# ---------------------------------------------------------------- 页面回写

def constraint_page_path() -> Path:
    return current_root() / "档案" / "约束图.md"


def parse_constraints(text: str) -> dict[str, str]:
    """从约束图页面解析出「标签 → 值」。"""
    out = {}
    for line in (text or "").splitlines():
        m = re.match(r"^\s*[-*]\s*\*\*(.+?)\*\*\s*[：:]\s*(.+?)\s*$", line)
        if m:
            out[m.group(1).strip()] = m.group(2).strip()
    return out


def diff_constraints(conn, user_id: str, edited: dict[str, str]) -> dict:
    """对比页面上的值与库里现在的值，只返回真正变了的。"""
    label_to_key = {v: k for k, v in CONS_LABEL.items()}
    current = {r["key"]: r["value"] for r in conn.execute(
        "SELECT key,value FROM constraints WHERE user_id=?", (user_id,))}
    changes, unknown = [], []
    for label, value in edited.items():
        key = label_to_key.get(label)
        if not key:
            unknown.append(label)
            continue
        old = current.get(key, "")
        if value and value != old:
            changes.append({"key": key, "label": label, "from": old, "to": value})
    return {"changes": changes, "unknown": unknown}


def apply_constraint_changes(store, conn, user_id: str, changes: list[dict], event_id: str) -> list[dict]:
    applied = []
    for ch in changes:
        store.set_constraint(conn, user_id, ch["key"], ch["to"], evidence_event_id=event_id)
        applied.append(ch)
    return applied
