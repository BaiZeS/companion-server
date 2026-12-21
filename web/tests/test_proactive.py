#!/usr/bin/env python3
"""承诺抽取：只认"时间 + 承诺动作"同时出现的句子。"""
import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import proactive  # noqa: E402


class ExtractTest(unittest.TestCase):
    def setUp(self):
        self.today = date(2026, 12, 9)  # 周三

    def test_weekday_promise(self):
        out = proactive.extract_commitments("行，周五我再问你。", self.today)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0][1], "2026-12-11")
        self.assertIn("问你", out[0][0])

    def test_tomorrow_promise(self):
        out = proactive.extract_commitments("那就明天下午对一下", self.today)
        self.assertEqual(out[0][1], "2026-12-10")

    def test_plain_chat_ignored(self):
        self.assertEqual(proactive.extract_commitments("我看看，不着急", self.today), [])

    def test_time_without_promise_ignored(self):
        self.assertEqual(proactive.extract_commitments("周五有个面试", self.today), [])

    def test_fuzzy_promise_defaults_tomorrow(self):
        out = proactive.extract_commitments("行，那回头聊", self.today)
        self.assertEqual(out[0][1], "2026-12-10")

    def test_fuzzy_without_promise_word(self):
        self.assertEqual(proactive.extract_commitments("回头见", self.today), [])

    def test_next_month(self):
        out = proactive.extract_commitments("下个月3号给你答复", self.today)
        self.assertEqual(out[0][1], "2027-01-03")


if __name__ == "__main__":
    unittest.main()
