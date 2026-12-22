import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

WEB = Path(__file__).resolve().parents[1]
KB = WEB.parent / "kb" / "data" / "kb.sqlite3"
APP_TOKEN = "test-app-token"


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class PrefsApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.port = free_port()
        env = dict(os.environ)
        env.update({
            "KB_DB": str(KB),
            "APP_DB": str(Path(cls.tmp.name) / "app.sqlite3"),
            "WIKI_DIR": str(Path(cls.tmp.name) / "memory-wiki"),
            "APP_TOKEN": APP_TOKEN,
            "SKILL_TOKEN": "test-skill-token",
            "COMPANION_USER_ID": "me",
            "PORT": str(cls.port),
            "DAILY_INGEST_ENABLED": "false",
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
            with urllib.request.urlopen(r, timeout=8) as resp:
                raw = resp.read().decode()
                return resp.status, json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            raw = e.read().decode()
            try:
                return e.code, json.loads(raw)
            except Exception:
                return e.code, {"raw": raw}

    def user(self, name):
        code, reg = self.req("POST", "/api/v1/auth/register",
                             {"username": name, "password": "test-pass-123"}, token=None)
        self.assertEqual(code, 201, reg)
        return reg["token"]

    def test_preferences_defaults_and_roundtrip(self):
        tok = self.user("pref-one")
        code, p = self.req("GET", "/api/v1/preferences", token=tok)
        self.assertEqual(code, 200)
        self.assertEqual(p["mentor_name"], "知夏")
        self.assertEqual(len(p["skills"]), 6)
        self.assertTrue(p["behavior_log"])

        code, p = self.req("POST", "/api/v1/preferences", {
            "mentor_name": " 阿夏 ", "user_address": "小陈", "avatar": "moon",
            "voice": "clear", "chat_bg": "night", "opening": "night",
            "skills": ["resume", "emotion", "not-a-skill", "resume"],
        }, token=tok)
        self.assertEqual(code, 200)
        self.assertEqual(p["mentor_name"], "阿夏")
        self.assertEqual(p["user_address"], "小陈")
        self.assertEqual(p["avatar"], "moon")
        self.assertEqual(p["skills"], ["resume", "emotion"])

        # 非法枚举值不应覆盖已有设置
        code, p = self.req("POST", "/api/v1/preferences", {"avatar": "hacker", "voice": "x"}, token=tok)
        self.assertEqual(code, 200)
        self.assertEqual(p["avatar"], "moon")
        self.assertEqual(p["voice"], "clear")

        code, p2 = self.req("GET", "/api/v1/preferences", token=tok)
        self.assertEqual(p2["mentor_name"], "阿夏")
        self.assertEqual(p2["skills"], ["resume", "emotion"])
        # 另一个用户仍然看到默认值
        tok2 = self.user("pref-two")
        code, other = self.req("GET", "/api/v1/preferences", token=tok2)
        self.assertEqual(other["mentor_name"], "知夏")
        self.assertEqual(other["user_address"], "")

    def test_stars_add_list_delete(self):
        tok = self.user("star-one")
        code, d = self.req("GET", "/api/v1/stars", token=tok)
        self.assertEqual(code, 200)
        self.assertEqual(d["cards"], [])
        code, r = self.req("POST", "/api/v1/stars", {"quote": "", "source": "chat"}, token=tok)
        self.assertEqual(code, 400)
        code, r = self.req("POST", "/api/v1/stars", {"quote": "先别急着选。", "source": "chat"}, token=tok)
        self.assertEqual(code, 201, r)
        sid = r["card"]["id"]
        self.assertTrue(sid.startswith("S-"))
        code, d = self.req("GET", "/api/v1/stars", token=tok)
        self.assertEqual(len(d["cards"]), 1)
        self.assertEqual(d["cards"][0]["quote"], "先别急着选。")
        # 另一个用户看不到
        tok2 = self.user("star-two")
        code, d2 = self.req("GET", "/api/v1/stars", token=tok2)
        self.assertEqual(d2["cards"], [])
        code, r = self.req("POST", "/api/v1/stars/delete", {"id": sid}, token=tok)
        self.assertEqual(code, 200)
        code, d = self.req("GET", "/api/v1/stars", token=tok)
        self.assertEqual(d["cards"], [])
        code, _ = self.req("POST", "/api/v1/stars/delete", {"id": sid}, token=tok)
        self.assertEqual(code, 404)

    def test_commitments_list_and_done(self):
        tok = self.user("wish-one")
        code, d = self.req("GET", "/api/v1/commitments", token=tok)
        self.assertEqual(code, 200)
        self.assertEqual(d["commitments"], [])
        code, r = self.req("POST", "/api/v1/commitment",
                           {"text": "这周投十份简历", "due_date": "2030-01-01"}, token=tok)
        self.assertEqual(code, 201)
        cid = r["id"]
        code, d = self.req("GET", "/api/v1/commitments", token=tok)
        self.assertEqual(len(d["commitments"]), 1)
        self.assertEqual(d["commitments"][0]["status"], "open")
        self.assertIsNotNone(d["commitments"][0]["days_left"])
        code, r = self.req("POST", f"/api/v1/commitments/{cid}/done", {}, token=tok)
        self.assertEqual(code, 200)
        code, d = self.req("GET", "/api/v1/commitments", token=tok)
        self.assertEqual(d["commitments"][0]["status"], "done")
        code, _ = self.req("POST", "/api/v1/commitments/999999/done", {}, token=tok)
        self.assertEqual(code, 404)

    def test_direction_status(self):
        tok = self.user("dir-one")
        cards = {"status": "unemployed", "education": "bachelor_ordinary", "buffer": "m1_3",
                 "family": "support", "fresh": "expiring", "offers": "0",
                 "exam": "considering", "city": "hometown"}
        code, r = self.req("POST", "/api/v1/cards", {"cards": cards}, token=tok)
        self.assertEqual(code, 201, r)
        code, d = self.req("GET", "/api/v1/directions", token=tok)
        self.assertEqual(len(d["directions"]), 3)
        did = d["directions"][0]["id"]
        code, r = self.req("POST", f"/api/v1/directions/{did}/status",
                           {"status": "kept", "note": "先跑起来"}, token=tok)
        self.assertEqual(code, 200, r)
        self.assertEqual(r["direction"]["status"], "kept")
        self.assertEqual(r["direction"]["note"], "先跑起来")
        code, d = self.req("GET", "/api/v1/directions", token=tok)
        row = next(x for x in d["directions"] if x["id"] == did)
        self.assertEqual(row["status"], "kept")
        code, _ = self.req("POST", f"/api/v1/directions/{did}/status",
                           {"status": "nonsense"}, token=tok)
        self.assertEqual(code, 400)
        code, _ = self.req("POST", "/api/v1/directions/D-nope/status",
                           {"status": "kept"}, token=tok)
        self.assertEqual(code, 404)

    def test_data_delete_clears_prefs_and_stars(self):
        tok = self.user("wipe-one")
        code, _ = self.req("POST", "/api/v1/preferences", {"user_address": "小陈", "avatar": "ink"}, token=tok)
        self.assertEqual(code, 200)
        code, _ = self.req("POST", "/api/v1/stars", {"quote": "留一句"}, token=tok)
        self.assertEqual(code, 201)
        code, _ = self.req("POST", "/api/v1/data/delete", {"confirm": "删除"}, token=tok)
        self.assertEqual(code, 200)
        code, p = self.req("GET", "/api/v1/preferences", token=tok)
        self.assertEqual(code, 200)
        self.assertEqual(p["user_address"], "")
        self.assertEqual(p["avatar"], "warm")
        code, d = self.req("GET", "/api/v1/stars", token=tok)
        self.assertEqual(d["cards"], [])

    def test_index_has_new_app(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/", timeout=5) as r:
            html = r.read().decode()
        self.assertIn("个人成长导师", html)
        self.assertIn("app.js", html)
        self.assertIn("views.js", html)

    def test_chat_retry_manual_edit(self):
        tok = self.user("retry-one")
        code, out = self.req("POST", "/api/v1/chat", {"message": "我想聊聊最近的事"}, token=tok)
        self.assertEqual(code, 200)
        self.assertIn("turn_id", out)
        tid = out["turn_id"]
        code, _ = self.req("POST", "/api/v1/chat/retry", {"turn_id": tid, "text": "我自己改的这一句"}, token=tok)
        self.assertEqual(code, 200)
        code, h = self.req("GET", "/api/v1/chat/history", token=tok)
        self.assertEqual(code, 200)
        self.assertTrue(any(t["content"] == "我自己改的这一句" and t["role"] == "mentor" for t in h["turns"]))
        code, _ = self.req("POST", "/api/v1/chat/retry", {"turn_id": 999999, "text": "x"}, token=tok)
        self.assertEqual(code, 404)
        code, _ = self.req("POST", "/api/v1/chat/retry", {"text": "x"}, token=tok)
        self.assertEqual(code, 400)

    def test_first_screen_today_and_week_concurrent(self):
        tok = self.user("race-one")
        cards = {"status": "unemployed", "education": "bachelor_ordinary", "buffer": "m1_3",
                 "family": "support", "fresh": "expiring", "offers": "0",
                 "exam": "considering", "city": "hometown"}
        code, _ = self.req("POST", "/api/v1/cards", {"cards": cards}, token=tok)
        self.assertEqual(code, 201)
        result = {}
        def hit(name, path):
            result[name] = self.req("GET", path, token=tok)
        threads = [threading.Thread(target=hit, args=("today", "/api/v1/today")),
                   threading.Thread(target=hit, args=("week", "/api/v1/week"))]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=8)
        self.assertEqual(result["today"][0], 200, result.get("today"))
        self.assertEqual(result["week"][0], 200, result.get("week"))
        self.assertLessEqual(len(result["week"][1].get("items", [])), 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
