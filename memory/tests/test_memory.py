import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

KB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KB))
import store  # noqa: E402


class MemoryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "memory.sqlite3"
        self.conn = store.init_db(self.db)
        store.create_user(self.conn, "U1")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_evidence_binding_required(self):
        with self.assertRaises(ValueError):
            store.propose_memory(self.conn, "U1", "long", "价值观", "重视稳定", [])

    def test_high_sensitivity_needs_confirmation(self):
        e = store.add_event(self.conn, "U1", "family", "家里需要我每月寄 2000", sensitivity="high")
        m = store.propose_memory(self.conn, "U1", "long", "家庭约束", "每月寄 2000", [e], sensitivity="high")
        row = self.conn.execute("SELECT status FROM memory_items WHERE id=?", (m,)).fetchone()
        self.assertEqual(row["status"], "proposed")
        store.confirm_memory(self.conn, "U1", m)
        row = self.conn.execute("SELECT status FROM memory_items WHERE id=?", (m,)).fetchone()
        self.assertEqual(row["status"], "active")

    def test_revision_preserves_old(self):
        e = store.add_event(self.conn, "U1", "decision", "接了合肥 offer")
        m = store.propose_memory(self.conn, "U1", "medium", "第一份工作", "接了合肥 offer", [e])
        n = store.revise_memory(self.conn, "U1", m, "接了合肥 offer，3 个月后想换", "复盘修正")
        self.assertEqual(n, 2)
        rows = self.conn.execute("SELECT old_content,new_content FROM memory_revisions WHERE memory_id=? ORDER BY revision", (m,)).fetchall()
        self.assertEqual(rows[0]["new_content"], "接了合肥 offer")
        self.assertEqual(rows[1]["old_content"], "接了合肥 offer")

    def test_delete_is_real_and_audited(self):
        e = store.add_event(self.conn, "U1", "decision", "考公失败")
        m = store.propose_memory(self.conn, "U1", "long", "失败经历", "考公失败", [e])
        store.delete_memory(self.conn, m, "U1", "用户删除")
        self.assertIsNone(self.conn.execute("SELECT 1 FROM memory_items WHERE id=?", (m,)).fetchone())
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM memory_evidence WHERE memory_id=?", (m,)).fetchone()[0], 0)
        audit = self.conn.execute("SELECT user_id,memory_id,reason FROM audit_deletions").fetchone()
        self.assertEqual((audit["user_id"], audit["memory_id"], audit["reason"]), ("U1", m, "用户删除"))
        self.assertNotIn(m, [x["id"] for x in store.export_user(self.conn, "U1")["memories"]])

    def test_profile_requires_evidence_and_range(self):
        with self.assertRaises(ValueError):
            store.set_dimension(self.conn, "U1", "risk", 0.3, 0.4, [])
        with self.assertRaises(ValueError):
            store.set_dimension(self.conn, "U1", "risk", 0.5, 0.4, ["e1"])
        store.set_dimension(self.conn, "U1", "risk", 0.3, 0.4, ["e1"], ["e2"])
        row = self.conn.execute("SELECT low,high,counter_json FROM profile_dims WHERE user_id='U1' AND dimension='risk'").fetchone()
        self.assertEqual((row["low"], row["high"]), (0.3, 0.4))
        self.assertEqual(json.loads(row["counter_json"]), ["e2"])

    def test_cross_user_event_rejected(self):
        store.create_user(self.conn, "U2")
        e = store.add_event(self.conn, "U2", "decision", "别人的事件")
        with self.assertRaises(ValueError):
            store.propose_memory(self.conn, "U1", "short", "测试", "内容", [e])

    def test_export_includes_constraints_and_profile(self):
        e = store.add_event(self.conn, "U1", "constraint", "存款 1.5 万")
        store.set_constraint(self.conn, "U1", "economic_buffer_months", "3", e)
        store.set_dimension(self.conn, "U1", "reversibility", 0.4, 0.6, [e])
        out = store.export_user(self.conn, "U1")
        self.assertEqual(out["constraints"][0]["key"], "economic_buffer_months")
        self.assertEqual(out["profile"][0]["dimension"], "reversibility")


if __name__ == "__main__":
    unittest.main(verbosity=2)
