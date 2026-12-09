#!/usr/bin/env python3
"""文件留存层测试：隔离、去重、上限、真删。"""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WEB))

import files as F  # noqa: E402


class FileStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_root = F.ROOT
        F.ROOT = Path(self.tmp.name)
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        F.init_db(self.conn)

    def tearDown(self):
        F.ROOT = self.old_root
        self.conn.close()
        self.tmp.cleanup()

    def test_save_and_list(self):
        rec = F.save(self.conn, "u1", "简历.pdf", "resume", b"%PDF-1.4 demo")
        self.assertFalse(rec["duplicate"])
        self.assertEqual(rec["kind"], "resume")
        self.assertTrue(Path(rec["path"]).exists())
        self.assertEqual(len(F.list_files(self.conn, "u1")), 1)

    def test_duplicate_content_is_one_row(self):
        a = F.save(self.conn, "u1", "简历.pdf", "resume", b"same-bytes")
        b = F.save(self.conn, "u1", "简历-副本.pdf", "resume", b"same-bytes")
        self.assertTrue(b["duplicate"])
        self.assertEqual(a["id"], b["id"])
        self.assertEqual(len(F.list_files(self.conn, "u1")), 1)

    def test_users_are_isolated(self):
        F.save(self.conn, "u1", "a.pdf", "resume", b"one")
        F.save(self.conn, "u2", "a.pdf", "resume", b"two")
        self.assertEqual(len(F.list_files(self.conn, "u1")), 1)
        self.assertEqual(len(F.list_files(self.conn, "u2")), 1)
        rid = F.list_files(self.conn, "u2")[0]["id"]
        self.assertIsNone(F.get(self.conn, "u1", rid))

    def test_bad_kind_and_ext_rejected(self):
        with self.assertRaises(ValueError):
            F.save(self.conn, "u1", "a.pdf", "unknown", b"x")
        with self.assertRaises(ValueError):
            F.save(self.conn, "u1", "a.exe", "resume", b"x")

    def test_size_cap(self):
        old = F.MAX_BYTES
        F.MAX_BYTES = 8
        try:
            with self.assertRaises(ValueError):
                F.save(self.conn, "u1", "a.pdf", "resume", b"0123456789")
        finally:
            F.MAX_BYTES = old

    def test_delete_removes_file_and_row(self):
        rec = F.save(self.conn, "u1", "a.pdf", "resume", b"data")
        self.assertTrue(F.delete(self.conn, "u1", rec["id"]))
        self.assertFalse(Path(rec["path"]).exists())
        self.assertIsNone(F.get(self.conn, "u1", rec["id"]))
        self.assertFalse(F.delete(self.conn, "u1", rec["id"]))

    def test_filename_does_not_escape_dir(self):
        rec = F.save(self.conn, "u1", "../../etc/passwd.pdf", "resume", b"x")
        self.assertTrue(str(Path(rec["path"]).resolve()).startswith(str(F.ROOT.resolve())))
        self.assertEqual(rec["name"], "passwd.pdf")

    def test_quota(self):
        old = F.QUOTA_BYTES
        F.QUOTA_BYTES = 10
        try:
            with self.assertRaises(ValueError):
                F.save(self.conn, "u1", "a.pdf", "resume", b"x" * 11)
        finally:
            F.QUOTA_BYTES = old
