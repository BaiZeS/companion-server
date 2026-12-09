import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KB))

import ingest  # noqa: E402
import query  # noqa: E402
import daily  # noqa: E402


class KnowledgeBaseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db = Path(cls.tmp.name) / "kb.sqlite3"
        out = Path(cls.tmp.name) / "cards.jsonl"
        subprocess.run(
            [sys.executable, str(KB / "build_cards.py"), "--db", str(cls.db), "--out", str(out)],
            check=True, capture_output=True, text=True,
        )
        cls.conn = sqlite3.connect(cls.db)
        cls.conn.row_factory = sqlite3.Row

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()
        cls.tmp.cleanup()

    def test_402_cards_all_classified(self):
        n = self.conn.execute("SELECT COUNT(*) FROM knowledge_cards").fetchone()[0]
        self.assertEqual(n, 414)
        bad = self.conn.execute(
            "SELECT COUNT(*) FROM knowledge_cards WHERE card_type NOT IN ('事实卡','共识卡','约定卡','趋势卡')"
        ).fetchone()[0]
        self.assertEqual(bad, 0)

    def test_four_card_types_present(self):
        got = {r[0] for r in self.conn.execute("SELECT DISTINCT card_type FROM knowledge_cards")}
        self.assertEqual(got, {"事实卡", "共识卡", "约定卡", "趋势卡"})

    def test_every_card_has_source(self):
        missing = self.conn.execute(
            "SELECT COUNT(*) FROM knowledge_cards c WHERE NOT EXISTS (SELECT 1 FROM card_sources s WHERE s.card_id=c.id)"
        ).fetchone()[0]
        self.assertEqual(missing, 0)

    def test_source_registry_has_four_public_types(self):
        got = {r[0] for r in self.conn.execute("SELECT DISTINCT type FROM sources")}
        for t in ("institution", "organization", "practitioner", "secondary"):
            self.assertIn(t, got)

    def test_conflict_seed(self):
        subprocess.run(
            [sys.executable, str(KB / "seed_conflicts.py"), "--db", str(self.db)],
            check=True, capture_output=True, text=True,
        )
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM card_conflicts").fetchone()[0], 10)
        self.assertEqual(len(query.conflicts(self.conn)), 10)

    def test_query_filters(self):
        rows = query.search(self.conn, card_type="约定卡", granularity="L1", limit=5)
        self.assertTrue(rows)
        self.assertTrue(all(r["card_type"] == "约定卡" and r["granularity"] == "L1" for r in rows))

    def test_expired_card_is_filtered(self):
        self.conn.execute("UPDATE knowledge_cards SET valid_from='2000-01-01', half_life_days=1 WHERE id='C-M001'")
        self.conn.commit()
        rows = query.search(self.conn, keyword="城镇调查失业率", limit=20)
        self.assertNotIn("C-M001", [r["id"] for r in rows])
        rows2 = query.search(self.conn, keyword="城镇调查失业率", include_expired=True, limit=20)
        self.assertIn("C-M001", [r["id"] for r in rows2])


class IngestTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "ingest.sqlite3"
        self.conn = ingest.init_db(self.db)

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_same_url_only_once(self):
        calls = []

        def fetcher(url):
            calls.append(url)
            return "<html>ok</html>"

        a = ingest.ingest(self.conn, "https://example.com/a#x", fetcher, cost_cents=5, budget_cents=100)
        b = ingest.ingest(self.conn, "https://example.com/a", fetcher, cost_cents=5, budget_cents=100)
        self.assertFalse(a["cached"])
        self.assertTrue(b["cached"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0], 1)

    def test_budget_circuit_breaker(self):
        def fetcher(url):
            return "ok"

        ingest.ingest(self.conn, "https://example.com/a", fetcher, cost_cents=10, budget_cents=10)
        with self.assertRaises(ingest.BudgetExceeded):
            ingest.ingest(self.conn, "https://example.com/b", fetcher, cost_cents=1, budget_cents=10)


if __name__ == "__main__":
    unittest.main(verbosity=2)

class DailyIngestTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "daily.sqlite3"
        conn = sqlite3.connect(self.db)
        conn.executescript((KB / "schema.sql").read_text(encoding="utf-8"))
        conn.commit()
        conn.close()
        self.conn = daily.connect(self.db)

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def _src(self):
        return [{"id": "T", "name": "测试源", "tier": "T1", "level": "E1", "kind": "list",
                 "url": "https://example.com/list/",
                 "link_re": r'href="(\.?/?\d{6}/t\d{8}_\d+\.html)"'}]

    def _fetch(self, url):
        if url.endswith("/"):
            return ('<a href="./202612/t20261203_1.html">就业见习补贴上调</a>'
                    '<a href="./202612/t20261203_1.html">就业见习补贴上调</a>'
                    '<a href="./202611/t20261130_2.html">某地发布招聘公告</a>')
        return "<p>就业见习补贴由每月 1200 元提高到 1500 元，覆盖毕业两年内未就业毕业生。</p>"

    def _llm_high(self, system, user):
        return '{"score": 86, "level": "E1", "claim": "就业见习补贴提高到每月1500元"}'

    def test_extract_dedupes_within_page(self):
        html = self._fetch("https://example.com/list/")
        items = daily.extract(self._src()[0], html)
        self.assertEqual(len(items), 2)  # 同一链接只算一次

    def test_run_writes_cards(self):
        rep = daily.run(self.conn, sources=self._src(),
                        fetch_fn=self._fetch, llm=self._llm_high)
        self.assertEqual(len(rep["kept"]), 2)
        n = self.conn.execute(
            "SELECT COUNT(*) FROM knowledge_cards WHERE id LIKE 'C-D%'").fetchone()[0]
        self.assertEqual(n, 2)

    def test_second_run_all_duplicates(self):
        daily.run(self.conn, sources=self._src(), fetch_fn=self._fetch, llm=self._llm_high)
        rep = daily.run(self.conn, sources=self._src(), fetch_fn=self._fetch, llm=self._llm_high)
        self.assertEqual(rep["skipped_dup"], 2)
        self.assertEqual(len(rep["kept"]), 0)

    def test_low_score_not_kept(self):
        def low(system, user):
            return '{"score": 18, "level": "E3", "claim": "无关内容"}'
        rep = daily.run(self.conn, sources=self._src(), fetch_fn=self._fetch, llm=low)
        self.assertEqual(len(rep["kept"]), 0)
        self.assertEqual(rep["dropped"], 2)

    def test_disagree_goes_needs_review_but_kept(self):
        seq = {"n": 0}

        def flaky(system, user):
            seq["n"] += 1
            score = 90 if seq["n"] % 2 else 40
            return json.dumps({"score": score, "level": "E1", "claim": "测试事实"}, ensure_ascii=False)

        rep = daily.run(self.conn, sources=self._src()[:1], fetch_fn=self._fetch, llm=flaky)
        rows = self.conn.execute(
            "SELECT status FROM knowledge_cards WHERE id LIKE 'C-D%'").fetchall()
        self.assertTrue(any(r["status"] in ("needs_review", "active") for r in rows))
        self.assertTrue(rep["kept"] or rep["dropped"])

    def test_fetch_failure_logged(self):
        def boom(url):
            raise RuntimeError("网络不通")
        rep = daily.run(self.conn, sources=self._src(), fetch_fn=boom, llm=self._llm_high)
        self.assertEqual(rep["sources"][0]["status"], "failed")
        n = self.conn.execute("SELECT COUNT(*) FROM fetch_log").fetchone()[0]
        self.assertGreaterEqual(n, 1)

    def test_budget_stops_ingest(self):
        old = daily.MAX_CARDS_PER_DAY
        daily.MAX_CARDS_PER_DAY = 1
        try:
            rep = daily.run(self.conn, sources=self._src(),
                            fetch_fn=self._fetch, llm=self._llm_high)
            self.assertLessEqual(len(rep["kept"]), 1)
        finally:
            daily.MAX_CARDS_PER_DAY = old

    def test_status_shape(self):
        daily.run(self.conn, sources=self._src(), fetch_fn=self._fetch, llm=self._llm_high)
        st = daily.status(self.conn)
        self.assertIn("today", st)
        self.assertIn("budget", st)
        self.assertGreaterEqual(st["today"]["kept"], 1)

    def test_feed_text(self):
        out = daily.feed(self.conn, text="某省 2027 届选调生公告发布，报名截止 12 月 20 日",
                         title="选调生公告", llm=self._llm_high)
        self.assertEqual(out["status"], "kept")
        self.assertTrue(out["card_id"])

    def test_feed_duplicate(self):
        daily.feed(self.conn, text="同一条信息", title="重复测试", llm=self._llm_high)
        out = daily.feed(self.conn, text="同一条信息", title="重复测试", llm=self._llm_high)
        self.assertEqual(out["status"], "dup")

    def test_feed_requires_input(self):
        with self.assertRaises(ValueError):
            daily.feed(self.conn, llm=self._llm_high)


class SourceConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "src.sqlite3"
        conn = sqlite3.connect(self.db)
        conn.executescript((KB / "schema.sql").read_text(encoding="utf-8"))
        conn.commit(); conn.close()
        self.conn = daily.connect(self.db)

    def tearDown(self):
        self.conn.close(); self.tmp.cleanup()

    def test_builtin_seeded(self):
        rows = daily.list_sources(self.conn)
        self.assertGreaterEqual(len(rows), 3)
        self.assertTrue(all(r["builtin"] == 1 for r in rows))
        self.assertTrue(all(r["enabled"] == 1 for r in rows))

    def test_seed_is_idempotent(self):
        before = len(daily.list_sources(self.conn))
        daily.seed_sources(self.conn)
        self.assertEqual(len(daily.list_sources(self.conn)), before)

    def test_add_rss_source(self):
        sid = daily.add_source(self.conn, name="国考公告", url="https://example.com/rss.xml", kind="rss")
        self.assertTrue(sid.startswith("U-"))
        rows = {r["id"]: r for r in daily.list_sources(self.conn)}
        self.assertEqual(rows[sid]["name"], "国考公告")
        self.assertEqual(rows[sid]["builtin"], 0)

    def test_list_source_requires_rule(self):
        with self.assertRaises(ValueError):
            daily.add_source(self.conn, name="某列表页", url="https://example.com/list/", kind="list")

    def test_bad_url_rejected(self):
        with self.assertRaises(ValueError):
            daily.add_source(self.conn, name="坏链接", url="ftp://x", kind="rss")

    def test_disable_and_delete(self):
        sid = daily.add_source(self.conn, name="临时", url="https://example.com/a.xml")
        daily.set_source_enabled(self.conn, sid, False)
        enabled = [r["id"] for r in daily.list_sources(self.conn, enabled_only=True)]
        self.assertNotIn(sid, enabled)
        daily.delete_source(self.conn, sid)
        self.assertNotIn(sid, [r["id"] for r in daily.list_sources(self.conn)])

    def test_builtin_cannot_be_deleted(self):
        bid = daily.list_sources(self.conn)[0]["id"]
        with self.assertRaises(ValueError):
            daily.delete_source(self.conn, bid)

    def test_run_uses_enabled_sources_only(self):
        sid = daily.add_source(self.conn, name="停用的源", url="https://example.com/x.xml")
        daily.set_source_enabled(self.conn, sid, False)
        seen = []
        def fake_fetch(url):
            seen.append(url)
            return "<rss><item><title>就业见习补贴</title><link>https://e.com/1</link></item></rss>"
        daily.run(self.conn, fetch_fn=fake_fetch, llm=lambda s, u: '{"score": 10, "level": "E3", "claim": "x"}')
        self.assertNotIn("https://example.com/x.xml", seen)

    def test_test_source_reports_items(self):
        src = {"url": "https://e.com/rss", "kind": "rss", "link_re": "", "focus_kw": []}
        html = "<rss><item><title>某地招聘公告</title><link>https://e.com/1</link></item></rss>"
        out = daily.test_source(src, fetch_fn=lambda u: html)
        self.assertTrue(out["ok"])
        self.assertEqual(out["items"], 1)

    def test_test_source_handles_failure(self):
        src = {"url": "https://e.com/rss", "kind": "rss", "link_re": "", "focus_kw": []}
        def boom(u): raise RuntimeError("不通")
        out = daily.test_source(src, fetch_fn=boom)
        self.assertFalse(out["ok"])
        self.assertIn("不通", out["error"])

    def test_prompt_hash_recorded(self):
        src = [{"id": "T", "name": "t", "tier": "T1", "level": "E1", "kind": "list",
                "url": "https://e.com/list/", "link_re": r'href="(t\d+\.html)"'}]
        html = '<a href="t1.html">毕业生就业见习补贴上调</a>'
        daily.run(self.conn, sources=src, fetch_fn=lambda u: html,
                  llm=lambda s, u: '{"score": 80, "level": "E1", "claim": "补贴上调"}')
        row = self.conn.execute("SELECT prompt_hash FROM daily_items LIMIT 1").fetchone()
        self.assertEqual(row["prompt_hash"], daily.PROMPT_HASH)

    def test_similar_titles_are_clustered(self):
        src = [{"id": "T", "name": "t", "tier": "T1", "level": "E1", "kind": "list",
                "url": "https://e.com/list/", "link_re": r'href="(t\d+\.html)"'}]
        html = ('<a href="t1.html">2027届高校毕业生规模预计1299万人</a>'
                '<a href="t2.html">2027届高校毕业生规模预计达1299万人</a>')
        rep = daily.run(self.conn, sources=src, fetch_fn=lambda u: html,
                        llm=lambda s, u: '{"score": 80, "level": "E2", "claim": "1299万人"}')
        self.assertEqual(len(rep["kept"]), 1)  # 第二条并入同簇，不重复入库


class PendingReviewTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "p.sqlite3"
        conn = sqlite3.connect(self.db)
        conn.executescript((KB / "schema.sql").read_text(encoding="utf-8"))
        conn.commit(); conn.close()
        self.conn = daily.connect(self.db)

    def tearDown(self):
        self.conn.close(); self.tmp.cleanup()

    def _insert(self, fp, score1, score2, status, claim="测试事实"):
        avg = (score1 + score2) // 2
        self.conn.execute(
            """INSERT INTO daily_items(fp,url,title,source_id,published,score1,score2,score_avg,
               disagree,cluster,status,claim,level,created_at,prompt_hash)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (fp, "https://e.com/1", "某条待核信息", "D-stats", "", score1, score2, avg,
             1 if abs(score1 - score2) >= 20 else 0, "c1", status, claim, "E2",
             daily._now(), daily.PROMPT_HASH))
        self.conn.commit()

    def test_pending_list_shows_disagreements(self):
        self._insert("a", 70, 40, "pending")
        self._insert("b", 10, 12, "dropped")   # 太差，不该出现
        items = daily.pending_items(self.conn)
        fps = [i["fp"] for i in items]
        self.assertIn("a", fps)
        self.assertNotIn("b", fps)

    def test_keep_writes_card(self):
        self._insert("a", 70, 40, "pending")
        out = daily.resolve_pending(self.conn, "a", True)
        self.assertEqual(out["status"], "kept")
        n = self.conn.execute("SELECT COUNT(*) FROM knowledge_cards WHERE id LIKE 'C-D%'").fetchone()[0]
        self.assertEqual(n, 1)

    def test_drop_marks_ignored(self):
        self._insert("b", 70, 40, "pending")
        out = daily.resolve_pending(self.conn, "b", False)
        self.assertEqual(out["status"], "ignored")
        row = self.conn.execute("SELECT status FROM daily_items WHERE fp='b'").fetchone()
        self.assertEqual(row["status"], "ignored")

    def test_unknown_item_raises(self):
        with self.assertRaises(ValueError):
            daily.resolve_pending(self.conn, "nope", True)

    def test_kept_item_reported(self):
        self._insert("c", 88, 90, "kept")
        out = daily.resolve_pending(self.conn, "c", True)
        self.assertEqual(out["status"], "kept")
        self.assertIn("已经入库", out.get("note", ""))


class SafeURLTest(unittest.TestCase):
    def test_public_ok(self):
        import safeurl
        self.assertEqual(safeurl.check("https://www.stats.gov.cn/sj/zxfb/"),
                         "https://www.stats.gov.cn/sj/zxfb/")

    def test_file_scheme_rejected(self):
        import safeurl
        for u in ("file:///etc/passwd", "ftp://a.com/x", "gopher://x/"):
            with self.assertRaises(safeurl.UnsafeURL):
                safeurl.check(u)

    def test_loopback_and_private_rejected(self):
        import safeurl
        for u in ("http://127.0.0.1:8089/", "http://localhost/", "http://172.18.0.1/",
                  "http://192.168.1.1/", "http://10.0.0.1/", "http://[::1]/"):
            with self.assertRaises(safeurl.UnsafeURL):
                safeurl.check(u)

    def test_link_local_rejected(self):
        import safeurl
        with self.assertRaises(safeurl.UnsafeURL):
            safeurl.check("http://169.254.169.254/latest/meta-data/")

    def test_blocked_port(self):
        import safeurl
        with self.assertRaises(safeurl.UnsafeURL):
            safeurl.check("http://example.com:6379/")

    def test_fetch_refuses_local_file(self):
        with self.assertRaises(Exception):
            daily.fetch("file:///etc/passwd")

    def test_fetch_refuses_internal(self):
        with self.assertRaises(Exception):
            daily.fetch("http://127.0.0.1:8089/health")
