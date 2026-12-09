#!/usr/bin/env python3
"""账号密码：注册、登录、改密码。

口令用 PBKDF2-HMAC-SHA256 存，salt 每人独立，格式 pbkdf2$迭代数$salt$hash。
登录失败按用户名计数，连错 5 次锁 10 分钟。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import secrets
from datetime import datetime, timedelta, timezone

ITERATIONS = 200_000
MIN_LEN = 8
USERNAME_RE = re.compile(r"^[a-zA-Z0-9_\u4e00-\u9fa5-]{3,24}$")

# 登录失败计数落库：重启不清零；同时按用户名和 IP 两个维度记
FAIL_WINDOW = 600      # 10 分钟窗口
FAIL_LIMIT = 5         # 同一用户名 5 次锁住
IP_FAIL_LIMIT = 30     # 同一 IP 30 次锁住（防换用户名撞库）


def _ensure_fail_table(conn) -> None:
    conn.execute(
        """CREATE TABLE IF NOT EXISTS login_fails (
            scope     TEXT NOT NULL,
            key       TEXT NOT NULL,
            n         INTEGER NOT NULL DEFAULT 0,
            first_at  TEXT NOT NULL,
            last_at   TEXT NOT NULL,
            PRIMARY KEY (scope, key)
        )""")
    conn.commit()


def _bump(conn, scope: str, key: str) -> None:
    _ensure_fail_table(conn)
    now = _now()
    row = conn.execute("SELECT n,first_at FROM login_fails WHERE scope=? AND key=?",
                       (scope, key)).fetchone()
    if not row:
        conn.execute("INSERT INTO login_fails(scope,key,n,first_at,last_at) VALUES(?,?,1,?,?)",
                     (scope, key, now.isoformat(timespec="seconds"), now.isoformat(timespec="seconds")))
    else:
        first = datetime.fromisoformat(row["first_at"])
        if (now - first).total_seconds() > FAIL_WINDOW:
            conn.execute("UPDATE login_fails SET n=1,first_at=?,last_at=? WHERE scope=? AND key=?",
                         (now.isoformat(timespec="seconds"), now.isoformat(timespec="seconds"),
                          scope, key))
        else:
            conn.execute("UPDATE login_fails SET n=n+1,last_at=? WHERE scope=? AND key=?",
                         (now.isoformat(timespec="seconds"), scope, key))
    conn.commit()


def _count(conn, scope: str, key: str) -> int:
    _ensure_fail_table(conn)
    row = conn.execute("SELECT n,first_at FROM login_fails WHERE scope=? AND key=?",
                       (scope, key)).fetchone()
    if not row:
        return 0
    first = datetime.fromisoformat(row["first_at"])
    if (_now() - first).total_seconds() > FAIL_WINDOW:
        conn.execute("DELETE FROM login_fails WHERE scope=? AND key=?", (scope, key))
        conn.commit()
        return 0
    return int(row["n"])


def _clear(conn, scope: str, key: str) -> None:
    _ensure_fail_table(conn)
    conn.execute("DELETE FROM login_fails WHERE scope=? AND key=?", (scope, key))
    conn.commit()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS)
    return "pbkdf2${}${}${}".format(
        ITERATIONS,
        base64.b64encode(salt).decode(),
        base64.b64encode(dk).decode())


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iters, salt_b64, hash_b64 = stored.split("$")
        if algo != "pbkdf2":
            return False
        salt = base64.b64decode(salt_b64)
        want = base64.b64decode(hash_b64)
        got = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(iters))
        return hmac.compare_digest(got, want)
    except Exception:
        return False


def check_username(name: str) -> str:
    n = (name or "").strip()
    if not USERNAME_RE.match(n):
        raise ValueError("用户名 3–24 位，只能是中英文、数字、下划线或横线")
    return n


def check_password(pw: str) -> str:
    p = pw or ""
    if len(p) < MIN_LEN:
        raise ValueError(f"密码至少 {MIN_LEN} 位")
    if p.isdigit():
        raise ValueError("密码别用纯数字")
    return p


def _now() -> datetime:
    return datetime.now(timezone.utc).astimezone()


def locked(conn=None, username: str = "", ip: str = "") -> bool:
    """锁判定：有 conn 走库（重启不清零），没有就退化成不锁。"""
    if conn is None:
        return False
    if username and _count(conn, "user", username) >= FAIL_LIMIT:
        return True
    if ip and _count(conn, "ip", ip) >= IP_FAIL_LIMIT:
        return True
    return False


def record_fail(conn=None, username: str = "", ip: str = "") -> None:
    if conn is None:
        return
    if username:
        _bump(conn, "user", username)
    if ip:
        _bump(conn, "ip", ip)


def clear_fail(conn=None, username: str = "", ip: str = "") -> None:
    if conn is None:
        return
    if username:
        _clear(conn, "user", username)


def ensure_columns(conn) -> None:
    """老库补列：accounts 之前只有 user_id/token/name/active。"""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(accounts)")}
    if "username" not in cols:
        conn.execute("ALTER TABLE accounts ADD COLUMN username TEXT")
    if "password_hash" not in cols:
        conn.execute("ALTER TABLE accounts ADD COLUMN password_hash TEXT DEFAULT ''")
    if "skill_token" not in cols:
        conn.execute("ALTER TABLE accounts ADD COLUMN skill_token TEXT")
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_accounts_username ON accounts(username)")
    conn.commit()


def register(store, conn, username: str, password: str) -> dict:
    ensure_columns(conn)
    name = check_username(username)
    pw = check_password(password)
    row = conn.execute("SELECT user_id FROM accounts WHERE username=?", (name,)).fetchone()
    if row:
        raise ValueError("这个名字已经有人用了")
    token = secrets.token_urlsafe(32)
    store.create_account(conn, name, token, name)
    conn.execute("UPDATE accounts SET username=?, password_hash=? WHERE user_id=?",
                 (name, hash_password(pw), name))
    conn.commit()
    return {"user_id": name, "token": token}


def login(conn, username: str, password: str, ip: str = "") -> dict:
    ensure_columns(conn)
    name = (username or "").strip()
    if locked(conn, name, ip):
        raise PermissionError("试错次数太多，过十分钟再来")
    row = conn.execute(
        "SELECT user_id,token,password_hash,active FROM accounts WHERE username=?", (name,)).fetchone()
    if not row or not row["password_hash"] or not verify_password(password, row["password_hash"]):
        record_fail(conn, name, ip)
        raise PermissionError("用户名或密码不对")
    if not row["active"]:
        raise PermissionError("这个账号已停用")
    clear_fail(conn, name, ip)
    return {"user_id": row["user_id"], "token": row["token"]}


def change_password(conn, user_id: str, old: str, new: str) -> None:
    ensure_columns(conn)
    row = conn.execute(
        "SELECT password_hash FROM accounts WHERE user_id=?", (user_id,)).fetchone()
    if not row or not verify_password(old, row["password_hash"] or ""):
        raise PermissionError("原密码不对")
    conn.execute("UPDATE accounts SET password_hash=? WHERE user_id=?",
                 (hash_password(check_password(new)), user_id))
    conn.commit()
