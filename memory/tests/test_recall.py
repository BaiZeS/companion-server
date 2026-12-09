import sys
import tempfile
import unittest
from pathlib import Path

KB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KB))
import recall  # noqa: E402
import store  # noqa: E402


class RecallTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "memory.sqlite3"
        self.conn = store.init_db(self.db)
        store.create_user(self.conn, "U1")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_short_term_archive_and_search(self):
        e = store.add_event(self.conn, "U1", "action", "本周投 5 份")
        m = store.propose_memory(self.conn, "U1", "short", "本周动作", "投 5 份", [e])
        self.conn.execute("UPDATE memory_items SET updated_at='2000-01-01T00:00:00+08:00' WHERE id=?", (m,))
        self.conn.commit()
        self.assertEqual(recall.archive_expired_short(self.conn, "U1", 14), 1)
        self.assertNotIn(m, [x["id"] for x in recall.search(self.conn, "U1")])
        self.assertEqual(self.conn.execute("SELECT status FROM memory_items WHERE id=?", (m,)).fetchone()["status"], "archived")

    def test_long_term_not_archived(self):
        e = store.add_event(self.conn, "U1", "value", "重视自主")
        m = store.propose_memory(self.conn, "U1", "long", "价值观", "重视自主", [e])
        self.conn.execute("UPDATE memory_items SET updated_at='2000-01-01T00:00:00+08:00' WHERE id=?", (m,))
        self.conn.commit()
        self.assertEqual(recall.archive_expired_short(self.conn, "U1", 14), 0)
        self.assertIn(m, [x["id"] for x in recall.search(self.conn, "U1")])

    def test_reconciliation_lists_pending_and_missing_counter(self):
        e = store.add_event(self.conn, "U1", "family", "家里需要补贴", sensitivity="high")
        m = store.propose_memory(self.conn, "U1", "long", "家庭约束", "每月补贴 2000", [e], sensitivity="high")
        store.set_dimension(self.conn, "U1", "risk", 0.3, 0.4, [e])
        out = recall.reconciliation(self.conn, "U1")
        self.assertEqual(out["pending_confirm"][0]["id"], m)
        self.assertEqual(out["profile_without_counter"], ["risk"])

    def test_plan_status_and_action_completion(self):
        pid = store.create_plan(self.conn, "U1", "第一份工作 30 天计划")
        a1 = store.add_action(self.conn, pid, "投 5 份简历", "2026-12-10")
        store.add_action(self.conn, pid, "问 2 位学长", "2026-12-12")
        store.complete_action(self.conn, a1)
        out = store.plan_status(self.conn, "U1")
        self.assertEqual(out["plans"][0]["completion"], 0.5)
        with self.assertRaises(ValueError):
            store.complete_action(self.conn, a1)

    def test_apply_confirm_correct_delete(self):
        e = store.add_event(self.conn, "U1", "family", "家里需要补贴", sensitivity="high")
        m = store.propose_memory(self.conn, "U1", "long", "家庭约束", "每月补贴 2000", [e], sensitivity="high")
        recall.apply_action(self.conn, "U1", m, "confirm")
        self.assertEqual(self.conn.execute("SELECT status FROM memory_items WHERE id=?", (m,)).fetchone()["status"], "active")
        recall.apply_action(self.conn, "U1", m, "correct", new_content="每月补贴 1500")
        self.assertEqual(self.conn.execute("SELECT content FROM memory_items WHERE id=?", (m,)).fetchone()["content"], "每月补贴 1500")
        recall.apply_action(self.conn, "U1", m, "delete")
        self.assertIsNone(self.conn.execute("SELECT 1 FROM memory_items WHERE id=?", (m,)).fetchone())


if __name__ == "__main__":
    unittest.main(verbosity=2)
