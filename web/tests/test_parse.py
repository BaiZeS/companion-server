#!/usr/bin/env python3
"""解析层测试：在有依赖的环境里跑（镜像内）。"""
import io
import sys
import tempfile
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WEB))

import parse  # noqa: E402

try:
    import fitz  # noqa: F401
    import docx  # noqa: F401
    from rapidocr_onnxruntime import RapidOCR  # noqa: F401
    HAS_DEPS = True
except Exception:
    HAS_DEPS = False


@unittest.skipUnless(HAS_DEPS, "parsing deps not installed")
class ParseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _pdf(self, name="a.pdf", text="Contract term 2025-07-01 to 2028-06-30"):
        import fitz
        doc = fitz.open()
        page = doc.new_page()
        page.insert_text((72, 100), text, fontsize=12)
        p = self.dir / name
        doc.save(str(p))
        doc.close()
        return p

    def test_pdf_text_layer(self):
        out = parse.parse(self._pdf())
        self.assertIsNone(out["error"])
        self.assertEqual(out["pages"], 1)
        self.assertIn("2025-07-01", out["blocks"][0]["text"])
        self.assertEqual(out["blocks"][0]["kind"], "text")

    def test_docx_paragraph_and_table(self):
        import docx
        d = docx.Document()
        d.add_paragraph("试用期六个月")
        t = d.add_table(rows=1, cols=2)
        t.cell(0, 0).text = "竞业限制"
        t.cell(0, 1).text = "两年"
        p = self.dir / "b.docx"
        d.save(str(p))
        out = parse.parse(p)
        texts = [b["text"] for b in out["blocks"]]
        self.assertTrue(any("试用期" in x for x in texts))
        self.assertTrue(any("竞业限制" in x for x in texts))
        self.assertEqual(out["blocks"][-1]["kind"], "table")

    def test_image_ocr_chinese(self):
        import fitz
        doc = fitz.open()
        page = doc.new_page(width=500, height=160)
        page.insert_text((30, 90), "竞业限制两年", fontsize=28, fontname="china-s")
        png = page.get_pixmap(dpi=180).tobytes("png")
        doc.close()
        p = self.dir / "c.png"
        p.write_bytes(png)
        out = parse.parse(p)
        self.assertEqual(out["ocr_pages"], 1)
        self.assertIn("竞业", "".join(b["text"] for b in out["blocks"]))

    def test_unsupported_raises(self):
        p = self.dir / "x.txt"
        p.write_text("hi")
        with self.assertRaises(ValueError):
            parse.parse(p)

    def test_broken_file_returns_error(self):
        p = self.dir / "bad.pdf"
        p.write_bytes(b"not a pdf")
        out = parse.parse(p)
        self.assertIsNotNone(out["error"])
        self.assertEqual(out["blocks"], [])
