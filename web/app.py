#!/usr/bin/env python3
"""个人成长导师：独立 Web 服务（stdlib + SQLite）。

- 应用拥有数据：/data/app.sqlite3
- 知识库只读：/app/data/kb.sqlite3
- 应用 token 可写；Skill token 只读，仅 /api/v1/skill/*
"""
from __future__ import annotations

import gzip
import hashlib
import hmac
import secrets
import shutil
import json
import os
import sqlite3
import sys
import urllib.parse
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
from memory import store  # noqa: E402
from kb import query as kb_query  # noqa: E402
import retrieval  # noqa: E402
import intake as intake_mod  # noqa: E402
import chat as chat_mod  # noqa: E402
import wiki as wiki_mod  # noqa: E402
import today as today_mod  # noqa: E402
import week as week_mod  # noqa: E402
import followup as followup_mod  # noqa: E402
import decision as decision_mod  # noqa: E402
import review as review_mod  # noqa: E402
import quota as quota_mod  # noqa: E402
import docs_gen  # noqa: E402
import notify as notify_mod  # noqa: E402
import auth as auth_mod  # noqa: E402
import style as style_mod  # noqa: E402
import research as research_mod  # noqa: E402
import proactive  # noqa: E402
import prefs as prefs_mod  # noqa: E402
import memory_agent  # noqa: E402
from kb import daily as daily_mod  # noqa: E402
import threading
import time  # noqa: E402

# 同一用户的对话串行处理：并发消息会让「追问—回答」错位
# 轻量限流：进程内滑动窗口，够挡住脚本批量刷；重启清零可接受
_RATE: dict[str, list] = {}
_RATE_GUARD = threading.Lock()
_EVIDENCE_CACHE: dict[str, dict | None] = {}   # 知识库只读，依据只算一次


def safe_error(exc: Exception, fallback: str = "请求没有成功，稍后再试") -> str:
    """给用户看的错误文案：已知的校验类异常照实说，其它一律不透出内部细节。"""
    text = str(exc)
    if isinstance(exc, (ValueError, PermissionError)) and len(text) <= 60:
        return text
    if "Connection" in type(exc).__name__ or "sqlite" in type(exc).__module__:
        print(f"internal error: {type(exc).__name__}: {text}", flush=True)
        return fallback
    bad = ("SELECT", "INSERT", "UPDATE", "DELETE", "no such", "constraint", "Traceback")
    if any(k in text for k in bad):
        print(f"internal error: {type(exc).__name__}: {text}", flush=True)
        return fallback
    return text[:120] if text else fallback


def as_int(value, default=None):
    """把外部传进来的「数字」安全转成 int；非法就返回 default，避免脏数据写进库。"""
    if value is None or value == "":
        return default
    try:
        n = int(value)
    except (TypeError, ValueError):
        return default
    return n if -10**9 < n < 10**9 else default


def _clamp(value, default: int, lo: int, hi: int) -> int:
    """查询参数转成区间内的整数：非法回退默认值，负数与超大值一律夹住。

    之前 int(q.get("limit")) 会两种翻车：传 abc 时把 Python 的报错原文回给用户；
    传 -1 时被 SQLite 当成"不限条数"，一次请求就能把整张表读出来。
    """
    n = as_int(value, default)
    if n is None:
        return default
    return max(lo, min(hi, n))


def as_bool(value, default=False) -> bool:
    """只认明确的真/假，避免 bool("false") 为 True 这类坑。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        v = value.strip().lower()
        if v in ("1", "true", "yes", "on", "y"):
            return True
        if v in ("0", "false", "no", "off", "n", ""):
            return False
    return default


def clip(text, limit: int = 2000) -> str:
    return str(text or "")[:limit]


def rate_ok(key: str, limit: int, window: int = 60) -> bool:
    """window 秒内同一 key 最多 limit 次。"""
    now = time.monotonic()
    with _RATE_GUARD:
        hits = [t for t in _RATE.get(key, []) if now - t < window]
        if len(hits) >= limit:
            _RATE[key] = hits
            return False
        hits.append(now)
        _RATE[key] = hits
        # 顺手清理过期 key，避免无限增长
        if len(_RATE) > 5000:
            for k in [k for k, v in _RATE.items() if not v or now - v[-1] > 600]:
                _RATE.pop(k, None)
        return True


# 每个用户一把锁：同一个人串行（保证追问状态不错位），不同人互不影响
_USER_LOCKS: dict[str, threading.Lock] = {}
_USER_LOCKS_GUARD = threading.Lock()


_USER_LOCKS_USED: dict[str, float] = {}


def user_lock(user_id: str) -> threading.Lock:
    with _USER_LOCKS_GUARD:
        lock = _USER_LOCKS.get(user_id)
        if lock is None:
            lock = threading.Lock()
            _USER_LOCKS[user_id] = lock
        _USER_LOCKS_USED[user_id] = time.time()
        # 长时间不用且没被占用的锁回收掉，避免注册量一大字典无限增长
        if len(_USER_LOCKS) > 2000:
            now = time.time()
            idle = [u for u, ts in _USER_LOCKS_USED.items()
                    if now - ts > 3600 and not _USER_LOCKS[u].locked() and u != user_id]
            for u in idle[:len(_USER_LOCKS) - 1000]:
                _USER_LOCKS.pop(u, None)
                _USER_LOCKS_USED.pop(u, None)
        return lock

KB_DB = Path(os.getenv("KB_DB", BASE / "kb" / "data" / "kb.sqlite3"))
APP_DB = Path(os.getenv("APP_DB", Path(__file__).parent / "data" / "app.sqlite3"))
APP_TOKEN = os.getenv("APP_TOKEN", "dev-app-token")
SKILL_TOKEN = os.getenv("SKILL_TOKEN", "dev-skill-token")
DEFAULT_USER = os.getenv("COMPANION_USER_ID", "me")

# 多用户：每个请求按 token 解析出用户，放在线程局部里
import threading as _threading

_tls = _threading.local()


def current_user() -> str:
    return getattr(_tls, "uid", DEFAULT_USER)


def resolve_user(token: str) -> str | None:
    """token → user_id。主 token 对默认用户；其余查账号表（读写 token 与只读 skill token）。"""
    if token == APP_TOKEN:
        return DEFAULT_USER
    if SKILL_TOKEN and token == SKILL_TOKEN:
        return DEFAULT_USER
    if not token:
        return None
    conn = app_conn()
    try:
        row = conn.execute("SELECT user_id FROM accounts WHERE token=? AND active=1",
                           (token,)).fetchone()
        if row:
            return row["user_id"]
        row = conn.execute(
            "SELECT user_id FROM accounts WHERE skill_token=? AND active=1", (token,)).fetchone()
        return row["user_id"] if row else None
    except Exception:
        return None
    finally:
        conn.close()
APP_PUBLIC_URL = os.getenv("APP_PUBLIC_URL", "http://127.0.0.1:8080")
STATIC = Path(__file__).parent / "static"
MAX_BODY = int(os.getenv("MAX_BODY_BYTES", "1000000"))
MAX_MESSAGE = int(os.getenv("MAX_MESSAGE_CHARS", "4000"))
RATE_REGISTER = int(os.getenv("RATE_REGISTER_PER_HOUR", "10"))
RATE_CHAT = int(os.getenv("RATE_CHAT_PER_MINUTE", "30"))
READ_ONLY = os.getenv("READ_ONLY", "false").strip().lower() in ("1", "true", "yes", "on")
LOG_LEVEL = os.getenv("LOG_LEVEL", "info").strip().lower()
_LOG_LEVELS = {"debug": 10, "info": 20, "warn": 30, "warning": 30, "error": 40}


SEED_KB = Path(__file__).resolve().parents[1] / "kb" / "data" / "kb.sqlite3"


def ensure_kb() -> None:
    """数据卷是空的就把镜像里带的知识库放过去，保证全新部署能起来。"""
    if KB_DB.exists() and KB_DB.stat().st_size > 0:
        return
    if SEED_KB.exists():
        KB_DB.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(SEED_KB, KB_DB)
        print(f"已初始化知识库：{KB_DB}", flush=True)
        return
    raise SystemExit(f"知识库不存在，镜像里也没有种子库：{KB_DB}")


def migrate_derived_tokens(conn) -> None:
    """历史版本里默认用户的 token 写成 app-<skill_token>，等于只读凭据能提权，换成随机值。"""
    rows = conn.execute(
        "SELECT user_id,token,skill_token FROM accounts WHERE token LIKE 'app-%'").fetchall()
    for row in rows:
        derived = "app-" + (row["skill_token"] or "")
        if row["token"] == derived or not row["skill_token"]:
            conn.execute("UPDATE accounts SET token=? WHERE user_id=?",
                         (secrets.token_urlsafe(28), row["user_id"]))
    conn.commit()


def init_app() -> None:
    ensure_kb()
    try:
        wiki_mod.migrate_legacy_root()
    except Exception as exc:
        print(f"wiki 迁移失败：{exc}", flush=True)
    APP_DB.parent.mkdir(parents=True, exist_ok=True)
    conn = store.init_db(APP_DB)
    proactive.init(conn)
    store.create_user(conn, DEFAULT_USER)
    try:
        auth_mod.ensure_columns(conn)   # 老库补列：用户名、密码、skill 密钥
    except Exception:
        pass
    try:
        migrate_derived_tokens(conn)
    except Exception as exc:
        print(f"token 迁移失败：{exc}", flush=True)
    conn.close()


def kb_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{KB_DB}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def decision_budget() -> bool:
    """给决策模型的额度检查：有额度就消耗一次。"""
    conn = app_conn()
    try:
        if not quota_mod.allowed(conn, current_user(), "decision"):
            return False
        quota_mod.consume(conn, current_user(), "decision")
        return True
    finally:
        conn.close()


SKILL_SRC = Path(__file__).resolve().parents[1] / "skill"

SKILL_ENV_TMPL = """# 个人成长导师 Skill 配置（{user}）
# 把这一份放在 skill 目录下，或直接 export 到环境变量
COMPANION_URL={url}
COMPANION_SKILL_TOKEN={token}
"""


def skill_token_for(token: str, user_id: str) -> str:
    """给下载包用的只读 token：账号有自己的就用，默认用户回退到环境里的 SKILL_TOKEN。"""
    conn = app_conn()
    try:
        row = conn.execute("SELECT skill_token FROM accounts WHERE user_id=?", (user_id,)).fetchone()
    finally:
        conn.close()
    if row and row["skill_token"]:
        return row["skill_token"]
    if user_id == DEFAULT_USER and SKILL_TOKEN:
        return SKILL_TOKEN
    return ""


def build_skill_zip(token: str, user_id: str) -> bytes:
    """把 skill 目录打包，附带这个用户自己的密钥和一份安装说明。"""
    import io
    import zipfile

    buf = io.BytesIO()
    url = APP_PUBLIC_URL if APP_PUBLIC_URL.startswith("http") else f"http://{APP_PUBLIC_URL}"
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        if SKILL_SRC.exists():
            for path in SKILL_SRC.rglob("*"):
                if not path.is_file():
                    continue
                if path.suffix == ".pyc" or "__pycache__" in path.parts:
                    continue
                zf.writestr(f"companion-skill/{path.relative_to(SKILL_SRC)}",
                            path.read_bytes())
        zf.writestr("companion-skill/.env", SKILL_ENV_TMPL.format(
            user=user_id, url=url, token=token))
        zf.writestr("companion-skill/接入说明.md", f"""# 怎么接入

这个包是给 **{user_id}** 的，里面的密钥只能读，不能改任何数据。

## 1. 解压

```bash
unzip companion-skill-{user_id}.zip
cd companion-skill
```

## 2. 设环境变量

```bash
export COMPANION_URL="{url}"
export COMPANION_SKILL_TOKEN="{token}"
```

或者直接 `set -a; source .env; set +a`。

## 3. 试一下

```bash
python3 client.py profile_summary
```

出 JSON 就通了。

## 4. 装进 agent

- Claude Code / Codex：把整个 `companion-skill/` 复制到 skills 目录
- DSH：复制到 `~/.dsh/skills/companion-mentor/`

`SKILL.md` 已经写好名字和描述，会被自动识别。

## 5. 密钥

- 这个密钥绑定你的账号，只能读你自己的数据。
- 在应用「更多 → Skill 接入」里可以随时换掉；换了以后旧的立刻失效。
""")
    return buf.getvalue()


INGEST_LOCK = threading.Lock()


def kb_write_conn() -> sqlite3.Connection:
    """知识库可写连接（采集用）。首次使用会自动建采集表。"""
    conn = sqlite3.connect(KB_DB, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=30000")
        conn.executescript(daily_mod.SCHEMA)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(daily_items)")}
        if "prompt_hash" not in cols:
            conn.execute("ALTER TABLE daily_items ADD COLUMN prompt_hash TEXT DEFAULT ''")
        daily_mod.seed_sources(conn)
    except Exception:
        pass
    return conn


def ingest_llm(system: str, user: str) -> str:
    """给采集流水线用的模型调用。"""
    if not chat_mod.model_configured():
        return ""
    try:
        return chat_mod._call_llm([{"role": "system", "content": system},
                                   {"role": "user", "content": user}])
    except Exception:
        return ""


def run_ingest() -> dict:
    """同一时间只允许一轮采集。"""
    if not INGEST_LOCK.acquire(blocking=False):
        return {"error": "上一轮还没跑完", "busy": True}
    conn = kb_write_conn()
    try:
        return daily_mod.run(conn, llm=ingest_llm)
    finally:
        conn.close()
        INGEST_LOCK.release()


def ingest_status() -> dict:
    conn = kb_write_conn()
    try:
        st = daily_mod.status(conn)
        rows = [dict(r) for r in conn.execute(
            "SELECT title,score_avg,level,card_id,claim FROM daily_items "
            "WHERE created_at LIKE ? AND status='kept' ORDER BY score_avg DESC LIMIT 8",
            (daily_mod._today() + "%",))]
        st["today_cards"] = rows
        return st
    finally:
        conn.close()


def ingest_scheduler() -> None:
    """每天早上跑一次；没配模型就不跑（评分没意义）。"""
    # 默认关闭：实测 5 天只产出 4 张与目标人群无关的宏观卡，且 0 张可达对话检索。
    # 需要时手动 POST /api/v1/ingest/run，或把 DAILY_INGEST_ENABLED 打开。
    if os.getenv("DAILY_INGEST_ENABLED", "false").lower() not in ("1", "true", "yes", "on"):
        return
    hour = int(os.getenv("DAILY_INGEST_HOUR", "7"))
    time.sleep(60)   # 启动后先等一分钟，别和首次请求抢锁
    while True:
        try:
            now = datetime.now().astimezone()
            if now.hour >= hour and chat_mod.model_configured():
                conn = kb_write_conn()
                try:
                    done = conn.execute(
                        "SELECT value FROM daily_meta WHERE key=?",
                        (f"last_run:{daily_mod._today()}",)).fetchone()
                finally:
                    conn.close()
                if not done:
                    print("daily ingest start", flush=True)
                    rep = run_ingest()
                    print(f"daily ingest done: kept={len(rep.get('kept', []))}", flush=True)
        except Exception as exc:
            print(f"daily ingest failed: {exc}", flush=True)
        time.sleep(1800)


def is_skill_token(token: str) -> bool:
    conn = app_conn()
    try:
        row = conn.execute(
            "SELECT 1 FROM accounts WHERE skill_token=? AND active=1", (token,)).fetchone()
        return bool(row)
    except Exception:
        return False
    finally:
        conn.close()


def app_conn() -> sqlite3.Connection:
    return store.init_db(APP_DB)


def card_dict(row) -> dict:
    d = dict(row)
    return d


class Handler(BaseHTTPRequestHandler):
    timeout = 30          # 单个请求最多占线程 30 秒
    protocol_version = "HTTP/1.1"
    server_version = "Companion/0.1"

    # ---------- helpers ----------
    def log_message(self, fmt, *args):
        if _LOG_LEVELS.get(LOG_LEVEL, 20) <= 20:
            sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def is_admin(self) -> bool:
        """默认用户视为管理员；普通注册用户不是。"""
        tok = self.raw_token() or ""
        if tok and APP_TOKEN and hmac.compare_digest(tok, APP_TOKEN):
            return True
        return current_user() == DEFAULT_USER and token_role(tok) == "app"

    def version_string(self) -> str:
        return "Companion"

    def _security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                         "script-src 'self' 'unsafe-inline'; frame-ancestors 'none'")

    def send_bytes(self, code: int, body: bytes, ctype: str, disposition: str = "") -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self._security_headers()
        self.send_header("Cache-Control", "no-store")
        if disposition:
            self.send_header("Content-Disposition", disposition)
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, code: int, payload: dict | list) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._security_headers()
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def fail(self, code: int, message: str) -> None:
        self.send_json(code, {"error": message})

    def body(self) -> dict:
        try:
            n = int(self.headers.get("Content-Length", "0"))
        except (TypeError, ValueError):
            raise ValueError("Content-Length 非法")
        if n < 0:
            # 负数会让 read() 退化成 readall()，一直等客户端关闭连接
            raise ValueError("Content-Length 非法")
        if n > MAX_BODY:
            raise ValueError("请求体过大")
        if n == 0:
            raw = b"{}"
        else:
            chunks, got = [], 0
            while got < n:
                chunk = self.rfile.read(min(n - got, 65536))
                if not chunk:
                    raise ValueError("请求体不完整")
                chunks.append(chunk)
                got += len(chunk)
            raw = b"".join(chunks)
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            raise ValueError("JSON 非法")
        if not isinstance(data, dict):
            raise ValueError("请求体必须是对象")
        return data

    def raw_token(self) -> str:
        auth = self.headers.get("Authorization", "")
        if auth.lower().startswith("bearer "):
            return auth[7:].strip()
        return self.headers.get("X-API-Token", "").strip()

    def token_role(self) -> str | None:
        token = self.raw_token()
        if token and hmac.compare_digest(token, APP_TOKEN):
            return "app"
        if token and SKILL_TOKEN and hmac.compare_digest(token, SKILL_TOKEN):
            return "skill"
        # 每个用户自己的只读 skill 密钥
        if token and is_skill_token(token):
            return "skill"
        # 账号 token 也按应用角色处理，用户由 resolve_user 解析
        if token and resolve_user(token):
            return "app"
        return None

    def require(self, role: str = "app", write: bool = False) -> bool:
        got = self.token_role()
        if got is None:
            self.fail(401, "缺少或错误的 token")
            return False
        # 解析出这次请求属于谁
        tok = self.raw_token()
        uid = resolve_user(tok) if tok else None
        _tls.uid = uid or DEFAULT_USER
        wiki_mod.set_user(_tls.uid)     # wiki 目录按人分，必须等这里解析完
        if role == "app" and got != "app":
            self.fail(403, "该接口需要应用 token")
            return False
        if write and READ_ONLY:
            self.fail(403, "服务处于只读模式（READ_ONLY=true）")
            return False
        return True

    def json_query(self) -> dict:
        parsed = urllib.parse.urlparse(self.path)
        return {k: v[-1] for k, v in urllib.parse.parse_qs(parsed.query).items()}

    def route_path(self) -> str:
        return urllib.parse.urlparse(self.path).path

    _COMPRESSIBLE = {".html", ".css", ".js", ".json", ".svg", ".txt", ".md"}

    def _static_target(self, path: str) -> Path | None:
        rel = "index.html" if path in ("", "/") else path.lstrip("/")
        if rel.startswith("static/"):
            rel = rel[len("static/"):]
        target = (STATIC / rel).resolve()
        if STATIC.resolve() not in target.parents and target != STATIC.resolve():
            return None
        return target if target.is_file() else None

    @staticmethod
    def _ctype(target: Path) -> str:
        types = {
            ".html": "text/html; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".js": "application/javascript; charset=utf-8",
            ".svg": "image/svg+xml",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".png": "image/png",
            ".webp": "image/webp",
            ".ico": "image/x-icon",
            ".woff2": "font/woff2",
            ".json": "application/json; charset=utf-8",
            ".txt": "text/plain; charset=utf-8",
            ".md": "text/markdown; charset=utf-8",
        }
        return types.get(target.suffix.lower(), "application/octet-stream")

    def serve_static(self, path: str, head_only: bool = False) -> None:
        """静态资源：ETag + 304 + gzip。

        原来每个响应都是 no-store、不压缩、不支持 HEAD —— 每次切页都把
        91.6KB 明文重下一遍，弱网首屏要多一秒。带 ETag 后重复访问只回 304。
        """
        target = self._static_target(path)
        if target is None:
            self.fail(404, "文件不存在")
            return
        raw = target.read_bytes()
        etag = '"%s"' % hashlib.sha1(raw).hexdigest()[:20]
        inm = (self.headers.get("If-None-Match") or "").strip()
        if inm and etag in [t.strip() for t in inm.split(",")]:
            self.send_response(304)
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", "no-cache")
            self._security_headers()
            self.end_headers()
            return

        body = raw
        encoded = False
        if (target.suffix in self._COMPRESSIBLE and len(raw) >= 512
                and "gzip" in (self.headers.get("Accept-Encoding") or "").lower()):
            body = gzip.compress(raw, 6)
            encoded = True

        self.send_response(200)
        self.send_header("Content-Type", self._ctype(target))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("ETag", etag)
        self.send_header("Vary", "Accept-Encoding")
        if encoded:
            self.send_header("Content-Encoding", "gzip")
        # HTML 走 no-cache（每次都校验，靠 ETag 省流量）；静态子资源允许短期复用
        self.send_header("Cache-Control",
                         "no-cache" if target.suffix == ".html" else "public, max-age=300, must-revalidate")
        self._security_headers()
        self.end_headers()
        if not head_only:
            self.wfile.write(body)

    def do_HEAD(self):
        path = self.route_path()
        if path == "/health":
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", "2")
            self._security_headers()
            self.end_headers()
            return
        if path == "/" or path.startswith("/static/"):
            return self.serve_static(path, head_only=True)
        self.send_response(404)
        self.send_header("Content-Length", "0")
        self.end_headers()

    # ---------- data ----------
    def profile_summary(self) -> dict:
        conn = app_conn()
        dims = [dict(r) for r in conn.execute("SELECT * FROM profile_dims WHERE user_id=?", (current_user(),))]
        cons = [dict(r) for r in conn.execute("SELECT * FROM constraints WHERE user_id=?", (current_user(),))]
        mem = [dict(r) for r in conn.execute(
            "SELECT layer,COUNT(*) AS n FROM memory_items WHERE user_id=? AND status='active' GROUP BY layer", (current_user(),))]
        conn.close()
        return {"user_id": current_user(), "dimensions": dims, "constraints": cons,
                "memories": {r["layer"]: r["n"] for r in mem},
                "one_line": "；".join(f"{r['key']}={r['value']}" for r in cons[:4]) or "约束图未填"}

    def profile_detail(self, dimension: str) -> dict:
        conn = app_conn()
        row = conn.execute("SELECT * FROM profile_dims WHERE user_id=? AND dimension=?", (current_user(), dimension)).fetchone()
        if not row:
            conn.close()
            return {"user_id": current_user(), "dimension": dimension, "status": "insufficient"}
        out = dict(row)
        ids = json.loads(out.get("evidence_json") or "[]")
        if ids:
            marks = ",".join("?" for _ in ids)
            out["evidence"] = [dict(r) for r in conn.execute(
                f"SELECT id,kind,content,occurred_at,source FROM events WHERE user_id=? AND id IN ({marks}) ORDER BY occurred_at",
                [current_user(), *ids])]
        else:
            out["evidence"] = []
        conn.close()
        return out

    def kb_evidence(self):
        """给任务挂一条依据：返回 keyword -> {claim, level, valid_from}。

        知识库是只读的，同一个关键词的结果进程内不会变，所以缓存放在模块级：
        否则每次打开「今天」都要把 418 张卡扫一遍（实测 30ms 里有 20ms 花在这）。
        """
        import taskbook

        cache = _EVIDENCE_CACHE

        def lookup(keyword: str):
            if keyword in cache:
                return cache[keyword]
            hits = self.kb_lookup(keyword, 4)
            # 只挂"约定卡"：法律/规则/硬条件这类真能改变行动的依据。
            # 市场类事实卡（某平台出了新功能、某年录取比）当背景可以，
            # 挂在「今天做什么」下面就是噪音，宁可不给。
            strict = [h for h in hits
                      if h.get("card_type") == "约定卡" and h.get("evidence_level") in ("E1", "E2")]
            # 同一关键词可能命中多张卡：优先"字面含这个词"的那张，
            # 否则「试用期」会挂到边远地区招录条款上去。
            exact = sorted([h for h in strict if keyword in (h.get("claim") or "")],
                           key=lambda h: len(h.get("claim") or ""))
            cache[keyword] = taskbook.basis_from_cards(exact or strict)
            return cache[keyword]

        return lookup

    def kb_lookup(self, keyword: str, limit: int = 2) -> list[dict]:
        """按关键词取知识卡：先走 FTS5 二元组索引，取不到再退 LIKE。

        原来的 LIKE '%词%' 只能命中字面包含，418 张卡里只有 23% 能被
        对话的 13 个硬编码关键词碰到；二元组索引让「投递」「简历」这类
        短词也能匹配到不同写法的同一件事。
        """
        conn = kb_conn()
        try:
            # 对话里只用“够长或够专”的词命中；不再允许任意 2 字词，减少噪声卡
            rows = retrieval.search_cards_scored(conn, keyword, limit, allow_short=False)
            if not rows:
                rows = kb_query.search(conn, keyword=keyword, limit=limit)
            out = []
            for r in rows:
                srcs = r.get("sources") or []
                if not srcs and r.get("id"):
                    # retrieval.search_cards_scored 不带 card_sources；在同一个连接里补上
                    srcs = [dict(x) for x in conn.execute(
                        "SELECT cs.source_id,cs.quote,cs.url,cs.tier,s.name AS source_name "
                        "FROM card_sources cs LEFT JOIN sources s ON s.id=cs.source_id "
                        "WHERE cs.card_id=?", (r.get("id"),))]
                out.append({"id": r.get("id"), "claim": r.get("claim"),
                            "card_type": r.get("card_type"), "evidence_level": r.get("evidence_level"),
                            "valid_from": r.get("valid_from"), "sources": srcs[:2]})
            return out
        finally:
            conn.close()

    def knowledge(self, keyword: str | None, card_type: str | None = None, granularity: str | None = None) -> list[dict]:
        conn = kb_conn()
        rows = kb_query.search(conn, card_type=card_type, granularity=granularity, keyword=keyword, limit=10)
        conn.close()
        return rows

    def decision(self, data: dict) -> dict:
        question = str(data.get("question", "")).strip()
        keyword = str(data.get("keyword", "")).strip() or question[:12]
        cards = self.knowledge(keyword) if keyword else []

        # 有模型就走模型：证据照样摆出来，但结论由模型写，仍受证据约束
        if cards:
            conn = app_conn()
            try:
                cons = [dict(r) for r in conn.execute(
                    "SELECT key,value FROM constraints WHERE user_id=?", (current_user(),))]
            finally:
                conn.close()
            draft = chat_mod.decision_draft(question, cards=cards, constraints=cons)
            if draft and draft.get("结论"):
                return {
                    "status": "ok", "mode": "llm", "question": question,
                    "sections": {
                        "结论": draft["结论"],
                        "依据": [{"id": c["id"], "claim": c["claim"], "type": c["card_type"],
                                  "level": c["evidence_level"], "valid_from": c["valid_from"],
                                  "sources": [{"name": s.get("source_name"), "url": s.get("url"),
                                               "tier": s.get("tier")}
                                              for s in c.get("sources", [])]} for c in cards[:3]],
                        "模型补充依据": draft.get("依据", ""),
                        "边界与反例": cards[0].get("boundary", ""),
                        "下一步": [x.strip("- ").strip() for x in
                                   (draft.get("下一步") or "").splitlines() if x.strip("- ").strip()][:3],
                    },
                }
        if not cards:
            return {
                "status": "insufficient", "mode": "template", "question": question,
                "sections": {
                    "结论": "现有知识库没有足够证据回答，不能给结论。",
                    "依据": [], "边界与反例": "不生成替代事实。",
                    "待确认三件事": ["目标岗位/路径", "经济缓冲月数", "截止日期"],
                    "下一步": ["补一条对应岗位/项目的原始条件", "7 天内做一个可逆小动作"],
                    "复盘点": "补齐证据后再评估。",
                },
            }
        top = cards[0]
        return {
            "status": "ok", "mode": "template", "question": question,
            "sections": {
                "结论": f"按现有证据，可先确认：{top['claim']}",
                "依据": [{"id": c["id"], "claim": c["claim"], "type": c["card_type"],
                          "level": c["evidence_level"], "valid_from": c["valid_from"],
                          "sources": [{"name": s.get("source_name"), "url": s.get("url"), "tier": s.get("tier")}
                                      for s in c.get("sources", [])]} for c in cards[:3]],
                "边界与反例": top.get("boundary", ""),
                "待确认三件事": ["你的专业/学历是否满足硬条件", "你的经济缓冲能支撑几个月", "你的截止日期是什么"],
                "下一步": ["把三项写成一行事实", "查 1 个对应岗位/项目的原始条件", "7 天内做一个可逆的小动作"],
                "复盘点": "7 天后回看动作是否完成、证据是否过期。",
            },
        }

    def memory_list(self, keyword: str | None = None) -> list[dict]:
        conn = app_conn()
        rows = [dict(r) for r in conn.execute(
            "SELECT id,layer,kind,topic,content,confidence,status,sensitivity,importance,"
            "occurred_at,subject_key,evidence_quote,source_turn_id,created_at,updated_at,last_used_at,use_count "
            "FROM memory_items WHERE user_id=? AND status IN ('active','proposed') ORDER BY updated_at DESC",
            (current_user(),))]
        conn.close()
        if keyword:
            rows = [r for r in rows if keyword in r["content"] or keyword in r["topic"]]
        return rows

    def event_list(self, limit: int = 30) -> list[dict]:
        conn = app_conn()
        rows = [dict(r) for r in conn.execute(
            "SELECT id,kind,content,occurred_at,source,sensitivity FROM events WHERE user_id=? ORDER BY occurred_at DESC LIMIT ?",
            (current_user(), limit))]
        conn.close()
        return rows

    # ---------- GET ----------
    # ---------- SSE ----------
    _streamed = False

    def sse_open(self) -> None:
        self._streamed = True
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")   # 反代不要缓冲，否则退化成一次性输出
        self.send_header("Connection", "close")
        self._security_headers()
        self.end_headers()
        self.close_connection = True

    def sse_send(self, payload: dict) -> None:
        try:
            chunk = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.wfile.write(b"data: " + chunk + b"\n\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def stream_reply(self, conn, message: str, cons, cards, mems, history,
                     style_hint: str, eid: str, context_note: str = "") -> dict:
        """边生成边写回去，返回与 chat.respond 同形状的结果交给调用方落库。

        落库、配额、追问、归档仍然只走一条路径（handle_chat），
        流式只负责"把已经生成的文字先给出去"。
        """
        self.sse_open()
        parts: list[str] = []
        final = None
        last = ""
        try:
            for ev in chat_mod.respond_stream(
                    message, constraints=cons, cards=cards, memories=mems,
                    history=history, style_hint=style_hint,
                    context_note=context_note or proactive.memory_block(conn, current_user())):
                if ev.get("text") is not None:
                    parts.append(ev["text"])
                    self.sse_send({"text": ev["text"]})
                if ev.get("done"):
                    final = ev
        except Exception as exc:
            sys.stderr.write(f"[chat] stream failed user={current_user()}: {exc}\n")
            if not parts:
                # 一个字都没出来：如实说不可用，不拿规则话术顶
                fallback = chat_mod.UNAVAILABLE
                parts.append(fallback)
                self.sse_send({"text": fallback})
                return {"reply": fallback, "mode": "unavailable", "updates": [],
                        "error": safe_error(exc, "模型暂时不可用")}
            return {"reply": parts[-1].strip(), "mode": "degraded",
                    "updates": [], "error": safe_error(exc, "模型暂时不可用")}
        return {"reply": (final or {}).get("reply") or (parts[-1] if parts else ""),
                "mode": (final or {}).get("mode", "llm"),
                "updates": (final or {}).get("updates") or []}

    def do_GET(self):
        path = self.route_path()
        if path == "/health":
            return self.send_json(200, {
                "ok": True, "service": "companion", "version": "0.1",
                "read_only": READ_ONLY, "user": current_user(),
            })
        if path == "/favicon.ico":
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if path == "/" or path.startswith("/static/"):
            return self.serve_static(path)
        if path.startswith("/api/v1/skill/"):
            if not self.require("skill"):
                return
            q = self.json_query()
            try:
                if path == "/api/v1/skill/profile_summary":
                    return self.send_json(200, self.profile_summary())
                if path == "/api/v1/skill/profile_detail":
                    return self.send_json(200, self.profile_detail(q.get("dimension", "risk")))
                if path == "/api/v1/skill/knowledge_lookup":
                    return self.send_json(200, {"cards": self.knowledge(q.get("query"), q.get("type"), q.get("gran"))})
                if path == "/api/v1/skill/convention_lookup":
                    return self.send_json(200, {"cards": self.knowledge(q.get("scenario"), "约定卡")})
                if path == "/api/v1/skill/decision_history":
                    conn = app_conn()
                    rows = [dict(r) for r in conn.execute(
                        "SELECT id,topic,content,confidence,created_at FROM memory_items WHERE user_id=? AND layer='medium' AND status='active' ORDER BY created_at DESC LIMIT 20", (current_user(),))]
                    conn.close()
                    return self.send_json(200, {"decisions": rows})
                if path == "/api/v1/skill/plan_status":
                    conn = app_conn()
                    out = store.plan_status(conn, current_user())
                    conn.close()
                    return self.send_json(200, out)
                if path == "/api/v1/skill/wiki_pages":
                    return self.send_json(200, {"pages": wiki_mod.list_pages()})
                if path == "/api/v1/skill/wiki_page":
                    content = wiki_mod.read_page(q.get("path", ""))
                    if content is None:
                        return self.fail(404, "页面不存在")
                    return self.send_json(200, {"path": q.get("path"), "content": content})
                if path == "/api/v1/skill/wiki_search":
                    return self.send_json(200, wiki_mod.search(q.get("q", ""), _clamp(q.get("k"), 5, 1, 50)))
                if path == "/api/v1/skill/handoff_link":
                    target = q.get("target", "write")
                    return self.send_json(200, {
                        "handoff_url": f"{APP_PUBLIC_URL}/?handoff={urllib.parse.quote(target)}",
                        "write": "需应用内授权",
                    })
                return self.fail(404, "未知 skill 工具")
            except Exception as exc:
                return self.fail(400, safe_error(exc))
        if not self.require("app"):
            return
        q = self.json_query()
        try:
            if path == "/api/v1/wiki/sync":
                conn = app_conn()
                try:
                    pages = wiki_mod.sync_user(conn, current_user())
                    idx = wiki_mod.ensure_indexed()
                finally:
                    conn.close()
                return self.send_json(200, {"pages": list(pages.keys()), "index": idx})
            if path == "/api/v1/intake":
                return self.send_json(200, {"questions": intake_mod.QUESTIONS})
            if path == "/api/v1/state":
                conn = app_conn()
                try:
                    st = intake_mod.load_state(store, conn, current_user())
                    answers = intake_mod.answers_from_events(store, conn, current_user())
                    saved = store.list_directions(conn, current_user())
                    if saved:
                        st["directions"] = saved
                    elif answers:
                        st["directions"] = intake_mod.build_directions(answers, self.kb_lookup)
                    if answers:
                        st["actions"] = intake_mod.build_actions(answers)
                    st["chat_enabled"] = chat_mod.model_configured()
                    st["decider"] = "decision-model" if decision_mod.configured() else "rules"
                    st["quota"] = quota_mod.snapshot(conn, current_user())
                    st["style"] = style_mod.load(conn, current_user())
                    local = datetime.now().astimezone()
                    st["now"] = local.isoformat(timespec="seconds")
                    st["hour"] = local.hour
                    st["date"] = local.strftime("%Y-%m-%d")
                    st["date_label"] = f"{local.month} 月 {local.day} 日 · 周{'日一二三四五六'[local.isoweekday() % 7]}"
                    return self.send_json(200, st)
                finally:
                    conn.close()
            if path == "/api/v1/wiki/pages":
                return self.send_json(200, {"pages": wiki_mod.list_pages()})
            if path == "/api/v1/wiki/page":
                rel = q.get("path", "")
                content = wiki_mod.read_page(rel)
                if content is None:
                    return self.fail(404, "页面不存在")
                return self.send_json(200, {"path": rel, "content": content,
                                            "history": wiki_mod.history_of(rel)})
            if path == "/api/v1/wiki/search":
                return self.send_json(200, wiki_mod.search(q.get("q", ""), _clamp(q.get("k"), 5, 1, 50)))
            if path == "/api/v1/wiki/status":
                return self.send_json(200, {"sag_available": wiki_mod.sag_available(),
                                            "backend": "fts5",
                                            "dir": str(wiki_mod.WIKI_DIR)})
            if path == "/api/v1/inbox":
                after = int(q.get("after_id") or 0)
                conn = app_conn()
                try:
                    rows = [dict(r) for r in conn.execute(
                        "SELECT id,content,meta_json,created_at FROM chat_turns "
                        "WHERE user_id=? AND role='mentor' AND id>? "
                        "AND meta_json LIKE '%\"proactive\": true%' ORDER BY id",
                        (current_user(), after))]
                    turns = []
                    for r in rows:
                        meta = json.loads(r.pop("meta_json") or "{}")
                        r["meta"] = meta
                        turns.append(r)
                    return self.send_json(200, {"turns": turns})
                finally:
                    conn.close()
            if path == "/api/v1/chat/history":
                conn = app_conn()
                try:
                    return self.send_json(200, {"turns": store.list_turns(conn, current_user())})
                finally:
                    conn.close()
            if path == "/api/v1/cards":
                return self.send_json(200, {"cards": intake_mod.cards_payload()})
            if path == "/api/v1/ingest/pending":
                conn = kb_write_conn()
                try:
                    rows = daily_mod.pending_items(conn)
                finally:
                    conn.close()
                return self.send_json(200, {"items": rows, "keep_score": daily_mod.KEEP_SCORE})
            if path == "/api/v1/ingest/status":
                return self.send_json(200, ingest_status())
            if path == "/api/v1/sources":
                conn = kb_write_conn()
                try:
                    rows = daily_mod.list_sources(conn)
                finally:
                    conn.close()
                return self.send_json(200, {"sources": rows,
                                            "kinds": ["rss", "list"],
                                            "levels": ["E1", "E2", "E3", "E4"]})
            if path == "/api/v1/skill_token/rotate":
                token = secrets.token_urlsafe(28)
                conn = app_conn()
                try:
                    auth_mod.ensure_columns(conn)
                    store.set_skill_token(conn, current_user(), token)
                finally:
                    conn.close()
                return self.send_json(201, {"skill_token": token,
                                            "note": "只显示这一次，请现在保存或下载 skill 包"})
            if path == "/api/v1/skill_package":
                conn = app_conn()
                try:
                    auth_mod.ensure_columns(conn)
                    tok = store.get_skill_token(conn, current_user())
                    if not tok:
                        token = secrets.token_urlsafe(28)
                        store.set_skill_token(conn, current_user(), token)
                        tok = token
                finally:
                    conn.close()
                if not tok:
                    tok = skill_token_for(self.raw_token() or "", current_user())
                data = build_skill_zip(tok, current_user())
                return self.send_bytes(
                    200, data, "application/zip",
                    f'attachment; filename="companion-skill-{current_user()}.zip"')
            if path == "/api/v1/research":
                conn = app_conn()
                try:
                    cons = {r["key"]: r["value"] for r in conn.execute(
                        "SELECT key,value FROM constraints WHERE user_id=?", (current_user(),))}
                    dirs = store.list_directions(conn, current_user())
                finally:
                    conn.close()
                kb = kb_conn()
                try:
                    data = research_mod.build(kb, dirs, cons)
                finally:
                    kb.close()
                return self.send_json(200, data)
            if path == "/api/v1/skill_token":
                conn = app_conn()
                try:
                    tok = store.get_skill_token(conn, current_user())
                finally:
                    conn.close()
                return self.send_json(200, {
                    "has_token": bool(tok),
                    "hint": ("…" + tok[-4:]) if tok else "",
                    "url": APP_PUBLIC_URL,
                })
            if path == "/api/v1/accounts":
                if not self.is_admin():
                    return self.fail(403, "只有管理员能看账号列表")
                conn = app_conn()
                try:
                    rows = store.list_accounts(conn)
                finally:
                    conn.close()
                return self.send_json(200, {"accounts": rows, "default_user": DEFAULT_USER})
            if path == "/api/v1/docs":
                return self.send_json(200, {"docs": [
                    {"id": k, "title": v["title"]} for k, v in docs_gen.DOCS.items()]})
            if path.startswith("/api/v1/docs/"):
                doc_id = path.split("/")[4]
                conn = app_conn()
                try:
                    text = docs_gen.build(conn, current_user(), doc_id, self.kb_lookup)
                except ValueError as exc:
                    conn.close()
                    return self.fail(404, str(exc))
                finally:
                    try:
                        conn.close()
                    except Exception:
                        pass
                return self.send_json(200, {"id": doc_id, "title": docs_gen.DOCS[doc_id]["title"],
                                            "markdown": text})
            if path == "/api/v1/reminders":
                conn = app_conn()
                try:
                    items = notify_mod.due_reminders(conn, current_user())
                finally:
                    conn.close()
                return self.send_json(200, {"items": items,
                                            "webhook": bool(notify_mod.WEBHOOK_URL)})
            if path == "/api/v1/reviews":
                conn = app_conn()
                try:
                    rows = review_mod.ensure_schedule(conn, current_user())
                    due = review_mod.pending(conn, current_user())
                    soon = review_mod.upcoming(conn, current_user())
                finally:
                    conn.close()
                for r in due + soon:
                    r["questions"] = review_mod.questions_for(r["kind"])
                    r["label"] = review_mod.KINDS.get(r["kind"], {}).get("label", r["kind"])
                    r["intro"] = review_mod.KINDS.get(r["kind"], {}).get("intro", "")
                return self.send_json(200, {"due": due, "upcoming": soon,
                                            "all": [dict(r) for r in rows]})
            if path == "/api/v1/week":
                conn = app_conn()
                try:
                    items = week_mod.ensure_week(conn, current_user(), evidence=self.kb_evidence())
                finally:
                    conn.close()
                return self.send_json(200, {"week_start": week_mod.week_start().isoformat(),
                                            "items": items})
            if path == "/api/v1/today":
                conn = app_conn()
                try:
                    ev = self.kb_evidence()
                    cands = today_mod.candidates(conn, current_user(), evidence=ev)
                    item = week_mod.current_item(conn, current_user())
                    week = week_mod.ensure_week(conn, current_user(), evidence=ev)
                finally:
                    conn.close()
                cur = None
                if item:
                    cur = dict(item)
                    cur["verify_by"] = cur.pop("verify", cur.get("verify_by", ""))
                    if not cur.get("verify_by"):
                        cur["verify_by"] = item.get("verify_by", "")
                return self.send_json(200, {"current": cur, "candidates": cands, "week": week})
            if path == "/api/v1/profile/entries":
                conn = app_conn()
                try:
                    cons = {r["key"]: r["value"] for r in conn.execute(
                        "SELECT key,value FROM constraints WHERE user_id=?", (current_user(),))}
                    rows = []
                    for card in intake_mod.QUICK_CARDS:
                        ckey = intake_mod.CONSTRAINT_KEY.get(card["id"], card["id"])
                        label = cons.get(ckey)
                        if not label or label == "未填":
                            continue
                        raw, shown = intake_mod.card_option_for(card, label)
                        known = any(raw == o["v"] for o in card["options"])
                        rows.append({"card": card["id"], "label": card["label"],
                                     "value": shown, "raw": raw,
                                     "source": "option" if known else "own"})
                    mems = [dict(r) for r in conn.execute(
                        "SELECT topic,content FROM memory_items WHERE user_id=? AND status='active' ORDER BY updated_at DESC",
                        (current_user(),))]
                finally:
                    conn.close()
                return self.send_json(200, {"entries": rows, "memories": mems})
            if path == "/api/v1/behavior":
                conn = app_conn()
                try:
                    events = store.list_behavior(conn, current_user(), _clamp(q.get("limit"), 200, 1, 1000))
                    enabled = store.get_setting(conn, current_user(), "behavior_log", "on") == "on"
                finally:
                    conn.close()
                return self.send_json(200, {"enabled": enabled, "events": events})
            if path == "/api/v1/settings":
                conn = app_conn()
                try:
                    enabled = store.get_setting(conn, current_user(), "behavior_log", "on") == "on"
                finally:
                    conn.close()
                return self.send_json(200, {"behavior_log": enabled})
            if path == "/api/v1/preferences":
                conn = app_conn()
                try:
                    pref = prefs_mod.load(conn, current_user())
                    pref["behavior_log"] = store.get_setting(conn, current_user(), "behavior_log", "on") == "on"
                finally:
                    conn.close()
                return self.send_json(200, pref)
            if path == "/api/v1/stars":
                conn = app_conn()
                try:
                    cards = prefs_mod.list_stars(conn, current_user())
                finally:
                    conn.close()
                return self.send_json(200, {"cards": cards})
            if path == "/api/v1/commitments":
                conn = app_conn()
                try:
                    rows = [dict(r) for r in conn.execute(
                        "SELECT id,text,due_date,status,created_at,asked_at FROM p_commitments "
                        "WHERE user_id=? ORDER BY CASE WHEN status IN ('open','asked') THEN 0 ELSE 1 END, due_date, id",
                        (current_user(),))]
                finally:
                    conn.close()
                today = datetime.now().date()
                for r in rows:
                    try:
                        r["days_left"] = (datetime.strptime(r["due_date"][:10], "%Y-%m-%d").date() - today).days
                    except Exception:
                        r["days_left"] = None
                return self.send_json(200, {"commitments": rows})
            if path == "/api/v1/directions":
                conn = app_conn()
                try:
                    return self.send_json(200, {"directions": store.list_directions(conn, current_user())})
                finally:
                    conn.close()
            if path == "/api/v1/profile":
                return self.send_json(200, self.profile_summary())
            if path == "/api/v1/knowledge":
                return self.send_json(200, {"cards": self.knowledge(q.get("query"), q.get("type"), q.get("gran"))})
            if path == "/api/v1/memories":
                return self.send_json(200, {"memories": self.memory_list(q.get("query"))})
            if path == "/api/v1/events":
                return self.send_json(200, {"events": self.event_list()})
            if path == "/api/v1/plans":
                conn = app_conn()
                out = store.plan_status(conn, current_user())
                conn.close()
                return self.send_json(200, out)
            if path == "/api/v1/export":
                conn = app_conn()
                out = store.export_user(conn, current_user())
                conn.close()
                return self.send_json(200, out)
        except Exception as exc:
            return self.fail(400, safe_error(exc))
        return self.fail(404, "未知接口")

    # ---------- POST/PUT/DELETE ----------

    def chat_context(self, conn, message: str, *, before_turn_id: int | None = None,
                     refresh_style: bool = True) -> dict:
        """一次聊天需要的全部上下文：约束、知识卡、检索到的旧事、最近对话、摘要与关系状态。

        before_turn_id 用于「重说」：只取那条用户消息之前的历史，不把要重说的旧回复再喂回去。
        """
        uid = current_user()
        cons = [dict(r) for r in conn.execute(
            "SELECT key,value FROM constraints WHERE user_id=?", (uid,))]
        cards = []
        for kw in chat_mod.kb_keywords(message):
            for c in self.kb_lookup(kw, 2):
                if all(c.get("id") != x.get("id") for x in cards):
                    cards.append(c)
            if len(cards) >= 3:
                break
        if before_turn_id is not None:
            rows = [dict(r) for r in conn.execute(
                "SELECT id,role,content,meta_json,created_at FROM chat_turns "
                "WHERE user_id=? AND id<? ORDER BY id DESC LIMIT ?",
                (uid, int(before_turn_id), chat_mod.HISTORY_TURNS))]
            rows.reverse()
            for r in rows:
                try:
                    r["meta"] = json.loads(r.pop("meta_json") or "{}")
                except Exception:
                    r["meta"] = {}
            history = rows
        else:
            history = store.list_turns(conn, uid, chat_mod.HISTORY_TURNS)
        summary = memory_agent.get_summary(conn, uid)
        if summary and before_turn_id is not None and int(summary.get("up_to_turn_id") or 0) >= int(before_turn_id):
            summary = None
        all_mems = memory_agent.all_memories(conn, uid)
        used, used_ids = memory_agent.retrieve(conn, uid, message, history)
        profile = style_mod.refresh(conn, uid) if refresh_style else style_mod.load(conn, uid)
        style_hint = style_mod.hint(profile)
        pref_note = prefs_mod.prompt_note(conn, uid)
        context_note = "\n\n".join(x for x in (
            proactive.memory_block(conn, uid),
            pref_note,
            memory_agent.context_note(conn, uid, message=message, summary=summary,
                                      history=history, used_memories=used),
        ) if x)
        return {"cons": cons, "cards": cards, "memories": used, "used_ids": used_ids,
                "history": history, "summary": summary, "style_hint": style_hint,
                "context_note": context_note, "all_memories": all_mems,
                "open_commitments": memory_agent.open_commitments(conn, uid)}

    def handle_chat(self, message: str, stream: bool = False):
        conn = app_conn()
        try:
            proactive.log_event(conn, current_user(), "say", message)

            # 危机信号优先：直接给资源，不分析、不追问、不写更新
            crisis = chat_mod.detect_crisis(message)
            if crisis:
                store.add_event(conn, current_user(), f"crisis_{crisis}", message[:200],
                                source="对话", sensitivity="high")
                store.add_turn(conn, current_user(), "user", message, {"intent": f"crisis_{crisis}"})
                out = chat_mod.crisis_reply(crisis)
                crisis_turn_id = store.add_turn(conn, current_user(), "mentor", out["reply"], {"mode": "crisis"})
                out["turn_id"] = crisis_turn_id
                out["applied_updates"] = []
                out["pending_updates"] = []
                try:
                    wiki_mod.append_dialogue(
                        datetime.now().astimezone().strftime("%Y-%m-%d"),
                        datetime.now().astimezone().strftime("%H:%M"),
                        f"**我**：{message}\n\n**导师**：（危机信号，已给资源）")
                except Exception:
                    pass
                return self.send_json(200, out)

            # 上一轮追问如果还悬着，这一句就当回答，先落库
            answered = followup_mod.answer(store, conn, current_user(), message)
            eid = store.add_event(conn, current_user(), "chat_user", message, source="对话")
            user_turn_id = store.add_turn(conn, current_user(), "user", message,
                                          {"intent": chat_mod.classify(message)})
            use_model = quota_mod.allowed(conn, current_user(), "llm")
            # 先记下这句，再算风格，这样本轮就能贴合
            # 历史只取这条消息之前的内容：这条用户消息会在 build_messages 末尾单独追加，
            # 否则模型会看到“同一句用户消息出现两次”，以为他在重复。
            ctx = self.chat_context(conn, message, before_turn_id=user_turn_id)
            cons, cards, mems = ctx["cons"], ctx["cards"], ctx["memories"]
            history, style_hint = ctx["history"], ctx["style_hint"]
            stream_ok = stream and use_model and chat_mod.model_configured()
            context_note = ctx["context_note"]
            # 记忆抽取与主回复并行：回复仍先流给用户，抽取结果稍后落库
            extract_job = None
            if use_model and memory_agent.enabled():
                extract_job = memory_agent.start_extraction(
                    message, existing_memories=ctx["all_memories"],
                    open_commitments=ctx["open_commitments"])
            if stream_ok:
                out = self.stream_reply(conn, message, cons, cards, mems, history, style_hint, eid,
                                        context_note=context_note)
                if out is None:
                    return   # 已经直接把流写回去了
                stream_ok = False
            if not stream_ok:
                out = chat_mod.respond(message, constraints=cons, cards=cards,
                                       memories=mems, history=history, allow_model=use_model,
                                       style_hint=style_hint, context_note=context_note)
            if out.get("mode") == "llm":
                quota_mod.consume(conn, current_user(), "llm")
            elif not use_model:
                out["notice"] = "今天的额度用完了，明天再来。"
            changes = chat_mod.apply_updates(store, conn, current_user(), out.get("updates") or [], eid)
            out["applied_updates"] = changes["applied"]
            out["pending_updates"] = changes["pending"]
            mem_change = {}
            if extract_job is not None:
                extraction = extract_job.get(timeout=memory_agent.LLM_TIMEOUT + 2)
                if extraction and not extraction.get("error"):
                    try:
                        mem_change = memory_agent.apply_extraction(
                            conn, current_user(), eid, extraction, message=message,
                            source_turn_id=user_turn_id)
                    except Exception as exc:
                        sys.stderr.write(f"[memory] apply failed user={current_user()}: {exc}\n")
            if answered:
                out["answered_followup"] = answered
            elif out.get("mode") == "llm" and not followup_mod.has_pending(conn, current_user()):
                # 回复完再判断要不要追问一句；刚答完一个就不再叠
                out["followup"] = followup_mod.ask(conn, current_user(), message)
            meta = {"mode": out["mode"], "updates": changes["applied"],
                    "pending_updates": changes["pending"],
                    "memory_used": ctx["used_ids"],
                    "memory": {k: v for k, v in mem_change.items() if k not in ("added", "updated", "forgotten")}}
            mentor_turn_id = store.add_turn(conn, current_user(), "mentor", out["reply"], meta)
            out["turn_id"] = mentor_turn_id
            # 追问必须作为一条她发出的消息落成 turn，用户才看得到、下一句才算“回答”；
            # 否则后端记了 pending，前端没显示，下一句普通发言会被误当成答案写进记忆。
            followup_turn_id = None
            if out.get("followup"):
                fq = out["followup"]
                followup_turn_id = store.add_turn(
                    conn, current_user(), "mentor", str(fq.get("question") or ""),
                    {"followup": True, "topic": fq.get("topic"), "followup_id": fq.get("id")})
                out["followup_turn_id"] = followup_turn_id
            out["memory_used"] = ctx["used_ids"]
            out["memory_added"] = len(mem_change.get("added") or [])
            out["memory_updated"] = len(mem_change.get("updated") or [])
            out["memory_forgotten"] = len(mem_change.get("forgotten") or [])
            out["commitments_added"] = len(mem_change.get("commitments_added") or [])
            out["preferences_updated"] = len(mem_change.get("preferences") or [])
            try:
                memory_agent.record_use(conn, current_user(), mentor_turn_id, ctx["used_ids"])
            except Exception as exc:
                sys.stderr.write(f"[memory] record use failed: {exc}\n")
            # 滚动摘要：后台更新，不拖慢这一轮回复
            if memory_agent.enabled():
                uid_bg, turn_bg = current_user(), (followup_turn_id or mentor_turn_id)

                def _summary_bg(uid=uid_bg, tid=turn_bg):
                    c2 = app_conn()
                    try:
                        memory_agent.maybe_summarize(c2, uid, tid)
                    except Exception as exc:  # 摘要失败不打断对话
                        sys.stderr.write(f"[memory] summary failed user={uid}: {exc}\n")
                    finally:
                        c2.close()

                try:
                    threading.Thread(target=_summary_bg, daemon=True, name="memory-summary").start()
                except Exception:
                    pass
            try:
                proactive.capture(conn, current_user(), out["reply"])
            except Exception as exc:
                sys.stderr.write(f"[commit] capture failed: {exc}\n")
            try:
                wiki_mod.sync_user(conn, current_user())
                wiki_mod.append_dialogue(
                    datetime.now().astimezone().strftime("%Y-%m-%d"),
                    datetime.now().astimezone().strftime("%H:%M"),
                    f"**我**：{message}\n\n**导师**：{out['reply']}")
            except Exception as exc:
                # 归档失败不能让用户以为已经记下了。给出可见降级标记，
                # 同时把原始异常留在服务端日志里（用户看不到细节）。
                out["degraded"] = "这次没写进档案，我稍后补上"
                # 内部异常只进服务端日志：里面可能带路径或 SQL 片段
                out.pop("wiki_error", None)
                sys.stderr.write(f"[wiki] sync failed user={current_user()}: {exc}\n")
        finally:
            conn.close()
        if self._streamed:
            self.sse_send({"done": True, "meta": out})
            return
        return self.send_json(200, out)

    def do_POST(self):
        path = self.route_path()
        try:
            data = self.body()
        except ValueError as exc:
            # 请求体不合法必须拒绝。以前这里吞掉异常当成空对象，于是
            # 一个 1.2MB 的超限请求也会返回 201 并写进一条空记录。
            too_big = "过大" in str(exc)
            return self.fail(413 if too_big else 400, str(exc))
        except Exception:
            return self.fail(400, "请求体读取失败")
        if path == "/api/v1/skill/draft_decision":
            if not self.require("skill"):
                return
            try:
                return self.send_json(200, self.decision(data))
            except Exception as exc:
                return self.fail(400, safe_error(exc))
        # 注册与登录不需要已登录
        if path == "/api/v1/auth/register":
            if not rate_ok(f"reg:{self.client_address[0]}", RATE_REGISTER, 3600):
                return self.fail(429, "注册太频繁，歇一会儿再试")
            conn = app_conn()
            try:
                out = auth_mod.register(store, conn, str(data.get("username", "")),
                                        str(data.get("password", "")))
            except ValueError as exc:
                conn.close()
                return self.fail(400, str(exc))
            finally:
                try:
                    conn.close()
                except Exception:
                    pass
            return self.send_json(201, out)
        if path == "/api/v1/auth/login":
            # 管理员口令：密码填 APP_TOKEN 即按默认用户登录
            if str(data.get("password", "")) and hmac.compare_digest(
                    str(data.get("password", "")), APP_TOKEN):
                return self.send_json(200, {"user_id": DEFAULT_USER, "token": APP_TOKEN,
                                            "via": "admin"})
            conn = app_conn()
            try:
                out = auth_mod.login(conn, str(data.get("username", "")),
                                     str(data.get("password", "")),
                                     ip=self.client_address[0])
            except PermissionError as exc:
                conn.close()
                return self.fail(401, str(exc))
            finally:
                try:
                    conn.close()
                except Exception:
                    pass
            return self.send_json(200, out)

        if not self.require("app", write=True):
            return
        try:
            if path == "/api/v1/ingest/pending":
                conn = kb_write_conn()
                try:
                    out = daily_mod.resolve_pending(
                        conn, str(data.get("fp", "")), as_bool(data.get("keep"), False),
                        str(data.get("note", "")))
                except ValueError as exc:
                    conn.close()
                    return self.fail(404, str(exc))
                finally:
                    try:
                        conn.close()
                    except Exception:
                        pass
                return self.send_json(200, out)
            if path == "/api/v1/ingest/run":
                return self.send_json(200, run_ingest())
            if path == "/api/v1/ingest/feed":
                conn = kb_write_conn()
                try:
                    out = daily_mod.feed(
                        conn,
                        url=str(data.get("url", "")).strip(),
                        text=str(data.get("text", "")).strip(),
                        title=str(data.get("title", "")).strip(),
                        source_name=str(data.get("source", "手动投喂")).strip(),
                        llm=ingest_llm)
                except ValueError as exc:
                    conn.close()
                    return self.fail(400, str(exc))
                finally:
                    try:
                        conn.close()
                    except Exception:
                        pass
                return self.send_json(200, out)
            if path == "/api/v1/sources":
                action = str(data.get("action", "add"))
                conn = kb_write_conn()
                try:
                    if action == "add":
                        sid = daily_mod.add_source(
                            conn,
                            name=str(data.get("name", "")),
                            url=str(data.get("url", "")),
                            kind=str(data.get("kind", "rss")),
                            tier=str(data.get("tier", "T2")),
                            level=str(data.get("level", "E2")),
                            link_re=str(data.get("link_re", "")),
                            focus_kw=[k for k in (data.get("focus_kw") or []) if k])
                        return self.send_json(201, {"id": sid})
                    if action in ("enable", "disable"):
                        daily_mod.set_source_enabled(conn, str(data.get("id", "")),
                                                     action == "enable")
                        return self.send_json(200, {"ok": True})
                    if action == "delete":
                        daily_mod.delete_source(conn, str(data.get("id", "")))
                        return self.send_json(200, {"ok": True})
                    if action == "test":
                        if data.get("id"):
                            row = conn.execute("SELECT * FROM daily_sources WHERE id=?",
                                               (str(data["id"]),)).fetchone()
                            if not row:
                                return self.fail(404, "订阅源不存在")
                            src = dict(row)
                            src["focus_kw"] = json.loads(src["focus_kw"] or "[]")
                        else:
                            src = {"url": str(data.get("url", "")),
                                   "kind": str(data.get("kind", "rss")),
                                   "link_re": str(data.get("link_re", "")),
                                   "focus_kw": [k for k in (data.get("focus_kw") or []) if k]}
                        return self.send_json(200, daily_mod.test_source(src))
                    return self.fail(400, "action 只能是 add/enable/disable/delete/test")
                except ValueError as exc:
                    return self.fail(400, str(exc))
                finally:
                    conn.close()
            if path == "/api/v1/profile/entries":
                conn = app_conn()
                try:
                    cons = {r["key"]: r["value"] for r in conn.execute(
                        "SELECT key,value FROM constraints WHERE user_id=?", (current_user(),))}
                    rows = []
                    for card in intake_mod.QUICK_CARDS:
                        ckey = intake_mod.CONSTRAINT_KEY.get(card["id"], card["id"])
                        label = cons.get(ckey)
                        if not label or label == "未填":
                            continue
                        raw, shown = intake_mod.card_option_for(card, label)
                        known = any(raw == o["v"] for o in card["options"])
                        rows.append({"card": card["id"], "label": card["label"],
                                     "value": shown, "raw": raw,
                                     "source": "option" if known else "own"})
                    mems = [dict(r) for r in conn.execute(
                        "SELECT topic,content FROM memory_items WHERE user_id=? AND status='active' ORDER BY updated_at DESC",
                        (current_user(),))]
                finally:
                    conn.close()
                return self.send_json(200, {"entries": rows, "memories": mems})
            if path == "/api/v1/cards":
                conn = app_conn()
                try:
                    result = intake_mod.apply_quick_intake(store, conn, current_user(),
                                                           data.get("cards") or {}, self.kb_lookup)
                    ids = store.save_directions(conn, current_user(), result["directions"])
                    for d, did in zip(result["directions"], ids):
                        d["id"] = did
                        d["status"] = "open"
                    cands = today_mod.candidates(conn, current_user())
                    first = cands[0]
                    tid = store.save_daily_task(conn, current_user(), first)
                    st = store.today_task(conn, current_user())
                    wiki_mod.sync_user(conn, current_user())
                finally:
                    conn.close()
                return self.send_json(201, {"result": result, "today": st, "task_id": tid})
            if path in ("/api/v1/profile/entry/update", "/api/v1/profile/entry/delete"):
                card_id = str(data.get("card", "")).strip()
                card = next((c for c in intake_mod.QUICK_CARDS if c["id"] == card_id), None)
                if not card:
                    return self.fail(400, "未知的卡片")
                ckey = intake_mod.CONSTRAINT_KEY.get(card_id, card_id)
                conn = app_conn()
                try:
                    if path.endswith("delete"):
                        old = next((r["value"] for r in conn.execute(
                            "SELECT value FROM constraints WHERE user_id=? AND key=?",
                            (current_user(), ckey))), "")
                        store.delete_constraint(conn, current_user(), ckey)
                        store.log_behavior(conn, current_user(), "entry_delete",
                                           f"{card['label']}：{old}", ref=card_id)
                    else:
                        raw = str(data.get("value", "")).strip()
                        if not raw:
                            return self.fail(400, "值不能为空")
                        label = next((o["label"] for o in card["options"] if o["v"] == raw), raw)
                        old = next((r["value"] for r in conn.execute(
                            "SELECT value FROM constraints WHERE user_id=? AND key=?",
                            (current_user(), ckey))), "")
                        store.set_constraint(conn, current_user(), ckey, label)
                        store.log_behavior(conn, current_user(), "entry_edit",
                                           f"{card['label']}：{old} → {label}", ref=card_id)
                    wiki_mod.sync_user(conn, current_user())
                    try:
                        import docs_gen as _dg
                        wiki_mod.sync_docs(conn, current_user(), _dg)
                    except Exception:
                        pass
                finally:
                    conn.close()
                return self.send_json(200, {"ok": True})
            if path.startswith("/api/v1/reviews/") and path.endswith("/complete"):
                rid = int(path.split("/")[4])
                conn = app_conn()
                try:
                    out = review_mod.complete(store, conn, current_user(), rid, data.get("answers") or {})
                    wiki_mod.sync_user(conn, current_user())
                finally:
                    conn.close()
                return self.send_json(200, out)
            if path.startswith("/api/v1/reviews/") and path.endswith("/skip"):
                rid = int(path.split("/")[4])
                conn = app_conn()
                try:
                    review_mod.skip(conn, current_user(), rid)
                finally:
                    conn.close()
                return self.send_json(200, {"ok": True})
            if path == "/api/v1/week/plan":
                conn = app_conn()
                try:
                    items = week_mod.rebuild(conn, current_user(), evidence=self.kb_evidence())
                finally:
                    conn.close()
                return self.send_json(200, {"items": items})
            if path == "/api/v1/week/status":
                conn = app_conn()
                try:
                    store.set_week_item_status(conn, current_user(), str(data.get("item_id", "")),
                                               str(data.get("status", "open")))
                finally:
                    conn.close()
                return self.send_json(200, {"ok": True})
            if path == "/api/v1/today/pick":
                conn = app_conn()
                try:
                    task = today_mod.pick(conn, current_user(), str(data.get("task_id", "")),
                                          str(data.get("own_text", "")))
                    tid = store.save_daily_task(conn, current_user(), task)
                    # 换一件要落到周计划上，否则「今天」读的还是原来那条
                    item = week_mod.current_item(conn, current_user())
                    if item:
                        store.update_week_item(conn, current_user(), item["id"], {
                            "title": task.get("title", item["title"]),
                            "why": task.get("why", item["why"]),
                            "cost": task.get("cost", item["cost"]),
                            "verify_by": task.get("verify", item.get("verify_by", "")),
                            "done_def": task.get("done_def", item.get("done_def", "")),
                            "due": task.get("due", item["due"]),
                            "source": task.get("source", "system"),
                        })
                finally:
                    conn.close()
                return self.send_json(201, {"task_id": tid, "task": task})
            if path == "/api/v1/today/status":
                status = str(data.get("status", "open"))
                conn = app_conn()
                try:
                    tid = str(data.get("task_id", ""))
                    if tid:
                        try:
                            store.set_task_status(conn, current_user(), tid, status)
                        except ValueError:
                            pass  # 旧任务 id 可能已被重排删掉，不阻断周计划更新
                    # 周计划项同步更新，保证「这周」和「今天」一致
                    item = week_mod.current_item(conn, current_user())
                    if item:
                        store.set_week_item_status(conn, current_user(), item["id"], status)
                finally:
                    conn.close()
                return self.send_json(200, {"ok": True})
            if path == "/api/v1/behavior":
                conn = app_conn()
                try:
                    eid = store.log_behavior(conn, current_user(),
                                             str(data.get("kind", "")).strip(),
                                             str(data.get("detail", "")).strip()[:200],
                                             as_int(data.get("chars")),
                                             str(data.get("ref", "")).strip()[:120])
                    if eid is None:
                        return self.send_json(200, {"recorded": False, "reason": "行为记录已关闭"})
                    wiki_mod.sync_user(conn, current_user())
                finally:
                    conn.close()
                return self.send_json(201, {"recorded": True, "id": eid})
            if path == "/api/v1/behavior/clear":
                conn = app_conn()
                try:
                    n = store.clear_behavior(conn, current_user())
                    wiki_mod.sync_user(conn, current_user())
                finally:
                    conn.close()
                return self.send_json(200, {"deleted": n})
            if path == "/api/v1/skill_token/rotate":
                token = secrets.token_urlsafe(28)
                conn = app_conn()
                try:
                    auth_mod.ensure_columns(conn)
                    store.set_skill_token(conn, current_user(), token)
                finally:
                    conn.close()
                return self.send_json(201, {"skill_token": token,
                                            "note": "只显示这一次，请现在保存或下载 skill 包"})
            if path == "/api/v1/skill_package":
                conn = app_conn()
                try:
                    auth_mod.ensure_columns(conn)
                    tok = store.get_skill_token(conn, current_user())
                    if not tok:
                        token = secrets.token_urlsafe(28)
                        store.set_skill_token(conn, current_user(), token)
                        tok = token
                finally:
                    conn.close()
                if not tok:
                    tok = skill_token_for(self.raw_token() or "", current_user())
                data = build_skill_zip(tok, current_user())
                return self.send_bytes(
                    200, data, "application/zip",
                    f'attachment; filename="companion-skill-{current_user()}.zip"')
            if path == "/api/v1/auth/password":
                conn = app_conn()
                try:
                    auth_mod.change_password(conn, current_user(),
                                             str(data.get("old", "")), str(data.get("new", "")))
                except PermissionError as exc:
                    conn.close()
                    return self.fail(400, str(exc))
                except ValueError as exc:
                    conn.close()
                    return self.fail(400, str(exc))
                finally:
                    try:
                        conn.close()
                    except Exception:
                        pass
                return self.send_json(200, {"ok": True})
            if path == "/api/v1/research":
                conn = app_conn()
                try:
                    cons = {r["key"]: r["value"] for r in conn.execute(
                        "SELECT key,value FROM constraints WHERE user_id=?", (current_user(),))}
                    dirs = store.list_directions(conn, current_user())
                finally:
                    conn.close()
                kb = kb_conn()
                try:
                    data = research_mod.build(kb, dirs, cons)
                finally:
                    kb.close()
                return self.send_json(200, data)
            if path == "/api/v1/skill_token":
                conn = app_conn()
                try:
                    tok = store.get_skill_token(conn, current_user())
                finally:
                    conn.close()
                return self.send_json(200, {
                    "has_token": bool(tok),
                    "hint": ("…" + tok[-4:]) if tok else "",
                    "url": APP_PUBLIC_URL,
                })
            if path == "/api/v1/accounts":
                if not self.is_admin():
                    return self.fail(403, "只有管理员能管理账号")
                action = str(data.get("action", "create"))
                if action == "create" and str(data.get("user_id", "")).strip() == DEFAULT_USER:
                    return self.fail(400, "不能覆盖默认用户")
                conn = app_conn()
                try:
                    if action == "create":
                        uid = str(data.get("user_id", "")).strip()
                        name = str(data.get("name", "")).strip()
                        if not uid or not uid.replace("-", "").replace("_", "").isalnum():
                            return self.fail(400, "user_id 只能用字母数字和横线")
                        token = secrets.token_urlsafe(32)
                        try:
                            store.create_account(conn, uid, token, name)
                        except ValueError:
                            row = conn.execute(
                                "SELECT token FROM accounts WHERE user_id=?", (uid,)).fetchone()
                            if not row:
                                return self.fail(400, "账号已存在但读不到 token")
                            return self.send_json(200, {"user_id": uid, "token": row["token"],
                                                        "existed": True})
                        return self.send_json(201, {"user_id": uid, "token": token,
                                                    "note": "这个 token 只显示一次，请现在保存"})
                    if action == "revoke":
                        uid = str(data.get("user_id", "")).strip()
                        store.set_account_active(conn, uid, False)
                        return self.send_json(200, {"ok": True})
                    if action == "enable":
                        uid = str(data.get("user_id", "")).strip()
                        store.set_account_active(conn, uid, True)
                        return self.send_json(200, {"ok": True})
                    return self.fail(400, "action 只能是 create/revoke/enable")
                finally:
                    conn.close()
            if path == "/api/v1/data/delete":
                if str(data.get("confirm", "")) != "删除":
                    return self.fail(400, "确认词不对，需要传 {\"confirm\": \"删除\"}")
                conn = app_conn()
                try:
                    counts = store.wipe_user(conn, current_user())
                    removed = wiki_mod.wipe_user(current_user())
                finally:
                    conn.close()
                return self.send_json(200, {"ok": True, "deleted": counts,
                                            "wiki_removed": removed})
            if path == "/api/v1/settings":
                enabled = as_bool(data.get("behavior_log"), True)
                conn = app_conn()
                try:
                    store.set_setting(conn, current_user(), "behavior_log", "on" if enabled else "off")
                    wiki_mod.sync_user(conn, current_user())
                finally:
                    conn.close()
                return self.send_json(200, {"behavior_log": enabled})
            if path == "/api/v1/preferences":
                conn = app_conn()
                try:
                    pref = prefs_mod.save(conn, current_user(), data or {})
                    pref["behavior_log"] = store.get_setting(conn, current_user(), "behavior_log", "on") == "on"
                finally:
                    conn.close()
                return self.send_json(200, pref)
            if path == "/api/v1/stars":
                conn = app_conn()
                try:
                    card = prefs_mod.add_star(conn, current_user(), data or {})
                except ValueError as exc:
                    conn.close()
                    return self.fail(400, str(exc))
                finally:
                    try:
                        conn.close()
                    except Exception:
                        pass
                return self.send_json(201, {"card": card})
            if path == "/api/v1/stars/delete":
                conn = app_conn()
                try:
                    removed = prefs_mod.remove_star(conn, current_user(), str(data.get("id", "")))
                finally:
                    conn.close()
                return self.send_json(200 if removed else 404, {"ok": removed})
            if path.startswith("/api/v1/directions/") and path.endswith("/status"):
                parts = path.split("/")
                did = parts[4] if len(parts) > 5 else ""
                status = str(data.get("status") or "kept")
                if status not in ("open", "kept", "adjusted", "dropped"):
                    return self.fail(400, "status 只能是 open / kept / adjusted / dropped")
                note = clip(data.get("note"), 200)
                conn = app_conn()
                try:
                    row = conn.execute("SELECT * FROM directions WHERE id=? AND user_id=?",
                                       (did, current_user())).fetchone()
                    if not row:
                        conn.close()
                        return self.fail(404, "方向不存在")
                    conn.execute("UPDATE directions SET status=?, note=?, updated_at=? WHERE id=? AND user_id=?",
                                 (status, note, store.now(), did, current_user()))
                    conn.commit()
                    store.add_event(conn, current_user(), "direction_status",
                                    (row["name"] + " → " + status + (("：" + note) if note else "")), source="方向")
                    try:
                        wiki_mod.sync_user(conn, current_user())
                    except Exception:
                        pass
                    updated = dict(conn.execute("SELECT * FROM directions WHERE id=? AND user_id=?",
                                                (did, current_user())).fetchone())
                finally:
                    conn.close()
                return self.send_json(200, {"ok": True, "direction": updated})
            if path.startswith("/api/v1/commitments/") and path.endswith("/done"):
                parts = path.split("/")
                cid = as_int(parts[4] if len(parts) > 4 else None)
                if cid is None:
                    return self.fail(400, "承诺 id 不对")
                conn = app_conn()
                try:
                    row = conn.execute("SELECT text FROM p_commitments WHERE id=? AND user_id=?",
                                       (cid, current_user())).fetchone()
                    if not row:
                        conn.close()
                        return self.fail(404, "这条许愿不存在")
                    conn.execute("UPDATE p_commitments SET status='done' WHERE id=? AND user_id=?",
                                 (cid, current_user()))
                    conn.commit()
                    proactive.log_event(conn, current_user(), "wish_done", row["text"])
                finally:
                    conn.close()
                return self.send_json(200, {"ok": True})
            if path == "/api/v1/commitment":
                text = str(data.get("text", "")).strip()
                due = str(data.get("due_date", "")).strip() or datetime.now().date().isoformat()
                if not text:
                    return self.fail(400, "text 不能为空")
                conn = app_conn()
                try:
                    cid = proactive.add_commitment(conn, current_user(), text, due)
                finally:
                    conn.close()
                return self.send_json(201, {"id": cid, "due_date": due})
            if path == "/api/v1/chat/retry":
                tid = as_int(data.get("turn_id"))
                if tid is None:
                    return self.fail(400, "缺少要重说的那一句")
                uid = resolve_user(self.raw_token() or "") or DEFAULT_USER
                if not rate_ok(f"retry:{uid}", 20, 60):
                    return self.fail(429, "重说得有点快，缓一下")
                conn = app_conn()
                try:
                    row = conn.execute(
                        "SELECT * FROM chat_turns WHERE id=? AND user_id=? AND role='mentor'",
                        (tid, current_user())).fetchone()
                    if not row:
                        conn.close()
                        return self.fail(404, "这句找不到了")
                    manual = clip(data.get("text"), 2000).strip()
                    if manual:
                        meta = {"mode": "manual", "manual_edit": True}
                        conn.execute("UPDATE chat_turns SET content=?, meta_json=? WHERE id=? AND user_id=?",
                                     (manual, json.dumps(meta, ensure_ascii=False), tid, current_user()))
                        conn.commit()
                        return self.send_json(200, {"ok": True, "turn_id": tid, "reply": manual, "meta": meta})
                    urow = conn.execute(
                        "SELECT * FROM chat_turns WHERE user_id=? AND role='user' AND id<? ORDER BY id DESC LIMIT 1",
                        (current_user(), tid)).fetchone()
                    if not urow:
                        conn.close()
                        return self.fail(400, "这句前面没有你的话，没法重说")
                    ctx = self.chat_context(conn, urow["content"], before_turn_id=urow["id"],
                                            refresh_style=False)
                    use_model = quota_mod.allowed(conn, current_user(), "llm")
                    note = "\n\n".join(x for x in (
                        ctx["context_note"],
                        "这次换一种说法重说，别重复刚才的措辞。意思可以保持，但不要编新事实。") if x)
                    out = chat_mod.respond(urow["content"], constraints=ctx["cons"], cards=ctx["cards"],
                                           memories=ctx["memories"], history=ctx["history"],
                                           allow_model=use_model, style_hint=ctx["style_hint"],
                                           context_note=note)
                    if out.get("mode") == "llm":
                        quota_mod.consume(conn, current_user(), "llm")
                    else:
                        conn.close()
                        return self.send_json(200, {"ok": False, "reply": out.get("reply"),
                                                    "meta": {"mode": out.get("mode")},
                                                    "error": "她这会儿换不了说法，过几分钟再试"})
                    meta = {"mode": out.get("mode"), "updates": [], "pending_updates": [], "retry": True,
                            "memory_used": ctx["used_ids"]}
                    conn.execute("UPDATE chat_turns SET content=?, meta_json=? WHERE id=? AND user_id=?",
                                 (out["reply"], json.dumps(meta, ensure_ascii=False), tid, current_user()))
                    conn.commit()
                    try:
                        memory_agent.record_use(conn, current_user(), tid, ctx["used_ids"])
                    except Exception:
                        pass
                    try:
                        wiki_mod.sync_user(conn, current_user())
                    except Exception:
                        pass
                    return self.send_json(200, {"ok": True, "turn_id": tid, "reply": out["reply"], "meta": meta})
                except Exception as exc:
                    return self.fail(400, safe_error(exc))
                finally:
                    try:
                        conn.close()
                    except Exception:
                        pass
            if path == "/api/v1/chat":
                message = str(data.get("message", "")).strip()
                if not message:
                    return self.fail(400, "message 不能为空")
                if len(message) > MAX_MESSAGE:
                    return self.fail(400, f"一次最多 {MAX_MESSAGE} 字，分几段发更好")
                uid = resolve_user(self.raw_token() or "") or DEFAULT_USER
                if not rate_ok(f"chat:{uid}", RATE_CHAT, 60):
                    return self.fail(429, "发得太快了，缓一下再发")
                lock = user_lock(uid)
                if not lock.acquire(timeout=120):
                    return self.fail(429, "你上一条还在处理，稍等再发")
                try:
                    return self.handle_chat(message, stream=as_bool(data.get("stream"), False))
                finally:
                    lock.release()

            if path == "/api/v1/wiki/import":
                conn = app_conn()
                try:
                    p = wiki_mod.constraint_page_path()
                    if not p.exists():
                        return self.fail(404, "还没有约束图页面，先同步一次")
                    edited = wiki_mod.parse_constraints(p.read_text(encoding="utf-8"))
                    diff = wiki_mod.diff_constraints(conn, current_user(), edited)
                    changes = diff["changes"]
                    if not changes:
                        return self.send_json(200, {"applied": [], "changes": []})
                    eid = store.add_event(conn, current_user(), "wiki_writeback",
                                          json.dumps(changes, ensure_ascii=False), source="wiki 回写")
                    applied = wiki_mod.apply_constraint_changes(store, conn, current_user(), changes, eid)
                    wiki_mod.sync_user(conn, current_user())
                finally:
                    conn.close()
                return self.send_json(200, {"applied": applied})
            if path == "/api/v1/wiki/import/preview":
                conn = app_conn()
                try:
                    p = wiki_mod.constraint_page_path()
                    if not p.exists():
                        return self.fail(404, "还没有约束图页面，先同步一次")
                    edited = wiki_mod.parse_constraints(p.read_text(encoding="utf-8"))
                    diff = wiki_mod.diff_constraints(conn, current_user(), edited)
                finally:
                    conn.close()
                return self.send_json(200, diff)
            if path == "/api/v1/wiki/sync":
                conn = app_conn()
                try:
                    pages = wiki_mod.sync_user(conn, current_user())
                    idx = wiki_mod.ensure_indexed()
                finally:
                    conn.close()
                return self.send_json(200, {"pages": list(pages.keys()), "index": idx})
            if path == "/api/v1/intake":
                answers = data.get("answers") or {}
                if not isinstance(answers, dict) or not answers:
                    return self.fail(400, "answers 不能为空")
                conn = app_conn()
                try:
                    result = intake_mod.apply_intake(store, conn, current_user(), answers, self.kb_lookup)
                    ids = store.save_directions(conn, current_user(), result["directions"])
                    for d, did in zip(result["directions"], ids):
                        d["id"] = did
                        d["status"] = "open"
                    try:
                        wiki_mod.sync_user(conn, current_user(), result.get("focus", ""))
                    except Exception as exc:
                        result["wiki_error"] = str(exc)[:200]
                finally:
                    conn.close()
                return self.send_json(201, result)
            if path == "/api/v1/events":
                conn = app_conn()
                eid = store.add_event(conn, current_user(), str(data.get("kind", "note")),
                                      str(data.get("content", "")), source=str(data.get("source", "")),
                                      sensitivity=str(data.get("sensitivity", "low")))
                conn.close()
                return self.send_json(201, {"event_id": eid})
            if path == "/api/v1/memories":
                conn = app_conn()
                event_ids = data.get("event_ids") or []
                if not event_ids:
                    eid = store.add_event(conn, current_user(), str(data.get("kind", "note")),
                                          str(data.get("content", "")), sensitivity=str(data.get("sensitivity", "low")))
                    event_ids = [eid]
                mid = store.propose_memory(conn, current_user(), str(data.get("layer", "short")),
                                           str(data.get("topic", "")), str(data.get("content", "")),
                                           event_ids, sensitivity=str(data.get("sensitivity", "low")),
                                           confidence=str(data.get("confidence", "medium")))
                conn.close()
                return self.send_json(201, {"memory_id": mid})
            if path == "/api/v1/plans":
                conn = app_conn()
                pid = store.create_plan(conn, current_user(), str(data.get("title", "30 天计划")))
                conn.close()
                return self.send_json(201, {"plan_id": pid})
            if path.startswith("/api/v1/plans/") and path.endswith("/actions"):
                pid = path.split("/")[4]
                conn = app_conn()
                aid = store.add_action(conn, pid, str(data.get("title", "动作"))[:80],
                                              str(data.get("due_at", ""))[:40], current_user())
                conn.close()
                return self.send_json(201, {"action_id": aid})
            if path.startswith("/api/v1/actions/") and path.endswith("/complete"):
                aid = path.split("/")[4]
                conn = app_conn()
                store.complete_action(conn, aid, current_user())
                conn.close()
                return self.send_json(200, {"action_id": aid, "status": "done"})
            if path.startswith("/api/v1/memories/") and path.endswith("/confirm"):
                mid = path.split("/")[4]
                conn = app_conn()
                store.confirm_memory(conn, current_user(), mid)
                conn.close()
                return self.send_json(200, {"memory_id": mid, "status": "active"})
            if path.startswith("/api/v1/memories/") and path.endswith("/correct"):
                mid = path.split("/")[4]
                conn = app_conn()
                n = store.revise_memory(conn, current_user(), mid, str(data.get("content", "")), str(data.get("reason", "用户纠正")))
                conn.close()
                return self.send_json(200, {"memory_id": mid, "revision": n})
            if path == "/api/v1/decision":
                return self.send_json(200, self.decision(data))
            if path == "/api/v1/profile":
                conn = app_conn()
                for d in data.get("dimensions", []):
                    store.set_dimension(conn, current_user(), d["dimension"], float(d["low"]), float(d["high"]),
                                        d.get("evidence", []), d.get("counter", []))
                for c in data.get("constraints", []):
                    store.set_constraint(conn, current_user(), c["key"], str(c["value"]), c.get("evidence_event_id"))
                conn.close()
                return self.send_json(200, {"status": "saved"})
        except Exception as exc:
            if self._streamed:
                # 响应头早就发出去了，再写一个 HTTP 响应会破坏协议；
                # 只能在流里报错，然后让连接关掉。
                try:
                    self.sse_send({"error": "这次回复中断了，重发一遍我就接着说", "done": True})
                except Exception:
                    pass
                return
            return self.fail(400, safe_error(exc))
        return self.fail(404, "未知接口")

    def do_PUT(self):
        if self.route_path() != "/api/v1/profile":
            return self.fail(404, "未知接口")
        if not self.require("app", write=True):
            return
        try:
            data = self.body()
            conn = app_conn()
            for d in data.get("dimensions", []):
                store.set_dimension(conn, current_user(), d["dimension"], float(d["low"]), float(d["high"]),
                                    d.get("evidence", []), d.get("counter", []))
            for c in data.get("constraints", []):
                store.set_constraint(conn, current_user(), c["key"], str(c["value"]), c.get("evidence_event_id"))
            conn.close()
            return self.send_json(200, {"status": "saved"})
        except Exception as exc:
            return self.fail(400, safe_error(exc))

    def do_DELETE(self):
        path = self.route_path()
        if not path.startswith("/api/v1/memories/"):
            return self.fail(404, "未知接口")
        if len(path.split("/")) < 5:
            return self.fail(400, "缺少记忆 id")
        if not self.require("app", write=True):
            return
        try:
            mid = path.split("/")[4]
            conn = app_conn()
            memory_agent.forget_memory(conn, current_user(), mid, "Web 删除")
            try:
                wiki_mod.sync_user(conn, current_user())
            except Exception:
                pass
            conn.close()
            return self.send_json(200, {"memory_id": mid, "status": "deleted"})
        except Exception as exc:
            return self.fail(400, safe_error(exc))


def all_user_ids() -> list[str]:
    conn = app_conn()
    try:
        ids = [r[0] for r in conn.execute("SELECT id FROM users")]
        ids += [r[0] for r in conn.execute("SELECT user_id FROM accounts WHERE active=1")]
        return sorted(set(ids))
    finally:
        conn.close()


def industry_push(conn, user_id: str) -> list[str]:
    """每天最多一条：知识库里看得到跟你对得上的新东西，她主动说一句。"""
    if os.getenv("INDUSTRY_PUSH_ENABLED", "on").strip().lower() in ("0", "off", "false", "no"):
        return []
    # 只给真正聊过的人推；没说过话的新账号不该一启动就收到“跟你对得上”的消息
    if not conn.execute("SELECT 1 FROM chat_turns WHERE user_id=? AND role='user' LIMIT 1",
                        (user_id,)).fetchone():
        return []
    today = datetime.now().date().isoformat()
    if conn.execute(
            "SELECT 1 FROM p_events WHERE user_id=? AND kind='industry_push' "
            "AND substr(created_at,1,10)=?", (user_id, today)).fetchone():
        return []
    keywords: list[str] = []
    for r in conn.execute("SELECT key,value FROM constraints WHERE user_id=?", (user_id,)):
        if r[0] in ("major", "exam_track") and str(r[1]).strip():
            keywords.append(str(r[1]).strip())
    for r in conn.execute("SELECT text FROM p_events WHERE user_id=? AND kind='say' "
                          "ORDER BY id DESC LIMIT 4", (user_id,)):
        try:
            keywords.extend(chat_mod.kb_keywords(str(r[0])))
        except Exception:
            pass
    if not keywords:
        return []
    seen_kw: set[str] = set()
    rows: list[dict] = []
    kconn = kb_conn()
    try:
        for kw in keywords:
            if not kw or kw in seen_kw:
                continue
            seen_kw.add(kw)
            rows = kb_query.search(kconn, keyword=kw, limit=3)
            if rows:
                break
    finally:
        kconn.close()
    for r in rows:
        claim = (r.get("claim") or "").strip()
        if len(claim) < 10:
            continue
        if conn.execute("SELECT 1 FROM p_events WHERE user_id=? AND kind='industry_push' AND text=?",
                        (user_id, claim[:120])).fetchone():
            continue
        src = (r.get("sources") or [{}])[0]
        name = src.get("source_name") or "知识库"
        when = (r.get("valid_from") or "")[:10]
        try:
            line = chat_mod.compose_industry_line(claim, name, when)
        except Exception:
            line = ""
        if not line:
            tail = f"（{name}，{when}）" if when else f"（{name}）"
            line = f"刚看到一条，跟你对得上：{claim[:60]}{tail}"
        text = line[:120]
        proactive.enqueue(conn, user_id, text, reason="industry")
        proactive.log_event(conn, user_id, "industry_push", claim[:120])
        return [text]
    return []


def main() -> None:
    init_app()
    decision_mod.BUDGET = decision_budget
    if notify_mod.start(app_conn, all_user_ids):
        print("reminder webhook enabled", flush=True)
    threading.Thread(target=ingest_scheduler, daemon=True, name="ingest").start()
    proactive.start(app_conn, all_user_ids, store)

    def industry_loop():
        try:
            time.sleep(int(os.getenv("INDUSTRY_PUSH_STARTUP_DELAY_SECONDS", "600")))
        except Exception:
            time.sleep(600)
        while True:
            try:
                if 8 <= datetime.now().hour < 22:
                    c = app_conn()
                    try:
                        for uid in all_user_ids():
                            industry_push(c, uid)
                    finally:
                        c.close()
            except Exception as exc:
                print(f"[industry] {exc}", flush=True)
            time.sleep(3600)

    threading.Thread(target=industry_loop, daemon=True, name="industry").start()
    port = int(os.getenv("PORT", "8080"))
    httpd = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"companion web listening on :{port}", flush=True)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
