import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

KB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KB))
import readonly  # noqa: E402

ART = Path(__file__).resolve().parents[3]          # artifacts/
sys.path.insert(0, str(ART / "08-实施" / "memory"))
import store  # noqa: E402


class ReadonlyTest(unittest.TestCase):
    def test_search_cards(self):
        rows = readonly.search_cards(keyword="试用期", limit=3)
        self.assertTrue(rows)
        self.assertTrue(all("sources" in r for r in rows))

    def test_get_card(self):
        card = readonly.get_card("C-X007")
        self.assertIsNotNone(card)
        self.assertEqual(card["card_type"], "约定卡")
        self.assertTrue(card["sources"])

    def test_write_is_rejected(self):
        with self.assertRaises(sqlite3.OperationalError):
            readonly.write_probe(readonly.KB_DB)

    def test_memory_readonly_profile_and_memories(self):
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "memory.sqlite3"
            conn = store.init_db(db)
            store.create_user(conn, "U1")
            e = store.add_event(conn, "U1", "constraint", "存款 1.5 万")
            store.set_dimension(conn, "U1", "risk", 0.3, 0.4, [e])
            store.set_constraint(conn, "U1", "economic_buffer_months", "3", e)
            store.propose_memory(conn, "U1", "medium", "第一份工作", "接了合肥 offer", [e])
            conn.close()

            profile = readonly.get_profile("U1", db=db)
            self.assertEqual(profile["profile"][0]["dimension"], "risk")
            self.assertEqual(profile["constraints"][0]["key"], "economic_buffer_months")
            memories = readonly.get_memories("U1", db=db)
            self.assertEqual(len(memories), 1)

    def test_eight_tool_surface(self):
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "memory.sqlite3"
            conn = store.init_db(db)
            store.create_user(conn, "U1")
            e = store.add_event(conn, "U1", "constraint", "存款 1.5 万")
            store.set_dimension(conn, "U1", "risk", 0.3, 0.4, [e])
            store.set_constraint(conn, "U1", "economic_buffer_months", "3", e)
            store.propose_memory(conn, "U1", "medium", "第一份工作", "接了合肥 offer", [e])
            pid = store.create_plan(conn, "U1", "30 天计划")
            store.add_action(conn, pid, "投 5 份简历", "2026-12-10")
            conn.close()

            summary = readonly.profile_summary("U1", db=db)
            self.assertEqual(summary["constraints"], 1)
            detail = readonly.profile_detail("U1", "risk", db=db)
            self.assertEqual(detail["dimension"], "risk")
            self.assertTrue(readonly.knowledge_lookup(keyword="试用期"))
            self.assertTrue(readonly.convention_lookup("竞业限制"))
            self.assertEqual(len(readonly.decision_history("U1", db=db)), 1)
            self.assertEqual(readonly.plan_status("U1", db=db)["plans"][0]["completion"], 0)
            draft = readonly.draft_decision({"question": "接不接 offer"})
            self.assertTrue(draft["no_write"])
            self.assertIn("handoff_url", readonly.handoff_link("U1", "write"))

    def test_missing_db(self):
        with self.assertRaises(FileNotFoundError):
            readonly.connect_ro(Path("/nonexistent/kb.sqlite3"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
