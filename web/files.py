#!/usr/bin/env python3
"""个人文件留存层：登记、落盘、去重、删除。

解析与抽取在后续模块，这里只保证四件事：
- 原文件按用户隔离存放，磁盘文件名不用用户输入（防路径穿越）；
- 同一用户同一内容只存一份；
- 删除是真删，文件和记录一起没；
- 类型与大小有硬限制。
"""
from __future__ import annotations

import hashlib
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

MAX_BYTES = int(os.getenv("FILE_MAX_BYTES", str(20 * 1024 * 1024)))
QUOTA_BYTES = int(os.getenv("FILE_QUOTA_BYTES", str(200 * 1024 * 1024)))
ROOT = Path(os.getenv("FILES_DIR", str(Path(__file__).resolve().parent / "data" / "files")))

ALLOWED_EXT = {".pdf", ".docx", ".doc", ".jpg", ".jpeg", ".png", ".webp"}
KINDS = {
    "resume": "简历",
    "contract": "劳动合同/offer",
    "transcript": "成绩单/证书",
    "social": "社保公积金",
    "resignation": "离职证明",
}


def init_db(conn: sqlite3.Connection) -> None:
    conn.execute(
        """CREATE TABLE IF NOT EXISTS files(
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            name TEXT NOT NULL,
            kind TEXT NOT NULL,
            mime TEXT NOT NULL DEFAULT '',
            bytes INTEGER NOT NULL,
            sha256 TEXT NOT NULL,
            path TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'stored',
            created_at TEXT NOT NULL,
            UNIQUE(user_id, sha256)
        )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_files_user ON files(user_id)")
    conn.commit()


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _user_root(user_id: str) -> Path:
    # 用户目录名只保留安全字符，避免 uid 里带 ../ 之类
    safe = "".join(ch for ch in (user_id or "me") if ch.isalnum() or ch in "-_") or "me"
    return ROOT / safe


def usage(conn: sqlite3.Connection, user_id: str) -> int:
    row = conn.execute("SELECT COALESCE(SUM(bytes),0) FROM files WHERE user_id=?", (user_id,)).fetchone()
    return int(row[0] or 0)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def save(conn: sqlite3.Connection, user_id: str, name: str, kind: str, data: bytes, mime: str = "") -> dict:
    """存一份原文件。重复内容返回已有记录，并标 duplicate=True。"""
    kind = (kind or "").strip()
    if kind not in KINDS:
        raise ValueError("kind")
    ext = Path(name or "").suffix.lower()
    if ext not in ALLOWED_EXT:
        raise ValueError("ext")
    if not data:
        raise ValueError("empty")
    if len(data) > MAX_BYTES:
        raise ValueError("size")
    if usage(conn, user_id) + len(data) > QUOTA_BYTES:
        raise ValueError("quota")

    digest = _sha(data)
    row = conn.execute("SELECT * FROM files WHERE user_id=? AND sha256=?", (user_id, digest)).fetchone()
    if row:
        out = dict(row)
        out["duplicate"] = True
        return out

    fid = uuid.uuid4().hex
    dest_dir = _user_root(user_id)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / (fid + ext)
    dest.write_bytes(data)

    conn.execute(
        "INSERT INTO files(id,user_id,name,kind,mime,bytes,sha256,path,status,created_at)"
        " VALUES(?,?,?,?,?,?,?,?,?,?)",
        (fid, user_id, Path(name).name[:120], kind, mime, len(data), digest, str(dest), "stored", _now()),
    )
    conn.commit()
    out = dict(conn.execute("SELECT * FROM files WHERE id=?", (fid,)).fetchone())
    out["duplicate"] = False
    return out


def list_files(conn: sqlite3.Connection, user_id: str) -> list[dict]:
    rows = conn.execute(
        "SELECT id,name,kind,mime,bytes,status,created_at FROM files WHERE user_id=? ORDER BY created_at DESC",
        (user_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def get(conn: sqlite3.Connection, user_id: str, file_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM files WHERE user_id=? AND id=?", (user_id, file_id)).fetchone()
    return dict(row) if row else None


def delete(conn: sqlite3.Connection, user_id: str, file_id: str) -> bool:
    row = get(conn, user_id, file_id)
    if not row:
        return False
    path = Path(row["path"])
    root = _user_root(user_id).resolve()
    try:
        if root in path.resolve().parents:
            path.unlink(missing_ok=True)
    except OSError:
        pass
    conn.execute("DELETE FROM files WHERE user_id=? AND id=?", (user_id, file_id))
    conn.commit()
    return True
