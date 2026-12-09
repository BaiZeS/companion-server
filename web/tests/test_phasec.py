#!/usr/bin/env python3
"""阶段 C 新增能力的测试：任务簿、本地检索、画像补全、记忆链路防御。

单独一个文件，避免和原有的 wiki/chat 测试混在一起——
它们测的是"同一句话该说什么"，这里测的是"不同处境该做什么"。
"""
from __future__ import annotations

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
import retrieval  # noqa: E402
import taskbook  # noqa: E402
import wiki  # noqa: E402
from memory import store  # noqa: E402


class MemoryResilienceTest(unittest.TestCase):
    """回归：脏数据不能让整条记忆链路死掉。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = wiki.WIKI_DIR
        wiki.WIKI_DIR = Path(self.tmp.name) / "wiki"
        self.conn = store.init_db(Path(self.tmp.name) / "mem.sqlite3")
        store.create_user(self.conn, "U2")

    def tearDown(self):
        wiki.WIKI_DIR = self.old
        wiki.set_user(None)
        self.conn.close()
        self.tmp.cleanup()

    def test_dirty_chars_does_not_break_wiki_sync(self):
        store.log_behavior(self.conn, "U2", "write", "手写了一条", chars="abc")
        wiki.set_user("U2")
        pages = wiki.sync_user(self.conn, "U2")
        self.assertIn("行为/行为总览.md", pages)
        self.assertIn("行为总览", wiki.read_page("行为/行为总览.md"))

    def test_dirty_chars_average_is_numeric(self):
        store.log_behavior(self.conn, "U2", "write", "a", chars="12")
        store.log_behavior(self.conn, "U2", "write", "b", chars="oops")
        text = wiki.render_behavior_overview(self.conn, "U2")
        self.assertIn("平均 6 字", text)


class WeekPlanTest(unittest.TestCase):
    """周计划：标题不能重复（会撞 UNIQUE 约束），考公那条不能被截掉。"""

    def _conn(self, pairs):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.execute("CREATE TABLE constraints(user_id TEXT, key TEXT, value TEXT,"
                     " PRIMARY KEY(user_id, key))")
        for k, v in pairs.items():
            conn.execute("INSERT INTO constraints VALUES('U',?,?)", (k, v))
        return conn

    def test_no_duplicate_titles_for_job_focus_without_offers(self):
        import week
        items = week.build_items(self._conn({
            "week_focus": "继续找工作", "offers": "0 个", "exam_track": "认真备考"}), "U")
        titles = [i["title"] for i in items]
        self.assertEqual(len(titles), len(set(titles)), titles)
        self.assertLessEqual(len(titles), 3)

    def test_exam_item_is_not_truncated(self):
        import week
        items = week.build_items(self._conn({
            "week_focus": "", "offers": "未填", "exam_track": "认真备考"}), "U")
        self.assertTrue(
            any(("硬条件" in i["title"]) or ("真题" in i["title"]) or ("考试" in i["title"])
                for i in items), items)

    def test_copy_never_leaks_placeholder(self):
        import today
        import week
        conn = self._conn({"offers": "未填", "economic_buffer_months": "未填",
                           "exam_track": "未填", "fresh_grad": "未填"})
        for item in today.candidates(conn, "U") + week.build_items(conn, "U"):
            self.assertNotIn("未填", item["why"] + item["title"])


class ControlledUpdateTest(unittest.TestCase):
    def test_intake_options_are_writable(self):
        # 建档时能选的，写回时必须认；曾经因 "／" 被当成含糊值而拒绝。
        for key, value in [
            ("education", "本科（双一流 / 985 / 211）"),
            ("family_dependency", "家里需要长期负担（医疗、房贷等）"),
            ("status", "自由职业 / 灵活就业"),
        ]:
            self.assertTrue(chat.is_safe_update(key, value), (key, value))

    def test_ambiguous_still_rejected(self):
        self.assertFalse(chat.is_safe_update("offers", "待定"))
        self.assertFalse(chat.is_safe_update("education", "本科/专科"))


class TaskbookTest(unittest.TestCase):
    """任务必须随处境变化：这是"个性化"唯一可测的定义。"""

    def _facts(self, **kw):
        return taskbook.Facts(**kw)

    def test_offer_changes_today_task(self):
        no_offer = taskbook.compose(self._facts(offers="0 个"), 4)
        two = taskbook.compose(self._facts(offers="2 个"), 4)
        self.assertNotEqual(no_offer[0]["id"], two[0]["id"])
        self.assertIn("对照表", two[0]["title"])

    def test_tight_money_adds_bridge_income(self):
        tight = [i["id"] for i in taskbook.compose(self._facts(buffer="不到 1 个月"), 6)]
        loose = [i["id"] for i in taskbook.compose(self._facts(buffer="6 个月以上"), 6)]
        self.assertIn("t_bridge", tight)
        self.assertNotIn("t_bridge", loose)

    def test_major_changes_wording_not_just_number(self):
        known = taskbook.compose(self._facts(offers="0 个", major="汉语言文学"), 6)
        unknown = taskbook.compose(self._facts(offers="0 个", major="未填"), 6)
        apply_known = next(i for i in known if i["id"] == "t_apply")
        apply_unknown = next(i for i in unknown if i["id"] == "t_apply")
        self.assertIn("专业对口", apply_known["title"])
        self.assertNotIn("专业对口", apply_unknown["title"])

    def test_dimensions_are_not_inert(self):
        # 曾经 6 个约束键对输出零影响；现在每一项都必须改变结果
        base = dict(offers="0 个", buffer="3–6 个月", exam="不考虑", fresh="已非应届",
                    status="已毕业，尚未就业", major="未填", city_lock="没有限制",
                    family="不需要出钱", focus="")
        sig = lambda **kw: tuple(i["id"] for i in taskbook.compose(taskbook.Facts(**{**base, **kw}), 6))
        start = sig()
        for key, value in [("status", "在职，想看机会"), ("city_lock", "只接受老家"),
                           ("family", "需要我每月补贴家里"), ("fresh", "半年内到期"),
                           ("buffer", "不到 1 个月"), ("major", "汉语言文学")]:
            self.assertNotEqual(sig(**{key: value}), start, f"{key} 没有改变输出")

    def test_always_returns_four_distinct(self):
        out = taskbook.compose(self._facts(), 4)
        self.assertEqual(len(out), 4)
        self.assertEqual(len({i["title"] for i in out}), 4)

    def test_no_placeholder_leaks(self):
        for facts in [self._facts(), self._facts(offers="未填", buffer="未填"),
                      self._facts(offers="1 个", buffer="6 个月以上", exam="认真备考")]:
            for item in taskbook.compose(facts, 6):
                self.assertNotIn("未填", item["title"] + item["why"])
                self.assertNotIn("None", item["title"] + item["why"])


class FollowupDimensionTest(unittest.TestCase):
    """追问的答案要落到画像上，而不是造一条没人读的约束。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = store.init_db(Path(self.tmp.name) / "f.sqlite3")
        store.create_user(self.conn, "U3")
        import followup
        self.fu = followup
        self.fu.ensure_table(self.conn)

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_band_mapping(self):
        self.assertEqual(self.fu.dimension_band("speed", "我一般当天就定了"), (0.65, 0.85))
        self.assertEqual(self.fu.dimension_band("regret", "我更怕错过机会"), (0.60, 0.85))
        self.assertIsNone(self.fu.dimension_band("speed", "说不好"))

    def test_answer_writes_dimension_not_constraint(self):
        self.conn.execute(
            "INSERT INTO followups(user_id,topic,question,status,asked_at,missed)"
            " VALUES(?,?,?,'asked',datetime('now'),0)",
            ("U3", "speed", "你平时做这种决定，是当天就能定，还是会拖上一阵？"))
        self.conn.commit()
        out = self.fu.answer(store, self.conn, "U3", "我一般当天就定了")
        self.assertIsNotNone(out)
        self.assertEqual(out["saved_as"], "dimension")
        row = self.conn.execute(
            "SELECT low,high FROM profile_dims WHERE user_id='U3' AND dimension='style'").fetchone()
        self.assertIsNotNone(row)
        self.assertGreaterEqual(row["low"], 0.6)
        junk = self.conn.execute(
            "SELECT COUNT(*) FROM constraints WHERE user_id='U3' AND key='speed'").fetchone()[0]
        self.assertEqual(junk, 0)


class RetrievalTest(unittest.TestCase):
    """本地检索：替代 sag 子进程后的正确性与一致性。"""

    def test_wiki_phrase_search(self):
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        (root / "a.md").write_text("# 约束图\n\n- 现金缓冲：3 个月\n- 地域限制：只考虑本省\n",
                                   encoding="utf-8")
        hits = retrieval.WikiIndex().search(root, "现金缓冲", 3)
        self.assertTrue(hits)
        self.assertIn("现金缓冲", hits[0]["text"])
        tmp.cleanup()

    def test_wiki_index_follows_file_change(self):
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        (root / "a.md").write_text("# 标题\n\n旧内容\n", encoding="utf-8")
        idx = retrieval.WikiIndex()
        self.assertEqual(idx.search(root, "旧内容", 3)[0]["text"].strip(), "旧内容")
        (root / "a.md").write_text("# 标题\n\n新内容\n", encoding="utf-8")
        self.assertTrue(idx.search(root, "新内容", 3))
        self.assertFalse(idx.search(root, "旧内容", 3))
        tmp.cleanup()

    def _cards(self, rows):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.execute("CREATE TABLE knowledge_cards(id TEXT, claim TEXT, card_type TEXT,"
                     " evidence_level TEXT, valid_from TEXT)")
        conn.executemany("INSERT INTO knowledge_cards VALUES(?,?,?,?,?)", rows)
        conn.commit()
        return conn

    def test_card_retrieval_hits_relevant_card(self):
        conn = self._cards([
            ("C1", "劳动合同期限三年以上的，试用期不得超过六个月", "约定卡", "E1", "2026-01-01"),
            ("C2", "2025年城镇调查失业率为5.2%", "事实卡", "E1", "2026-01-01"),
        ])
        hits = retrieval.search_cards_scored(conn, "试用期六个月正常吗", 3)
        self.assertTrue(hits)
        self.assertEqual(hits[0]["id"], "C1")

    def test_card_retrieval_rejects_smalltalk(self):
        conn = self._cards([("C1", "试用期不得超过六个月", "约定卡", "E1", "2026-01-01")])
        self.assertFalse(retrieval.search_cards_scored(conn, "今天天气不错", 3))


class HardeningTest(unittest.TestCase):
    """本次全量审查修掉的问题，逐条守住。"""

    def test_clamp_rejects_negative_and_junk(self):
        import app as app_mod
        self.assertEqual(app_mod._clamp("abc", 200, 1, 1000), 200)
        self.assertEqual(app_mod._clamp("-1", 200, 1, 1000), 1)
        self.assertEqual(app_mod._clamp("99999999", 200, 1, 1000), 1000)
        self.assertEqual(app_mod._clamp("", 5, 1, 50), 5)
        self.assertEqual(app_mod._clamp(None, 5, 1, 50), 5)

    def test_safe_error_hides_sql_and_paths(self):
        import app as app_mod
        leak = Exception("CHECK constraint failed: sensitivity IN ('low','high')")
        self.assertNotIn("constraint", app_mod.safe_error(leak))
        no_such = Exception("no such table: users")
        self.assertNotIn("no such", app_mod.safe_error(no_such))
        self.assertEqual(app_mod.safe_error(ValueError("值不能为空")), "值不能为空")


if __name__ == "__main__":
    unittest.main(verbosity=2)
