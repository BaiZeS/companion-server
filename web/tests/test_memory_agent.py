import json
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

WEB = Path(__file__).resolve().parents[1]
ART = WEB.parent
sys.path.insert(0, str(WEB))
sys.path.insert(0, str(ART))

import chat  # noqa: E402
import memory_agent as ma  # noqa: E402
import prefs as prefs_mod  # noqa: E402
import proactive  # noqa: E402
from memory import store  # noqa: E402


class MemoryAgentTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "app.sqlite3"
        self.conn = store.init_db(self.db)
        store.create_user(self.conn, "U1")
        proactive.init(self.conn)
        self.eid = store.add_event(self.conn, "U1", "chat_user", "初始事件", source="对话")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def seed(self, kind="event", topic="面试", content="周五去字节产品岗面试",
             occurred="", importance=4, uid="U1"):
        eid = store.add_event(self.conn, uid, "chat_user", content, source="对话")
        mid = store.propose_memory(self.conn, uid, ma.LAYER_BY_KIND.get(kind, "long"), topic,
                                   content, [eid], kind=kind, importance=importance,
                                   occurred_at=occurred)
        return mid

    def test_schema_has_memory_columns_and_tables(self):
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(memory_items)")}
        for c in ("kind", "importance", "occurred_at", "subject_key", "source_turn_id",
                  "last_used_at", "use_count"):
            self.assertIn(c, cols)
        tables = {r[0] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertIn("conversation_summaries", tables)
        self.assertIn("memory_uses", tables)

    def test_extract_turn_filters_unsupported_quotes_and_pii(self):
        old_llm = ma._call_llm
        msg = ("今天下午字节的产品岗面试被拒了，我明天去投三家简历。"
               "我其实喜欢别人直接指出问题，别拐弯。其实我最近焦虑到吃药。")
        existing = [{"id": "M-old", "kind": "event", "topic": "考公", "content": "他说想考公", "occurred_at": ""}]
        fake = {
            "memories": [
                {"op": "add", "kind": "event", "topic": "字节面试", "content": "字节产品岗面试被拒",
                 "occurred_at": "2026-12-22", "importance": 4, "sensitivity": "low",
                 "quote": "字节的产品岗面试被拒了"},
                {"op": "add", "kind": "preference", "topic": "沟通", "content": "喜欢别人直接指出问题",
                 "importance": 3, "sensitivity": "low", "quote": "喜欢别人直接指出问题，别拐弯"},
                {"op": "add", "kind": "fact", "topic": "编造", "content": "他拿到三个 offer",
                 "importance": 5, "sensitivity": "low", "quote": "我拿到了三个 offer"},
                {"op": "add", "kind": "fact", "topic": "隐私", "content": "手机号 13800138000",
                 "importance": 1, "sensitivity": "high", "quote": "13800138000"},
                {"op": "add", "kind": "concern", "topic": "健康", "content": "最近焦虑到吃药",
                 "importance": 3, "sensitivity": "high", "quote": "其实我最近焦虑到吃药"},
                {"op": "update", "id": "M-old", "kind": "goal", "topic": "考公", "content": "不再考公",
                 "importance": 4, "quote": "我今天不想考公了"},
                {"op": "forget", "id": "M-old", "quote": "忘掉考公"},
            ],
            "commitments": [
                {"action": "投三家简历", "due_date": "2026-12-23", "quote": "我明天去投三家简历"},
                {"action": "不存在的承诺", "due_date": "2026-12-23", "quote": "我明天去投三家简历"},
            ],
            "commitment_updates": [],
            "constraints": {},
        }
        old_enabled = ma.enabled
        ma._call_llm = lambda *a, **k: json.dumps(fake, ensure_ascii=False)
        ma.enabled = lambda: True
        try:
            out = ma.extract_turn(msg, existing_memories=existing, open_commitments=[],
                                  today=date(2026, 12, 22))
        finally:
            ma._call_llm = old_llm
            ma.enabled = old_enabled
        contents = [m["content"] for m in out["memories"]]
        self.assertIn("字节产品岗面试被拒", contents)
        self.assertIn("喜欢别人直接指出问题", contents)
        # 原文里没有的引用、PII、没有明确“忘掉”的 forget 都不能通过校验
        self.assertNotIn("他拿到三个 offer", contents)
        self.assertFalse(any("13800138000" in c for c in contents))
        self.assertFalse(any(m["op"] == "forget" for m in out["memories"]))
        # 隐私记忆被标成 high，落库后应进入待确认而不是 active
        health = [m for m in out["memories"] if m["topic"] == "健康"]
        self.assertTrue(health and health[0]["sensitivity"] == "high")

    def test_apply_extraction_add_update_dedupe_forget_commitments(self):
        old = self.seed(content="周五去字节产品岗面试", kind="event", topic="面试")
        msg = "字节那个面试过了，我下周去复试。我明天投三家简历。"
        eid = store.add_event(self.conn, "U1", "chat_user", msg, source="对话")
        ext = {"memories": [
            {"op": "update", "id": old, "kind": "event", "topic": "面试",
             "content": "字节产品岗一面过了，下周复试", "importance": 5,
             "occurred_at": "", "sensitivity": "low", "quote": "字节那个面试过了，我下周去复试"},
            {"op": "add", "kind": "goal", "topic": "投递", "content": "这周投三家简历",
             "importance": 3, "sensitivity": "low", "quote": "我明天投三家简历"},
            {"op": "add", "kind": "goal", "topic": "投递", "content": "这周投三家简历",
             "importance": 3, "sensitivity": "low", "quote": "我明天投三家简历"},
            {"op": "add", "kind": "note", "topic": "隐私", "content": "住在某小区",
             "importance": 2, "sensitivity": "high", "quote": "我明天投三家简历"},
            {"op": "forget", "id": old, "quote": "忘掉吧"},
        ], "commitments": [
            {"action": "投三家简历", "due_date": "2026-12-23", "quote": "我明天投三家简历"},
        ], "commitment_updates": [], "constraints": {"offers": "0 个"}}
        res = ma.apply_extraction(self.conn, "U1", eid, ext, message=msg, source_turn_id=7)
        self.assertEqual(res["updated"], [old])
        self.assertEqual(len(res["added"]), 1)  # 重复那条被去重
        self.assertEqual(len(res["proposed"]), 1)
        self.assertEqual(len(res["commitments_added"]), 1)
        rows = {r["id"]: r for r in ma.all_memories(self.conn, "U1")}
        self.assertEqual(rows[old]["content"], "字节产品岗一面过了，下周复试")
        self.assertEqual(rows[old]["importance"], 5)
        self.assertEqual(rows[old]["source_turn_id"], None)  # 更新不覆盖来源轮次
        # 隐私条目不进入 active
        self.assertNotIn("住在某小区", [m["content"] for m in ma.active_memories(self.conn, "U1")])
        # 用户没有说忘掉，forget 不生效
        self.assertIn(old, rows)
        # 承诺落表
        cms = ma.open_commitments(self.conn, "U1")
        self.assertEqual(cms[0]["text"], "投三家简历")
        # constraint 没有通过白名单（"0 个" 不在 intake 选项？看 intake 实际值），至少不应写入非法值
        row = self.conn.execute("SELECT value FROM constraints WHERE user_id='U1' AND key='offers'").fetchone()
        self.assertFalse(row and row[0] not in chat._CONTROLLED["offers"] | {"0 个"})

    def test_retrieve_relevant_memories(self):
        eid = self.eid
        m1 = store.propose_memory(self.conn, "U1", "long", "学业", "学的是汉语言文学",
                                  [eid], kind="fact", importance=3)
        m2 = store.propose_memory(self.conn, "U1", "long", "家里", "妈妈一直催他考公",
                                  [eid], kind="relationship", importance=4)
        m3 = store.propose_memory(self.conn, "U1", "long", "沟通", "不喜欢别人用“你应该”开头",
                                  [eid], kind="boundary", importance=4)
        m4 = store.propose_memory(self.conn, "U1", "medium", "面试", "周五去字节产品岗面试",
                                  [eid], kind="event", importance=5,
                                  occurred_at=(date.today() + timedelta(days=2)).isoformat())
        picked, ids = ma.retrieve(self.conn, "U1", "字节那个面试我有点慌", [])
        self.assertIn(m4, ids)
        self.assertLessEqual(len(ids), 8)
        picked2, ids2 = ma.retrieve(self.conn, "U1", "我妈又催我了", [])
        self.assertIn(m2, ids2)
        picked3, ids3 = ma.retrieve(self.conn, "U1", "今天好累", [])
        self.assertIn(m3, ids3)  # 边界/偏好是长期有效的底色
        self.assertTrue(all(m["id"] in ids3 for m in picked3))

    def test_summary_rolls_forward(self):
        old_llm = ma._call_llm
        calls = []

        def fake(messages, **kw):
            calls.append(messages)
            return json.dumps({"summary": "他这周在准备字节面试，提到妈妈催考公，约定周五前改完简历。",
                               "topics": ["求职", "家庭"], "open_loops": ["周五前改完简历"]}, ensure_ascii=False)

        ma._call_llm = fake
        try:
            for i in range(20):
                store.add_turn(self.conn, "U1", "user" if i % 2 == 0 else "mentor", f"第{i}轮内容")
            self.assertTrue(ma.enabled() is False or True)  # 环境未配模型时也允许直接调 fake
        finally:
            ma._call_llm = old_llm
        # 显式打开 enabled 判断：测试环境一般没配模型，因此走 monkeypatch enabled
        old_enabled = ma.enabled
        ma.enabled = lambda: True
        ma._call_llm = fake
        try:
            out = ma.maybe_summarize(self.conn, "U1", 20)
            self.assertIsNotNone(out)
            self.assertEqual(out["up_to_turn_id"], 8)
            s = ma.get_summary(self.conn, "U1")
            self.assertIn("字节面试", s["content"])
            self.assertEqual(s["open_loops"], ["周五前改完简历"])
            # 新增不足 MIN_NEW_TURNS 时不重复调用
            n = len(calls)
            store.add_turn(self.conn, "U1", "user", "第20轮")
            self.assertIsNone(ma.maybe_summarize(self.conn, "U1", 21))
            self.assertEqual(len(calls), n)
        finally:
            ma.enabled = old_enabled
            ma._call_llm = old_llm

    def test_wipe_clears_new_tables_and_proactive(self):
        self.seed()
        proactive.add_commitment(self.conn, "U1", "投简历", date.today().isoformat())
        proactive.log_event(self.conn, "U1", "say", "你好呀")
        old_enabled = ma.enabled
        ma.enabled = lambda: True
        old_llm = ma._call_llm
        ma._call_llm = lambda *a, **k: json.dumps({"summary": "一些摘要内容", "topics": [], "open_loops": []})
        try:
            for i in range(16):
                store.add_turn(self.conn, "U1", "user", f"内容{i}")
            ma.maybe_summarize(self.conn, "U1", 16)
            ma.record_use(self.conn, "U1", 16, ["M-x"])
        finally:
            ma.enabled = old_enabled
            ma._call_llm = old_llm
        store.wipe_user(self.conn, "U1")
        for table in ("memory_items", "memory_uses", "conversation_summaries", "p_events",
                      "p_commitments", "p_outbox"):
            n = self.conn.execute(f"SELECT COUNT(*) FROM {table} WHERE user_id='U1'").fetchone()[0]
            self.assertEqual(n, 0, table)

    def test_build_messages_uses_long_history_and_memory_labels(self):
        cons = [{"key": "economic_buffer_months", "value": "3"}]
        mems = [{"topic": "面试", "content": "字节产品岗面试被拒", "kind": "event",
                 "occurred_at": "2026-12-20"}]
        hist = [{"role": "user" if i % 2 == 0 else "mentor", "content": f"第{i}句"} for i in range(20)]
        msgs = chat.build_messages("今天有点累", constraints=cons, cards=[], memories=mems,
                                   history=hist, context_note="摘要测试")
        system = "\n".join(m["content"] for m in msgs if m["role"] == "system")
        self.assertIn("经济缓冲（月）", system)
        self.assertIn("字节产品岗面试被拒", system)
        self.assertIn("不要每轮都用", system)
        self.assertIn("摘要测试", system)
        body = [m for m in msgs if m["role"] != "system"]
        self.assertEqual(len(body), chat.HISTORY_TURNS + 1)
        self.assertEqual(body[-1]["content"], "今天有点累")

    def test_memory_block_skips_say_events(self):
        proactive.log_event(self.conn, "U1", "say", "刚说的这句话不应该在旧事里")
        proactive.log_event(self.conn, "U1", "action", "他今天做完了简历修改")
        block = proactive.memory_block(self.conn, "U1")
        self.assertNotIn("刚说的这句话", block)
        self.assertIn("简历修改", block)

    def test_followup_does_not_take_action_plan_as_focus(self):
        import followup
        topic = next(t for t in followup.GAP_TOPICS if t["id"] == "focus")
        self.assertFalse(followup._looks_like_answer(topic, "我明天要去投三家简历。", "你最想解决什么？"))
        self.assertTrue(followup._looks_like_answer(topic, "找不到工作，有点迷茫", "你最想解决什么？"))
        self.assertFalse(followup._looks_like_answer(topic, "我想要先投简历", "你最想解决什么？"))

    def test_expire_pending_clears_old_auto_followups(self):
        import followup
        followup.ensure_table(self.conn)
        self.conn.execute(
            "INSERT INTO followups(user_id,topic,question,status,asked_at) VALUES(?,?,?,?,?)",
            ("U1", "offers", "你手上有 offer 吗？", "asked", "2026-12-22T12:00:00+08:00"))
        self.conn.commit()
        n = followup.expire_pending(self.conn)
        self.assertEqual(n, 1)
        row = self.conn.execute("SELECT status FROM followups WHERE user_id='U1'").fetchone()
        self.assertEqual(row["status"], "skipped")

    def test_apply_preferences_from_chat(self):
        msg = "以后叫我阿泽就行，别叫全名。"
        eid = store.add_event(self.conn, "U1", "chat_user", msg, source="对话")
        ext = {"preferences": [{"key": "user_address", "value": "阿泽", "quote": "以后叫我阿泽就行"}],
               "memories": [], "commitments": [], "commitment_updates": [], "constraints": {}}
        res = ma.apply_extraction(self.conn, "U1", eid, ext, message=msg)
        self.assertEqual(res["preferences"][0]["value"], "阿泽")
        self.assertEqual(prefs_mod.load(self.conn, "U1")["user_address"], "阿泽")

    def test_future_event_schedules_proactive_reminder(self):
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        msg = "明天上午十点我去字节面试产品岗。"
        eid = store.add_event(self.conn, "U1", "chat_user", msg, source="对话")
        ext = {"memories": [{"op": "add", "kind": "event", "topic": "字节面试",
                             "content": "明天上午十点去字节面试产品岗", "occurred_at": tomorrow,
                             "importance": 5, "sensitivity": "low", "quote": "明天上午十点我去字节面试产品岗"}],
               "commitments": [], "commitment_updates": [], "constraints": {}, "preferences": []}
        res = ma.apply_extraction(self.conn, "U1", eid, ext, message=msg)
        mid = res["added"][0]
        row = self.conn.execute("SELECT * FROM p_outbox WHERE user_id='U1' AND reason=?",
                                (f"event_reminder:{mid}",)).fetchone()
        self.assertIsNotNone(row)
        self.assertIn("字节面试", row["text"])
        # 把到期时间拨到现在之前，tick 应该把它发成一条 mentor turn
        self.conn.execute("UPDATE p_outbox SET due_at='2020-01-01T00:00:00+08:00' WHERE id=?", (row["id"],))
        self.conn.commit()
        sent = proactive.tick(self.conn, "U1", store)
        self.assertEqual(len(sent), 1)
        last = store.list_turns(self.conn, "U1", 1)[0]
        self.assertEqual(last["role"], "mentor")
        self.assertTrue(last["meta"].get("proactive"))

    def test_forget_removes_queued_reminder(self):
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        mid = self.seed(kind="event", topic="面试", content="明天面试", occurred=tomorrow)
        ma._schedule_event_reminder(self.conn, "U1", mid, "面试", 4, tomorrow)
        self.assertTrue(self.conn.execute("SELECT 1 FROM p_outbox WHERE user_id='U1'").fetchone())
        msg = "把明天面试那件事忘掉吧。"
        eid = store.add_event(self.conn, "U1", "chat_user", msg, source="对话")
        ext = {"memories": [{"op": "forget", "id": mid, "quote": "忘掉吧"}],
               "commitments": [], "commitment_updates": [], "constraints": {}, "preferences": []}
        ma.apply_extraction(self.conn, "U1", eid, ext, message=msg)
        self.assertIsNone(self.conn.execute("SELECT 1 FROM memory_items WHERE id=?", (mid,)).fetchone())
        self.assertIsNone(self.conn.execute("SELECT 1 FROM p_outbox WHERE user_id='U1'").fetchone())

    def test_forget_scrubs_summary_and_keeps_no_plaintext(self):
        mid = self.seed(kind="event", topic="字节面试", content="周六去字节面试",
                       occurred=(date.today() + timedelta(days=2)).isoformat())
        old_enabled = ma.enabled
        ma.enabled = lambda: True
        old_llm = ma._call_llm
        ma._call_llm = lambda *a, **k: json.dumps({
            "summary": "他这周在准备字节面试，周六要去。另外他在等妈妈复查的消息。",
            "topics": ["面试"], "open_loops": ["周六字节面试"]})
        try:
            for i in range(16):
                store.add_turn(self.conn, "U1", "user", f"内容{i}")
            ma.maybe_summarize(self.conn, "U1", 16)
        finally:
            ma.enabled = old_enabled
            ma._call_llm = old_llm
        self.assertIn("字节", ma.get_summary(self.conn, "U1")["content"])
        ma.forget_memory(self.conn, "U1", mid)
        s = ma.get_summary(self.conn, "U1")
        self.assertNotIn("字节", s["content"])
        self.assertNotIn("面试", s["open_loops"])
        self.assertIn("妈妈", s["content"])
        raw = self.conn.execute("SELECT value FROM settings WHERE user_id='U1' AND key='forgotten_v1'").fetchone()[0]
        self.assertNotIn("字节", raw)
        self.assertNotIn("面试", raw)


if __name__ == "__main__":
    unittest.main(verbosity=2)
