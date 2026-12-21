import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parents[1]
ART = WEB.parent
sys.path.insert(0, str(WEB))
sys.path.insert(0, str(ART))

import chat  # noqa: E402
import wiki  # noqa: E402
from memory import store  # noqa: E402


class WikiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "wiki"
        self.old = wiki.WIKI_DIR
        wiki.WIKI_DIR = self.dir
        self.db = Path(self.tmp.name) / "mem.sqlite3"
        self.conn = store.init_db(self.db)
        store.create_user(self.conn, "U1")
        e = store.add_event(self.conn, "U1", "intake_status", "已毕业")
        store.set_constraint(self.conn, "U1", "economic_buffer_months", "3")
        store.set_constraint(self.conn, "U1", "city_lock", "希望回合肥")
        store.set_dimension(self.conn, "U1", "risk", 0.4, 0.6, [e])
        store.propose_memory(self.conn, "U1", "medium", "第一份工作", "接了合肥 offer", [e],
                             sensitivity="low", confidence="high")

    def tearDown(self):
        wiki.WIKI_DIR = self.old
        self.conn.close()
        self.tmp.cleanup()

    def test_sync_creates_pages_with_constraints(self):
        pages = wiki.sync_user(self.conn, "U1", focus="先接 offer 还是考公")
        self.assertIn("档案/约束图.md", pages)
        text = wiki.read_page("档案/约束图.md")
        self.assertIn("能撑几个月", text)
        self.assertIn("希望回合肥", text)
        self.assertIn("先接 offer 还是考公", wiki.read_page("README.md"))

    def test_history_kept_on_change(self):
        wiki.sync_user(self.conn, "U1")
        store.set_constraint(self.conn, "U1", "economic_buffer_months", "6")
        wiki.sync_user(self.conn, "U1")
        hist = wiki.history_of("档案/约束图.md")
        self.assertGreaterEqual(len(hist), 1)

    def test_search_uses_local_index(self):
        # 检索不再 spawn sag 子进程：同一份 markdown 由 FTS5 二元组索引命中
        wiki.sync_user(self.conn, "U1")
        res = wiki.search("合肥")
        self.assertIn(res["mode"], ("index", "local"))
        self.assertTrue(res["hits"])
        self.assertIn("合肥", res["hits"][0]["text"])

    def test_dialogue_appended(self):
        wiki.sync_user(self.conn, "U1")
        wiki.append_dialogue("2026-12-03", "10:00", "**我**：很焦虑\n\n**导师**：先写下来")
        wiki.append_dialogue("2026-12-03", "10:05", "**我**：好")
        text = wiki.read_page("对话/2026-12-03.md")
        self.assertIn("10:00", text)
        self.assertIn("10:05", text)

    def test_path_traversal_blocked(self):
        with self.assertRaises(ValueError):
            wiki.write_page("../evil.md", "x")
        self.assertIsNone(wiki.read_page("../evil.md"))


class BehaviorWikiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "wiki"
        self.old = wiki.WIKI_DIR
        wiki.WIKI_DIR = self.dir
        self.conn = store.init_db(Path(self.tmp.name) / "b.sqlite3")
        store.create_user(self.conn, "U1")

    def tearDown(self):
        wiki.WIKI_DIR = self.old
        self.conn.close()
        self.tmp.cleanup()

    def test_behavior_recorded_and_rendered(self):
        store.log_behavior(self.conn, "U1", "pick", "学历：本科（普通院校）")
        store.log_behavior(self.conn, "U1", "write", "就业状态：在读，明年六月毕业", chars=9)
        store.log_behavior(self.conn, "U1", "entry_delete", "现金缓冲：3-6 个月")
        pages = wiki.sync_user(self.conn, "U1")
        self.assertIn("行为/行为总览.md", pages)
        month = next(k for k in pages if k.startswith("行为/") and k != "行为/行为总览.md")
        text = wiki.read_page(month)
        self.assertIn("选了选项", text)
        self.assertIn("自己写", text)
        self.assertIn("9 字", text)
        overview = wiki.read_page("行为/行为总览.md")
        self.assertIn("累计事件：**3**", overview)
        self.assertIn("删档案：**1**", overview)

    def test_toggle_off_stops_recording(self):
        self.assertIsNotNone(store.log_behavior(self.conn, "U1", "pick", "x"))
        store.set_setting(self.conn, "U1", "behavior_log", "off")
        self.assertIsNone(store.log_behavior(self.conn, "U1", "pick", "y"))
        self.assertEqual(len(store.list_behavior(self.conn, "U1")), 1)
        store.set_setting(self.conn, "U1", "behavior_log", "on")
        self.assertIsNotNone(store.log_behavior(self.conn, "U1", "pick", "z"))

    def test_default_is_on(self):
        self.assertEqual(store.get_setting(self.conn, "U1", "behavior_log", "on"), "on")
        self.assertIsNotNone(store.log_behavior(self.conn, "U1", "skip", "地域"))

    def test_clear_behavior(self):
        store.log_behavior(self.conn, "U1", "pick", "a")
        store.log_behavior(self.conn, "U1", "pick", "b")
        self.assertEqual(store.clear_behavior(self.conn, "U1"), 2)
        self.assertEqual(store.list_behavior(self.conn, "U1"), [])

    def test_behavior_page_searchable(self):
        store.log_behavior(self.conn, "U1", "revise", "现金缓冲：6 个月 → 3 个月")
        wiki.sync_user(self.conn, "U1")
        res = wiki.search("现金缓冲")
        self.assertTrue(res["hits"])
        self.assertIn("现金缓冲", res["hits"][0]["text"])


class ChatTest(unittest.TestCase):
    def test_no_model_reports_unavailable(self):
        out = chat.respond("我很焦虑，不敢投", constraints=[{"key": "economic_buffer_months", "value": "3"}],
                           cards=[], memories=[], history=[])
        self.assertEqual(out["mode"], "unavailable")
        self.assertIn("断了", out["reply"])
        self.assertNotIn("###", out["reply"])

    def test_no_internal_jargon_in_reply(self):
        out = chat.respond("这个行业怎么样", constraints=[], cards=[], memories=[], history=[])
        for word in ("证据不足", "知识卡", "入库", "建档", "[E"):
            self.assertNotIn(word, out["reply"])

    def test_kb_keywords_map(self):
        self.assertIn("简历", chat.kb_keywords("我投了 20 份简历没人回"))
        self.assertIn("国考", chat.kb_keywords("要不要考公务员"))
        self.assertTrue(chat.kb_keywords("火星殖民"))

    def test_updates_extracted(self):
        ups = chat._extract_updates("结论\n\n需要更新：economic_buffer_months=6\n下一步")
        self.assertEqual(ups[0]["key"], "economic_buffer_months")
        self.assertEqual(ups[0]["value"], "6")

    def test_field_name_values_rejected(self):
        self.assertFalse(chat.is_safe_update("major", "专业"))
        self.assertFalse(chat.is_safe_update("status", "状态"))
        self.assertFalse(chat.is_safe_update("exam_track", "考公"))
        self.assertTrue(chat.is_safe_update("major", "汉语言文学"))

    def test_safe_update_filter(self):
        self.assertTrue(chat.is_safe_update("economic_buffer_months", "6"))
        self.assertFalse(chat.is_safe_update("economic_buffer_months", "6 或 7"))
        self.assertFalse(chat.is_safe_update("random_key", "3"))
        self.assertFalse(chat.is_safe_update("city_lock", "已报名/未报名"))
        self.assertFalse(chat.is_safe_update("city_lock", ""))

    def test_model_not_configured_says_unavailable(self):
        old = (chat.LLM_BASE_URL, chat.LLM_MODEL)
        chat.LLM_BASE_URL, chat.LLM_MODEL = "", ""
        try:
            self.assertFalse(chat.model_configured())
            out = chat.respond("x", constraints=[], cards=[], memories=[], history=[])
            self.assertEqual(out["mode"], "unavailable")
            self.assertIn("断了", out["reply"])
        finally:
            chat.LLM_BASE_URL, chat.LLM_MODEL = old


class FollowupTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = store.init_db(Path(self.tmp.name) / "f.sqlite3")
        store.create_user(self.conn, "U1")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_no_question_on_emotion(self):
        import followup
        self.assertIsNone(followup.ask(self.conn, "U1", "我最近特别崩溃，撑不住了"))

    def test_no_question_on_refusal(self):
        import followup
        self.assertIsNone(followup.ask(self.conn, "U1", "这个我不想说，别问"))

    def test_asks_core_gap_first(self):
        import followup
        # 什么都没有时，第一个该问 offer（权重最高）
        q = followup.ask(self.conn, "U1", "我投了二十份简历都没回音")
        self.assertIsNotNone(q)
        self.assertEqual(q["topic"], "offers")

    def test_does_not_stack(self):
        import followup
        q1 = followup.ask(self.conn, "U1", "我投了二十份简历都没回音")
        self.assertIsNotNone(q1)
        q2 = followup.ask(self.conn, "U1", "今天又投了三家")
        self.assertIsNone(q2)

    def test_answer_lands_in_constraint(self):
        import followup
        q = followup.ask(self.conn, "U1", "我投了二十份简历都没回音")
        self.assertIsNotNone(q)
        got = followup.answer(store, self.conn, "U1", "手上一个 offer 都没有")
        self.assertEqual(got["topic"], "offers")
        val = self.conn.execute(
            "SELECT value FROM constraints WHERE user_id='U1' AND key='offers'").fetchone()[0]
        self.assertEqual(val, "0 个")

    def test_not_asked_again_within_days(self):
        import followup
        followup.ask(self.conn, "U1", "我投了二十份简历都没回音")
        followup.answer(store, self.conn, "U1", "没有 offer")
        # 已答过 offer，下一轮应该问 exam，而不是重复 offer
        q = followup.ask(self.conn, "U1", "最近还在想要不要考公")
        self.assertIsNotNone(q)
        self.assertNotEqual(q["topic"], "offers")

    def test_anchor_in_question(self):
        import followup
        q = followup.ask(self.conn, "U1", "我面试总是过不了")
        self.assertIsNotNone(q)
        self.assertTrue(q["question"])

    def test_placeholder_constraint_counts_as_missing(self):
        import followup
        store.set_constraint(self.conn, "U1", "major", "专业")
        summary = followup.summarize(self.conn, "U1")
        ids = [t["id"] for t in followup._missing(self.conn, "U1", summary)]
        self.assertIn("major", ids)

    def test_stats(self):
        import followup
        followup.ask(self.conn, "U1", "我投了二十份简历都没回音")
        followup.answer(store, self.conn, "U1", "手上没有 offer，一个都没有")
        s = followup.stats(self.conn, "U1")
        self.assertEqual(s["asked"], 1)
        self.assertEqual(s["answered"], 1)


class ReviewTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = store.init_db(Path(self.tmp.name) / "r.sqlite3")
        store.create_user(self.conn, "U1")
        self.eid = store.add_event(self.conn, "U1", "intake_status", "已毕业")
        # 把建档日往前挪，制造到期
        self.conn.execute("UPDATE events SET occurred_at=date('now','-30 day') WHERE id=?",
                          (self.eid,))
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_schedule_created(self):
        import review
        rows = review.ensure_schedule(self.conn, "U1")
        kinds = [r["kind"] for r in rows]
        self.assertEqual(kinds, ["day7", "day28", "day90"])
        # 30 天前建档 → 7 天和 28 天都到期，90 天没到
        due = [r["kind"] for r in review.pending(self.conn, "U1")]
        self.assertIn("day7", due)
        self.assertIn("day28", due)
        self.assertNotIn("day90", due)

    def test_no_duplicate_schedule(self):
        import review
        review.ensure_schedule(self.conn, "U1")
        review.ensure_schedule(self.conn, "U1")
        n = self.conn.execute("SELECT COUNT(*) FROM reviews WHERE user_id='U1'").fetchone()[0]
        self.assertEqual(n, 3)

    def test_day7_replans_when_nothing_done(self):
        import review
        rows = review.ensure_schedule(self.conn, "U1")
        day7 = next(r for r in rows if r["kind"] == "day7")
        out = review.complete(store, self.conn, "U1", day7["id"],
                              {"did": "0", "block": "mood", "next": "money"})
        self.assertTrue(out["effects"]["replanned"])
        self.assertEqual(out["effects"]["focus"], "先解决现金流")
        # 闭环：下周第一件必须按新重心排
        import week
        week.ensure_week(self.conn, "U1")
        items = week.ensure_week(self.conn, "U1")
        self.assertIn("现金", items[0]["title"])
        mem = self.conn.execute(
            "SELECT content FROM memory_items WHERE user_id='U1' AND topic='本周卡点'").fetchone()
        self.assertEqual(mem["content"], "不想动")

    def test_day7_keeps_plan_when_done(self):
        import review
        rows = review.ensure_schedule(self.conn, "U1")
        day7 = next(r for r in rows if r["kind"] == "day7")
        out = review.complete(store, self.conn, "U1", day7["id"],
                              {"did": "3", "block": "none", "next": "job"})
        self.assertNotIn("replanned", out["effects"])

    def test_day28_calibrates_dimensions(self):
        import review
        store.set_dimension(self.conn, "U1", "risk", 0.3, 0.5, [self.eid])
        rows = review.ensure_schedule(self.conn, "U1")
        day28 = next(r for r in rows if r["kind"] == "day28")
        out = review.complete(store, self.conn, "U1", day28["id"],
                              {"change": "敢投了", "risk": "try", "speed": "faster"})
        self.assertIn("risk", out["effects"])
        lo, hi = self.conn.execute(
            "SELECT low,high FROM profile_dims WHERE user_id='U1' AND dimension='risk'").fetchone()
        self.assertGreater(lo, 0.5)  # 从 0.3-0.5 抬到 0.55-0.75

    def test_day90_reopens_directions(self):
        import review
        store.save_directions(self.conn, "U1", [{"name": "A"}, {"name": "B"}])
        store.set_direction_status(self.conn, "U1",
                                   store.list_directions(self.conn, "U1")[0]["id"], "kept")
        rows = review.ensure_schedule(self.conn, "U1")
        day90 = next(r for r in rows if r["kind"] == "day90")
        out = review.complete(store, self.conn, "U1", day90["id"],
                              {"keep": "第二条", "drop": "校招那条", "next": "三个月拿一个 offer"})
        self.assertTrue(out["effects"]["directions_reset"])
        self.assertTrue(all(d["status"] == "open" for d in store.list_directions(self.conn, "U1")))

    def test_cannot_complete_twice(self):
        import review
        rows = review.ensure_schedule(self.conn, "U1")
        day7 = next(r for r in rows if r["kind"] == "day7")
        review.complete(store, self.conn, "U1", day7["id"], {"did": "1"})
        with self.assertRaises(ValueError):
            review.complete(store, self.conn, "U1", day7["id"], {"did": "1"})

    def test_skip(self):
        import review
        rows = review.ensure_schedule(self.conn, "U1")
        day7 = next(r for r in rows if r["kind"] == "day7")
        review.skip(self.conn, "U1", day7["id"])
        self.assertNotIn("day7", [r["kind"] for r in review.pending(self.conn, "U1")])


class ResearchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = store.init_db(Path(self.tmp.name) / "r.sqlite3")
        store.create_user(self.conn, "U1")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def _kb(self):
        import sqlite3
        from pathlib import Path as P
        kb = P(__file__).resolve().parents[2] / "kb" / "data" / "kb.sqlite3"
        c = sqlite3.connect(f"file:{kb}?mode=ro", uri=True)
        c.row_factory = sqlite3.Row
        return c

    def test_themes_have_cards(self):
        import research
        kb = self._kb()
        try:
            d = research.build(kb, [], {})
        finally:
            kb.close()
        self.assertTrue(d["themes"])
        for t in d["themes"]:
            self.assertTrue(t["cards"], t["id"])
            for c in t["cards"]:
                self.assertTrue(c["claim"])
                self.assertIn(c["evidence_level"], ("E1", "E2", "E3", "E4"))

    def test_coverage_counts(self):
        import research
        kb = self._kb()
        try:
            d = research.build(kb, [], {})
        finally:
            kb.close()
        self.assertGreater(d["coverage"]["cards"], 100)
        self.assertGreater(d["coverage"]["sources"], 10)

    def test_exam_theme_only_exam_cards(self):
        import research
        kb = self._kb()
        try:
            d = research.build(kb, [], {})
        finally:
            kb.close()
        exam = next(t for t in d["themes"] if t["id"] == "exam")
        for c in exam["cards"]:
            self.assertTrue(any(k in c["claim"] for k in research.EXAM_KW), c["claim"][:40])

    def test_evidence_attached_to_directions(self):
        import research
        dirs = [{"name": "A", "status": "open", "evidence": [
            {"claim": "某条证据", "level": "E1", "valid_from": "2026-01-01"}]}]
        kb = self._kb()
        try:
            d = research.build(kb, dirs, {})
        finally:
            kb.close()
        self.assertEqual(d["evidence"][0]["name"], "A")
        self.assertEqual(d["evidence"][0]["evidence"][0]["level"], "E1")

    def test_no_expired_cards(self):
        import research
        kb = self._kb()
        try:
            d = research.build(kb, [], {})
            today = kb.execute("SELECT date('now')").fetchone()[0]
            for t in d["themes"]:
                for c in t["cards"]:
                    row = kb.execute(
                        "SELECT date(valid_from,'+'||half_life_days||' days') d FROM knowledge_cards WHERE id=?",
                        (c["id"],)).fetchone()
                    self.assertGreaterEqual(row["d"], today, c["id"])
        finally:
            kb.close()


class StyleTest(unittest.TestCase):
    def test_short_casual(self):
        import style
        p = style.analyze(["没有", "就投呗", "反正也没回音", "咋办啊"])
        self.assertEqual(p["brief"], "short")
        self.assertEqual(p["voice"], "casual")

    def test_long_formal(self):
        import style
        p = style.analyze([
            "因此我需要综合考虑家庭因素与地域限制，再进行下一步的决策安排。",
            "鉴于目前的现金流状况，我可能需要进行相关的调整以便应对。",
            "由于上面提到的原因，我希望能够得到一个明确的判断。",
        ])
        self.assertEqual(p["brief"], "long")
        self.assertEqual(p["voice"], "formal")

    def test_hint_mentions_brevity(self):
        import style
        p = style.analyze(["没有", "就投呗", "反正没回音", "咋办"])
        h = style.hint(p)
        self.assertIn("短", h)

    def test_empty_profile_no_hint(self):
        import style
        self.assertEqual(style.hint({}), "")

    def test_refresh_needs_enough_turns(self):
        tmp = tempfile.TemporaryDirectory()
        conn = store.init_db(Path(tmp.name) / "s.sqlite3")
        store.create_user(conn, "U1")
        import style
        store.add_turn(conn, "U1", "user", "在吗")
        self.assertEqual(style.refresh(conn, "U1"), {})
        conn.close(); tmp.cleanup()

    def test_refresh_saves_profile(self):
        tmp = tempfile.TemporaryDirectory()
        conn = store.init_db(Path(tmp.name) / "s2.sqlite3")
        store.create_user(conn, "U1")
        import style
        for t in ["没有", "就投呗", "反正也没回音", "咋办啊", "嗯", "行吧", "再看看", "投着呗"]:
            store.add_turn(conn, "U1", "user", t)
        p = style.refresh(conn, "U1")
        self.assertEqual(p["brief"], "short")
        self.assertTrue(style.load(conn, "U1"))
        conn.close(); tmp.cleanup()


class AuthTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = store.init_db(Path(self.tmp.name) / "a.sqlite3")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_hash_and_verify(self):
        import auth
        h = auth.hash_password("hello12345")
        self.assertTrue(h.startswith("pbkdf2$"))
        self.assertTrue(auth.verify_password("hello12345", h))
        self.assertFalse(auth.verify_password("wrong", h))

    def test_hash_is_salted(self):
        import auth
        self.assertNotEqual(auth.hash_password("same12345"), auth.hash_password("same12345"))

    def test_register_and_login(self):
        import auth
        out = auth.register(store, self.conn, "xiaolin", "abc12345")
        self.assertEqual(out["user_id"], "xiaolin")
        self.assertTrue(out["token"])
        got = auth.login(self.conn, "xiaolin", "abc12345")
        self.assertEqual(got["token"], out["token"])

    def test_wrong_password_rejected(self):
        import auth
        auth.register(store, self.conn, "xiaozhou", "abc12345")
        with self.assertRaises(PermissionError):
            auth.login(self.conn, "xiaozhou", "abc123456")

    def test_duplicate_username(self):
        import auth
        auth.register(store, self.conn, "dup", "abc12345")
        with self.assertRaises(ValueError):
            auth.register(store, self.conn, "dup", "other12345")

    def test_weak_password_rejected(self):
        import auth
        for pw in ("123", "12345678"):
            with self.assertRaises(ValueError):
                auth.register(store, self.conn, "weak" + pw, pw)

    def test_bad_username(self):
        import auth
        with self.assertRaises(ValueError):
            auth.register(store, self.conn, "a", "abc12345")

    def test_lockout_after_five_fails(self):
        import auth
        auth.register(store, self.conn, "lockme", "abc12345")
        for _ in range(5):
            with self.assertRaises(PermissionError):
                auth.login(self.conn, "lockme", "wrongpass1")
        with self.assertRaises(PermissionError):
            auth.login(self.conn, "lockme", "abc12345")  # 锁了，密码对也不行
        auth._clear(self.conn, "user", "lockme")

    def test_lock_survives_new_connection(self):
        """失败计数落库：换一个连接也还在，相当于重启不清零。"""
        import auth
        auth.register(store, self.conn, "persist", "abc12345")
        for _ in range(5):
            with self.assertRaises(PermissionError):
                auth.login(self.conn, "persist", "wrongpass1")
        conn2 = store.init_db(Path(self.tmp.name) / "a.sqlite3")
        try:
            with self.assertRaises(PermissionError):
                auth.login(conn2, "persist", "abc12345")
        finally:
            conn2.close()

    def test_ip_lock(self):
        import auth
        auth.register(store, self.conn, "ipuser", "abc12345")
        for _ in range(auth.IP_FAIL_LIMIT):
            auth.record_fail(self.conn, "", "1.2.3.4")
        self.assertTrue(auth.locked(self.conn, "", "1.2.3.4"))

    def test_success_clears_failures(self):
        import auth
        auth.register(store, self.conn, "clearer", "abc12345")
        auth.record_fail(self.conn, "clearer", "9.9.9.9")
        auth.login(self.conn, "clearer", "abc12345")
        self.assertFalse(auth.locked(self.conn, "clearer", ""))

    def test_change_password(self):
        import auth
        auth.register(store, self.conn, "chg", "abc12345")
        auth.change_password(self.conn, "chg", "abc12345", "newpass12345")
        auth.login(self.conn, "chg", "newpass12345")
        with self.assertRaises(PermissionError):
            auth.login(self.conn, "chg", "abc12345")


class NotifyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = store.init_db(Path(self.tmp.name) / "n.sqlite3")
        store.create_user(self.conn, "U1")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_due_review_is_top_reminder(self):
        import notify, review
        eid = store.add_event(self.conn, "U1", "intake_status", "已毕业")
        self.conn.execute("UPDATE events SET occurred_at=date('now','-30 day') WHERE id=?", (eid,))
        self.conn.commit()
        review.ensure_schedule(self.conn, "U1")
        items = notify.due_reminders(self.conn, "U1")
        self.assertTrue(items)
        self.assertTrue(items[0]["kind"].startswith("review_"))

    def test_open_task_reminder(self):
        import notify, week
        week.ensure_week(self.conn, "U1")
        items = notify.due_reminders(self.conn, "U1")
        kinds = [i["kind"] for i in items]
        self.assertIn("task_open", kinds)

    def test_quiet_user_notice(self):
        import notify
        store.add_turn(self.conn, "U1", "user", "在吗")
        self.conn.execute("UPDATE chat_turns SET created_at=datetime('now','-5 day')")
        self.conn.commit()
        kinds = [i["kind"] for i in notify.due_reminders(self.conn, "U1")]
        self.assertIn("quiet", kinds)

    def test_push_without_webhook(self):
        import notify
        old = notify.WEBHOOK_URL
        notify.WEBHOOK_URL = ""
        try:
            r = notify.push(self.conn, "U1")
            self.assertFalse(r["pushed"])
            self.assertIn("未配置", r["reason"])
        finally:
            notify.WEBHOOK_URL = old

    def test_push_dedup_same_day(self):
        import notify
        old = (notify.WEBHOOK_URL, dict(notify._last_push))
        notify.WEBHOOK_URL = "http://127.0.0.1:9/none"
        notify._last_push.clear()
        try:
            r1 = notify.push(self.conn, "U1")   # 没有可提醒的
            self.assertFalse(r1["pushed"])
        finally:
            notify.WEBHOOK_URL, _ = old[0], None
            notify._last_push.clear()
            notify._last_push.update(old[1])


class WikiWritebackTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = store.init_db(Path(self.tmp.name) / "wb.sqlite3")
        store.create_user(self.conn, "U1")
        store.set_constraint(self.conn, "U1", "major", "中文")
        store.set_constraint(self.conn, "U1", "city_lock", "只考虑本省")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_parse_page(self):
        import wiki
        text = """# 约束图

- **专业**：汉语言文学
- **地域限制**：只考虑本省
- 不是这一行
"""
        got = wiki.parse_constraints(text)
        self.assertEqual(got["专业"], "汉语言文学")
        self.assertEqual(got["地域限制"], "只考虑本省")
        self.assertEqual(len(got), 2)

    def test_diff_detects_change(self):
        import wiki
        edited = {"专业": "汉语言文学", "地域限制": "只考虑本省"}
        diff = wiki.diff_constraints(self.conn, "U1", edited)
        self.assertEqual(len(diff["changes"]), 1)
        self.assertEqual(diff["changes"][0]["key"], "major")
        self.assertEqual(diff["changes"][0]["to"], "汉语言文学")

    def test_diff_no_change(self):
        import wiki
        diff = wiki.diff_constraints(self.conn, "U1", {"专业": "中文"})
        self.assertEqual(diff["changes"], [])

    def test_unknown_label_reported(self):
        import wiki
        diff = wiki.diff_constraints(self.conn, "U1", {"星座": "狮子座"})
        self.assertEqual(diff["changes"], [])
        self.assertIn("星座", diff["unknown"])

    def test_apply_writes_constraint(self):
        import wiki
        eid = store.add_event(self.conn, "U1", "wiki_writeback", "x")
        wiki.apply_constraint_changes(store, self.conn, "U1",
                                      [{"key": "major", "to": "汉语言文学"}], eid)
        v = self.conn.execute(
            "SELECT value FROM constraints WHERE user_id='U1' AND key='major'").fetchone()[0]
        self.assertEqual(v, "汉语言文学")


class QuotaTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = store.init_db(Path(self.tmp.name) / "q.sqlite3")
        store.create_user(self.conn, "U1")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_starts_full(self):
        import quota
        self.assertTrue(quota.allowed(self.conn, "U1", "llm"))
        self.assertEqual(quota.used(self.conn, "U1", "llm"), 0)

    def test_consume_and_exhaust(self):
        import quota
        quota.LIMITS["llm"] = 2
        try:
            self.assertEqual(quota.consume(self.conn, "U1", "llm"), 1)
            self.assertEqual(quota.consume(self.conn, "U1", "llm"), 2)
            self.assertFalse(quota.allowed(self.conn, "U1", "llm"))
            self.assertEqual(quota.remaining(self.conn, "U1", "llm"), 0)
        finally:
            quota.LIMITS["llm"] = quota.DAILY_LLM

    def test_snapshot_shape(self):
        import quota
        snap = quota.snapshot(self.conn, "U1")
        self.assertIn("llm", snap)
        self.assertIn("decision", snap)
        self.assertEqual(snap["llm"]["used"], 0)

    def test_decision_blocked_without_budget(self):
        import decision
        old = (decision.DECISION_URL, decision.DECISION_KEY, decision.BUDGET)
        decision.DECISION_URL, decision.DECISION_KEY = "https://x/systemone", "k"
        decision.BUDGET = lambda: False
        try:
            self.assertIsNone(decision.decide("s", {"q1": {"text": "t", "criteria": {"a": "A"}}}))
        finally:
            decision.DECISION_URL, decision.DECISION_KEY, decision.BUDGET = old


class CrisisTest(unittest.TestCase):
    def test_hard_signals(self):
        import chat
        for t in ["我不想活了", "最近一直想自杀", "觉得一了百了算了", "有过割腕的念头"]:
            self.assertEqual(chat.detect_crisis(t), "hard", t)

    def test_soft_hyperbole(self):
        import chat
        self.assertEqual(chat.detect_crisis("考试考得我想死"), "soft")
        self.assertEqual(chat.detect_crisis("真的撑不下去了"), "soft")

    def test_normal_not_flagged(self):
        import chat
        for t in ["今天投了十份简历", "这题很难", "", "累是累，还能撑"]:
            self.assertIsNone(chat.detect_crisis(t), t)

    def test_hard_reply_has_hotline_and_no_updates(self):
        import chat
        r = chat.crisis_reply("hard")
        self.assertIn("12356", r["reply"])
        self.assertTrue(r["crisis"])
        self.assertEqual(r["updates"], [])

    def test_soft_reply_is_gentle(self):
        import chat
        r = chat.crisis_reply("soft")
        self.assertIn("12356", r["reply"])
        self.assertNotIn("### ", r["reply"])  # 不用三段式，像人说话


class DecisionDraftTest(unittest.TestCase):
    def test_parse_sections(self):
        import chat
        text = "### 结论\n可以先投三类岗位。\n### 依据\n- [E2] 校招已启动\n### 下一步\n- 投 5 个"
        d = chat._parse_sections(text)
        self.assertIn("可以先投三类岗位", d["结论"])
        self.assertIn("校招已启动", d["依据"])
        self.assertIn("投 5 个", d["下一步"])

    def test_parse_missing_section(self):
        import chat
        d = chat._parse_sections("### 结论\n证据不足。")
        self.assertEqual(d["依据"], "")

    def test_decision_draft_without_model(self):
        import chat
        old = chat.LLM_API_KEY
        chat.LLM_API_KEY = ""
        try:
            self.assertIsNone(chat.decision_draft("q", cards=[], constraints=[]))
        finally:
            chat.LLM_API_KEY = old


class WeekFocusTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = store.init_db(Path(self.tmp.name) / "w.sqlite3")
        store.create_user(self.conn, "U1")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def _first_title(self):
        import week
        items = week.build_items(self.conn, "U1")
        return items[0]["title"]

    def test_default_first_item_is_apply(self):
        self.assertIn("投 5 个", self._first_title())

    def test_focus_money_changes_first_item(self):
        store.set_constraint(self.conn, "U1", "week_focus", "先解决现金流")
        self.assertIn("现金情况", self._first_title())

    def test_focus_rest_changes_first_item(self):
        store.set_constraint(self.conn, "U1", "week_focus", "先歇一歇")
        self.assertIn("不碰求职", self._first_title())

    def test_focus_exam_changes_first_item(self):
        store.set_constraint(self.conn, "U1", "week_focus", "备考")
        self.assertIn("考试时间表", self._first_title())

    def test_no_duplicate_money_item(self):
        store.set_constraint(self.conn, "U1", "week_focus", "先解决现金流")
        import week
        items = week.build_items(self.conn, "U1")
        money = [i for i in items if "现金" in i["title"] or "支出" in i["title"]]
        self.assertLessEqual(len(money), 2)


class DecisionTest(unittest.TestCase):
    def test_not_configured_returns_none(self):
        import decision
        old = (decision.DECISION_URL, decision.DECISION_KEY)
        decision.DECISION_URL, decision.DECISION_KEY = "", ""
        try:
            self.assertFalse(decision.configured())
            self.assertIsNone(decision.decide("x", {"q1": {"text": "t", "criteria": {"a": "A"}}}))
            self.assertIsNone(decision.is_answer("c", "q", "m"))
        finally:
            decision.DECISION_URL, decision.DECISION_KEY = old

    def test_endpoint_building(self):
        import decision
        old = decision.DECISION_URL
        try:
            decision.DECISION_URL = "https://x/v1"
            self.assertTrue(decision._endpoint().endswith("/v1/systemone"))
            decision.DECISION_URL = "https://x/v1/systemone"
            self.assertEqual(decision._endpoint(), "https://x/v1/systemone")
        finally:
            decision.DECISION_URL = old


class DirectionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = store.init_db(Path(self.tmp.name) / "d.sqlite3")
        store.create_user(self.conn, "U1")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_save_and_set_status(self):
        ids = store.save_directions(self.conn, "U1", [
            {"name": "A", "fit": "f", "first_step": "s", "window": "w", "cost": "c",
             "reversible": "可逆", "exit": "e", "evidence": [{"id": "C1"}]},
            {"name": "B", "evidence": []},
        ])
        self.assertEqual(len(ids), 2)
        dirs = store.list_directions(self.conn, "U1")
        self.assertEqual([d["name"] for d in dirs], ["A", "B"])
        self.assertEqual(dirs[0]["evidence"][0]["id"], "C1")
        store.set_direction_status(self.conn, "U1", ids[0], "kept", "先走这条")
        dirs = store.list_directions(self.conn, "U1")
        self.assertEqual(dirs[0]["status"], "kept")
        self.assertEqual(dirs[0]["note"], "先走这条")

    def test_bad_status_rejected(self):
        ids = store.save_directions(self.conn, "U1", [{"name": "A"}])
        with self.assertRaises(ValueError):
            store.set_direction_status(self.conn, "U1", ids[0], "maybe")

    def test_chat_turns_roundtrip(self):
        store.add_turn(self.conn, "U1", "user", "你好")
        store.add_turn(self.conn, "U1", "mentor", "结论", {"mode": "rules"})
        turns = store.list_turns(self.conn, "U1")
        self.assertEqual([t["role"] for t in turns], ["user", "mentor"])
        self.assertEqual(turns[1]["meta"]["mode"], "rules")


if __name__ == "__main__":
    unittest.main(verbosity=2)