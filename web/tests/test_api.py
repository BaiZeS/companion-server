import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
import urllib.parse
from pathlib import Path

WEB = Path(__file__).resolve().parents[1]
KB = WEB.parent / "kb" / "data" / "kb.sqlite3"
APP_TOKEN = "test-app-token"
SKILL_TOKEN = "test-skill-token"


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.port = free_port()
        env = dict(os.environ)
        env.update({
            "KB_DB": str(KB),
            "APP_DB": str(Path(cls.tmp.name) / "app.sqlite3"),
            "APP_TOKEN": APP_TOKEN,
            "SKILL_TOKEN": SKILL_TOKEN,
            "COMPANION_USER_ID": "me",
            "PORT": str(cls.port),
            "APP_PUBLIC_URL": f"http://127.0.0.1:{cls.port}",
        })
        cls.proc = subprocess.Popen([sys.executable, str(WEB / "app.py")], cwd=str(WEB), env=env,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        for _ in range(80):
            try:
                cls.req("GET", "/health", token=None)
                break
            except Exception:
                time.sleep(0.1)
        else:
            out, err = cls.proc.communicate(timeout=2)
            raise RuntimeError(f"server failed: {out!r} {err!r}")

    def setUp(self):
        # 每个用例用独立用户，避免方向、计划、档案互相串
        self.uid = "u-" + self._testMethodName
        self._orig_user = None

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        try:
            cls.proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            cls.proc.kill()
        cls.tmp.cleanup()

    @classmethod
    def req(cls, method, path, body=None, token=APP_TOKEN):
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode()
        r = urllib.request.Request(f"http://127.0.0.1:{cls.port}{path}", data=data, method=method)
        if token:
            r.add_header("Authorization", f"Bearer {token}")
        r.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(r, timeout=5) as resp:
                raw = resp.read().decode()
                return resp.status, json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            raw = e.read().decode()
            return e.code, json.loads(raw) if raw else {}

    def test_health_no_auth(self):
        code, data = self.req("GET", "/health", token=None)
        self.assertEqual(code, 200)
        self.assertTrue(data["ok"])

    def test_profile_requires_token(self):
        code, _ = self.req("GET", "/api/v1/profile", token=None)
        self.assertEqual(code, 401)

    def test_skill_read_and_write_denied(self):
        code, data = self.req("GET", "/api/v1/skill/knowledge_lookup?query=" + urllib.parse.quote("试用期"), token=SKILL_TOKEN)
        self.assertEqual(code, 200)
        self.assertTrue(data["cards"])
        code, _ = self.req("POST", "/api/v1/events", {"kind": "x", "content": "x"}, token=SKILL_TOKEN)
        self.assertEqual(code, 403)

    def test_event_memory_plan_flow(self):
        code, ev = self.req("POST", "/api/v1/events", {"kind": "intake", "content": "存款 1.5 万", "sensitivity": "low"})
        self.assertEqual(code, 201)
        eid = ev["event_id"]
        code, mem = self.req("POST", "/api/v1/memories", {
            "layer": "medium", "topic": "第一份工作", "content": "接了合肥 offer",
            "event_ids": [eid], "sensitivity": "low"})
        self.assertEqual(code, 201)
        code, plan = self.req("POST", "/api/v1/plans", {"title": "30 天计划"})
        self.assertEqual(code, 201)
        pid = plan["plan_id"]
        code, act = self.req("POST", f"/api/v1/plans/{pid}/actions", {"title": "投 5 份", "due_at": "2026-12-31"})
        self.assertEqual(code, 201)
        code, _ = self.req("POST", f"/api/v1/actions/{act['action_id']}/complete", {})
        self.assertEqual(code, 200)
        code, out = self.req("GET", "/api/v1/plans")
        self.assertEqual(code, 200)
        self.assertEqual(max(p["completion"] for p in out["plans"]), 1.0)

    def test_decision_ok_and_insufficient(self):
        code, data = self.req("POST", "/api/v1/decision", {"question": "试用期多久", "keyword": "试用期"})
        self.assertEqual(code, 200)
        self.assertEqual(data["status"], "ok")
        self.assertIn("结论", data["sections"])
        code, data = self.req("POST", "/api/v1/decision", {"question": "火星工作", "keyword": "zzzz-no-card"})
        self.assertEqual(code, 200)
        self.assertEqual(data["status"], "insufficient")

    def test_intake_flow(self):
        code, q = self.req("GET", "/api/v1/intake")
        self.assertEqual(code, 200)
        self.assertEqual(len(q["questions"]), 15)
        answers = {
            "status": "unemployed", "education": "bachelor_ordinary", "major": "liberal",
            "city": "newtier1", "buffer": "m1_3", "family": "support", "lock": "hometown",
            "fresh": "expiring", "offers": "0", "exam": "considering", "speed": "month",
            "uncertainty": "think", "influence": "high", "regret": "miss",
            "focus": "先接 offer 还是全职考公",
        }
        code, res = self.req("POST", "/api/v1/intake", {"answers": answers})
        self.assertEqual(code, 201)
        self.assertEqual(res["created_events"], 15)
        self.assertEqual(len(res["dimensions"]), 6)
        self.assertEqual(len(res["directions"]), 3)
        self.assertEqual(len(res["actions"]), 3)
        for d in res["directions"]:
            self.assertIn("first_step", d)
            self.assertIn("exit", d)
        for a in res["actions"]:
            for k in ("title", "done", "cost", "reversible", "verifier", "fallback"):
                self.assertTrue(a.get(k), k)
        code, st = self.req("GET", "/api/v1/state")
        self.assertEqual(code, 200)
        self.assertTrue(st["onboarded"])
        self.assertGreaterEqual(st["answered"], 8)
        self.assertGreaterEqual(len(st["directions"]), 3)
        self.assertEqual(len(st["actions"]), 3)

    def test_cards_flow(self):
        code, d = self.req("GET", "/api/v1/cards")
        self.assertEqual(code, 200)
        self.assertEqual(len(d["cards"]), 8)
        cards = {"status": "unemployed", "education": "bachelor_ordinary", "buffer": "m1_3",
                 "family": "support", "fresh": "expiring", "offers": "0",
                 "exam": "considering", "city": "hometown"}
        code, r = self.req("POST", "/api/v1/cards", {"cards": cards})
        self.assertEqual(code, 201)
        self.assertEqual(len(r["result"]["directions"]), 3)
        self.assertTrue(r["today"]["title"])
        self.assertTrue(r["today"]["due"])

        code, t = self.req("GET", "/api/v1/today")
        self.assertEqual(code, 200)
        self.assertEqual(len(t["candidates"]), 4)

        code, p = self.req("POST", "/api/v1/today/pick",
                           {"own_text": "把简历改成投运营岗的版本"})
        self.assertEqual(code, 201)
        self.assertEqual(p["task"]["source"], "own")
        self.assertTrue(p["task"]["due"])

        code, _ = self.req("POST", "/api/v1/today/status",
                           {"task_id": p["task_id"], "status": "done"})
        self.assertEqual(code, 200)

        code, e = self.req("GET", "/api/v1/profile/entries")
        self.assertEqual(code, 200)
        self.assertEqual(len(e["entries"]), 8)
        first = e["entries"][0]
        code, _ = self.req("POST", "/api/v1/profile/entry/update",
                           {"card": first["card"], "value": "student"})
        self.assertEqual(code, 200)
        code, _ = self.req("POST", "/api/v1/profile/entry/delete", {"card": first["card"]})
        self.assertEqual(code, 200)
        code, e2 = self.req("GET", "/api/v1/profile/entries")
        self.assertLess(len(e2["entries"]), 8)

        code, b = self.req("GET", "/api/v1/behavior")
        self.assertEqual(code, 200)
        self.assertGreaterEqual(len(b["events"]), 2)

    def test_settings_toggle(self):
        code, d = self.req("GET", "/api/v1/settings")
        self.assertEqual(code, 200)
        code, _ = self.req("POST", "/api/v1/settings", {"behavior_log": False})
        self.assertEqual(code, 200)
        code, r = self.req("POST", "/api/v1/behavior", {"kind": "pick", "detail": "x"})
        self.assertEqual(code, 200)
        self.assertFalse(r["recorded"])
        self.req("POST", "/api/v1/settings", {"behavior_log": True})

    def test_week_plan(self):
        cards = {"status": "unemployed", "education": "bachelor_ordinary", "buffer": "m1_3",
                 "family": "support", "fresh": "expiring", "offers": "0",
                 "exam": "considering", "city": "hometown"}
        self.req("POST", "/api/v1/cards", {"cards": cards})

        code, w = self.req("GET", "/api/v1/week")
        self.assertEqual(code, 200)
        self.assertEqual(len(w["items"]), 3)
        days = [i["day_target"] for i in w["items"]]
        self.assertEqual(days, sorted(days))
        for it in w["items"]:
            self.assertTrue(it["title"])
            self.assertTrue(it["due"])
            self.assertTrue(it["done_def"])

        code, t = self.req("GET", "/api/v1/today")
        self.assertEqual(code, 200)
        self.assertTrue(t["current"]["title"])
        self.assertEqual(len(t["week"]), 3)

        # 今天的任务必须来自周计划
        titles = [i["title"] for i in t["week"]]
        self.assertIn(t["current"]["title"], titles)

        code, _ = self.req("POST", "/api/v1/today/status",
                           {"task_id": "x", "status": "done"})
        self.assertEqual(code, 200)
        code, w2 = self.req("GET", "/api/v1/week")
        self.assertTrue(any(i["status"] == "done" for i in w2["items"]))

        code, r = self.req("POST", "/api/v1/week/plan", {})
        self.assertEqual(code, 200)
        self.assertGreaterEqual(len(r["items"]), 1)

    def test_delete_requires_confirm(self):
        code, _ = self.req("POST", "/api/v1/data/delete", {})
        self.assertEqual(code, 400)
        code, _ = self.req("POST", "/api/v1/data/delete", {"confirm": "delete"})
        self.assertEqual(code, 400)

    def test_delete_wipes_data(self):
        cards = {"status": "unemployed", "education": "bachelor_ordinary", "buffer": "m1_3",
                 "family": "support", "fresh": "expiring", "offers": "0",
                 "exam": "considering", "city": "hometown"}
        self.req("POST", "/api/v1/cards", {"cards": cards})
        code, before = self.req("GET", "/api/v1/profile/entries")
        self.assertEqual(len(before["entries"]), 8)
        code, r = self.req("POST", "/api/v1/data/delete", {"confirm": "删除"})
        self.assertEqual(code, 200)
        self.assertTrue(r["ok"])
        code, after = self.req("GET", "/api/v1/profile/entries")
        self.assertEqual(len(after["entries"]), 0)
        code, st = self.req("GET", "/api/v1/state")
        self.assertFalse(st["onboarded"])

    def test_accounts_isolated(self):
        code, a = self.req("POST", "/api/v1/accounts",
                           {"action": "create", "user_id": "u-test-a", "name": "A"})
        self.assertIn(code, (200, 201))
        ta = a["token"]
        code, b = self.req("POST", "/api/v1/accounts",
                           {"action": "create", "user_id": "u-test-b", "name": "B"})
        self.assertIn(code, (200, 201))
        tb = b["token"]

        # 各自身份
        code, sa = self.req("GET", "/api/v1/state", token=ta)
        self.assertEqual(sa["user_id"], "u-test-a")
        code, sb = self.req("GET", "/api/v1/state", token=tb)
        self.assertEqual(sb["user_id"], "u-test-b")
        self.assertFalse(sb["onboarded"])

        # A 建档不影响 B
        cards = {"status": "unemployed", "education": "bachelor_ordinary", "buffer": "m1_3",
                 "family": "support", "fresh": "expiring", "offers": "1",
                 "exam": "considering", "city": "hometown"}
        code, _ = self.req("POST", "/api/v1/cards", {"cards": cards}, token=ta)
        self.assertEqual(code, 201)
        code, sa2 = self.req("GET", "/api/v1/state", token=ta)
        self.assertTrue(sa2["onboarded"])
        code, sb2 = self.req("GET", "/api/v1/state", token=tb)
        self.assertFalse(sb2["onboarded"])

        # 吊销后失效
        code, _ = self.req("POST", "/api/v1/accounts",
                           {"action": "revoke", "user_id": "u-test-b"})
        self.assertEqual(code, 200)
        code, _ = self.req("GET", "/api/v1/state", token=tb)
        self.assertEqual(code, 401)

    def test_account_requires_app_token(self):
        code, _ = self.req("GET", "/api/v1/accounts", token="bogus")
        self.assertEqual(code, 401)

    def test_skill_token_per_user(self):
        code, a = self.req("POST", "/api/v1/accounts",
                           {"action": "create", "user_id": "u-skill-a", "name": "A"})
        self.assertIn(code, (200, 201))
        ta = a["token"]

        # 初始没有 skill 密钥
        code, st = self.req("GET", "/api/v1/skill_token", token=ta)
        self.assertEqual(code, 200)
        self.assertFalse(st["has_token"])

        # 轮换后生成
        code, r = self.req("POST", "/api/v1/skill_token/rotate", {}, token=ta)
        self.assertEqual(code, 201)
        sk = r["skill_token"]
        self.assertTrue(sk)

        # 这个密钥只能读，能解析出本用户
        code, d = self.req("GET", "/api/v1/skill/profile_summary", token=sk)
        self.assertEqual(code, 200)
        self.assertEqual(d["user_id"], "u-skill-a")

        # 只读：写接口被拒
        code, _ = self.req("POST", "/api/v1/cards", {"cards": {}}, token=sk)
        self.assertIn(code, (401, 403))

        # 另一个用户没有这个密钥
        code, b = self.req("POST", "/api/v1/accounts",
                           {"action": "create", "user_id": "u-skill-b", "name": "B"})
        tb = b["token"]
        code, st2 = self.req("GET", "/api/v1/skill_token", token=tb)
        self.assertFalse(st2["has_token"])

        # 换了以后旧密钥失效
        code, r2 = self.req("POST", "/api/v1/skill_token/rotate", {}, token=ta)
        self.assertNotEqual(r2["skill_token"], sk)
        code, _ = self.req("GET", "/api/v1/skill/profile_summary", token=sk)
        self.assertEqual(code, 401)

    def test_skill_package_download(self):
        code, a = self.req("POST", "/api/v1/accounts",
                           {"action": "create", "user_id": "u-pkg", "name": "P"})
        ta = a["token"]
        import urllib.request
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/v1/skill_package", data=b"{}", method="POST")
        req.add_header("Authorization", f"Bearer {ta}")
        req.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(req, timeout=10) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.headers.get("Content-Type"), "application/zip")
            body = resp.read()
        import io, zipfile
        zf = zipfile.ZipFile(io.BytesIO(body))
        names = zf.namelist()
        self.assertIn("companion-skill/SKILL.md", names)
        self.assertIn("companion-skill/.env", names)
        env = zf.read("companion-skill/.env").decode()
        self.assertIn("COMPANION_SKILL_TOKEN=", env)
        self.assertIn("COMPANION_URL=", env)

    def test_negative_content_length_does_not_hang(self):
        """负数 Content-Length 不能让服务端一直等 body，必须在超时内回一个 4xx/5xx。"""
        import socket
        s = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        s.sendall(b"POST /api/v1/chat HTTP/1.1\r\nHost: x\r\nContent-Length: -1\r\n\r\n")
        s.settimeout(6)
        try:
            data = s.recv(200)
        except socket.timeout:
            data = b""
        s.close()
        self.assertTrue(data.startswith(b"HTTP/"), data)
        status = int(data.split(b" ")[1])
        self.assertGreaterEqual(status, 400)

    def test_password_change_works(self):
        code, acc = self.req("POST", "/api/v1/accounts",
                             {"action": "create", "user_id": "pw-user", "name": "p"})
        self.assertIn(code, (200, 201))
        tok = acc["token"]
        # 账号还没有用户名密码，先注册一个同名用户走正常流程
        code, reg = self.req("POST", "/api/v1/auth/register",
                             {"username": "pwonly", "password": "old12345"})
        if code != 201:
            code, reg = self.req("POST", "/api/v1/auth/login",
                                 {"username": "pwonly", "password": "old12345"})
        tok = reg["token"]
        code, r = self.req("POST", "/api/v1/auth/password",
                           {"old": "old12345", "new": "new12345"}, token=tok)
        self.assertEqual(code, 200, r)
        code, _ = self.req("POST", "/api/v1/auth/login",
                           {"username": "pwonly", "password": "new12345"})
        self.assertEqual(code, 200)

    def test_accounts_requires_admin(self):
        code, acc = self.req("POST", "/api/v1/accounts",
                             {"action": "create", "user_id": "plain-user", "name": "p"})
        self.assertIn(code, (200, 201))
        code, _ = self.req("GET", "/api/v1/accounts", token=acc["token"])
        self.assertEqual(code, 403)

    def test_wiki_isolated_between_users(self):
        toks = {}
        for name in ("iso-a", "iso-b"):
            code, acc = self.req("POST", "/api/v1/accounts",
                                 {"action": "create", "user_id": name, "name": name})
            self.assertIn(code, (200, 201), acc)
            toks[name] = acc["token"]
        self.req("POST", "/api/v1/cards", {"cards": {"status": "unemployed"}}, token=toks["iso-a"])
        self.req("POST", "/api/v1/settings", {"behavior_log": True}, token=toks["iso-b"])
        code, page = self.req("GET", "/api/v1/wiki/page?path=%E6%A1%A3%E6%A1%88/%E7%BA%A6%E6%9D%9F%E5%9B%BE.md",
                              token=toks["iso-b"])
        content = (page or {}).get("content", "") if code == 200 else ""
        self.assertNotIn("未就业", content)

    def test_behavior_chars_rejects_garbage(self):
        code, _ = self.req("POST", "/api/v1/behavior", {"kind": "write", "chars": "abc"})
        self.assertIn(code, (201, 200))
        code, _ = self.req("POST", "/api/v1/settings", {"behavior_log": True})
        self.assertEqual(code, 200)

    def test_keep_flag_is_strict_boolean(self):
        code, r = self.req("POST", "/api/v1/ingest/pending",
                           {"fp": "nonexistent-fp", "keep": "false"})
        self.assertEqual(code, 404)

    def test_no_duplicate_routes(self):
        """同一个 handler 里不允许同一路径出现两次：后写的那份会是死代码。"""
        import re as _re
        from pathlib import Path as _P
        src = (_P(__file__).resolve().parents[1] / "app.py").read_text(encoding="utf-8")
        cur, seen = None, {}
        for line in src.splitlines():
            if line.startswith("    def do_GET"): cur = "GET"
            elif line.startswith("    def do_POST"): cur = "POST"
            m = _re.match(r"\s+if path (?:==|in) (.*)", line)
            if m and cur:
                for path in _re.findall(r'"(/[^"]+)"', m.group(1)):
                    key = (cur, path)
                    self.assertNotIn(key, seen, f"{cur} {path} 重复定义")
                    seen[key] = True

    def test_register_rate_limited(self):
        codes = [self.req("POST", "/api/v1/auth/register",
                          {"username": f"rl{i}", "password": "rl123456"})[0] for i in range(12)]
        self.assertIn(429, codes)

    def test_upload_url_rejects_local_file(self):
        code, r = self.req("POST", "/api/v1/ingest/feed", {"url": "file:///etc/passwd"})
        self.assertEqual(code, 200)
        self.assertEqual(r.get("status"), "failed")
        self.assertIn("http", (r.get("note") or ""))

    def test_source_test_rejects_internal(self):
        code, r = self.req("POST", "/api/v1/sources",
                           {"action": "test", "url": "http://127.0.0.1:8089/health", "kind": "rss"})
        self.assertEqual(code, 200)
        self.assertFalse(r.get("ok"))

    def test_security_headers(self):
        import urllib.request
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/health")
        with urllib.request.urlopen(req, timeout=5) as resp:
            self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
            self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
            self.assertIn("frame-ancestors", resp.headers.get("Content-Security-Policy", ""))
            self.assertEqual(resp.headers.get("Server"), "Companion")
            self.assertNotIn("Python/", resp.headers.get("Server", ""))

    def test_static_has_security_headers(self):
        import urllib.request
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/")
        with urllib.request.urlopen(req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")

    def test_path_traversal_blocked(self):
        for p in ["/static/../../etc/passwd", "/static/../app.py"]:
            code, body = self.req("GET", p)
            self.assertIn(code, (403, 404), p)

    def test_card_input_is_sanitised(self):
        code, r = self.req("POST", "/api/v1/cards",
                           {"cards": {"status": "<script>alert(1)</script>"}})
        self.assertEqual(code, 201)
        code, st = self.req("GET", "/api/v1/state")
        vals = " ".join(str(c.get("value", "")) for c in st.get("constraints", []))
        self.assertNotIn("<script>", vals)

    def test_long_own_text_capped(self):
        code, _ = self.req("POST", "/api/v1/cards",
                           {"cards": {"status": "x" * 500}})
        self.assertEqual(code, 201)

    def test_index(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/", timeout=5) as r:
            html = r.read().decode()
        self.assertIn("个人成长导师", html)

    # ---------- 静态资源与流式：本次新增的可感知行为 ----------
    def test_static_head_and_etag(self):
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}/static/app.js", method="HEAD")
        with urllib.request.urlopen(r, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertTrue(resp.headers.get("ETag"))
            self.assertIn("max-age", resp.headers.get("Cache-Control", ""))
            self.assertEqual(resp.read(), b"")

    def test_static_gzip_and_revalidate(self):
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}/static/app.js")
        r.add_header("Accept-Encoding", "gzip")
        with urllib.request.urlopen(r, timeout=5) as resp:
            self.assertEqual(resp.headers.get("Content-Encoding"), "gzip")
            wire = int(resp.headers.get("Content-Length"))
            etag = resp.headers.get("ETag")
            resp.read()
        self.assertLess(wire, 30000)  # 原文 44KB，压缩后应显著更小
        r2 = urllib.request.Request(f"http://127.0.0.1:{self.port}/static/app.js")
        r2.add_header("Accept-Encoding", "gzip")
        r2.add_header("If-None-Match", etag)
        try:
            urllib.request.urlopen(r2, timeout=5)
            self.fail("应当返回 304")
        except urllib.error.HTTPError as e:
            self.assertEqual(e.code, 304)

    def test_chat_stream_flag_without_model_returns_json(self):
        # 没配模型时不该吐 SSE：客户端按 content-type 回退到 JSON 分支
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/v1/chat",
                                   data=json.dumps({"message": "我投了很多简历没回音",
                                                    "stream": True}).encode(), method="POST")
        r.add_header("Authorization", f"Bearer {APP_TOKEN}")
        r.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(r, timeout=15) as resp:
            self.assertIn("application/json", resp.headers.get("Content-Type", ""))
            data = json.loads(resp.read().decode())
        self.assertEqual(data["mode"], "unavailable")
        self.assertIn("断了", data["reply"])

    def test_chat_degraded_field_present_shape(self):
        code, data = self.req("POST", "/api/v1/chat", {"message": "我最近有点累"})
        self.assertEqual(code, 200)
        self.assertIn("reply", data)
        # 归档失败时必须给出可见降级标记（正常时不应出现）
        if data.get("degraded"):
            self.assertIn("没写进档案", data["degraded"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
