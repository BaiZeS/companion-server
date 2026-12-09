#!/usr/bin/env python3
"""说话层的测试：不许出现内部结构，兜底要像人说话。"""
import sys
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WEB))

import voice  # noqa: E402


class SanitizeTest(unittest.TestCase):
    def test_drops_section_headings(self):
        text = "### 结论\n可以先投三类岗位。\n### 依据\n- [E2|2023-05-01] 校招已启动\n### 下一步\n- 投 5 个"
        out = voice.sanitize(text)
        self.assertNotIn("###", out)
        self.assertNotIn("[E2", out)
        self.assertIn("可以先投三类岗位", out)

    def test_drops_update_protocol_line(self):
        out = voice.sanitize("先投着。\n需要更新：offers=1")
        self.assertNotIn("需要更新", out)
        self.assertEqual(out, "先投着。")

    def test_replaces_jargon(self):
        out = voice.sanitize("证据不足，知识卡里没有这条。")
        self.assertNotIn("证据不足", out)
        self.assertNotIn("知识卡", out)
        self.assertIn("拿不准", out)

    def test_keeps_single_blank_line(self):
        out = voice.sanitize("第一段\n\n\n\n第二段")
        self.assertEqual(out, "第一段\n\n第二段")


class FallbackTest(unittest.TestCase):
    def test_decision_has_if_then_and_buffer(self):
        out = voice.fallback_text("decision", buffer="3")
        self.assertIn("如果", out)
        self.assertIn("3 个月", out)

    def test_fallback_is_short(self):
        for intent in ("decision", "emotion", "fact_update", "info_gap", "general"):
            self.assertLess(len(voice.fallback_text(intent)), 200, intent)

    def test_fallback_has_no_jargon(self):
        for intent in ("decision", "emotion", "fact_update", "info_gap", "general"):
            text = voice.fallback_text(intent)
            for word in ("证据不足", "知识卡", "###"):
                self.assertNotIn(word, text)


class PromptTest(unittest.TestCase):
    def test_prompt_forbids_internal_jargon(self):
        self.assertIn("证据不足", voice.SYSTEM_PROMPT)  # 作为禁止项出现
        self.assertIn("不要写小标题", voice.SYSTEM_PROMPT)
        self.assertIn("如果……就……", voice.SYSTEM_PROMPT)

    def test_prompt_keeps_persona_boundaries(self):
        for phrase in ("不主动评论", "不居高临下", "不承诺", "12356"):
            self.assertIn(phrase, voice.SYSTEM_PROMPT + voice.UPDATE_PROTOCOL)

    def test_update_protocol_lists_fields(self):
        self.assertIn("economic_buffer_months", voice.UPDATE_PROTOCOL)
        self.assertIn("需要更新", voice.UPDATE_PROTOCOL)


if __name__ == "__main__":
    unittest.main()
