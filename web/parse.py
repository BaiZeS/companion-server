#!/usr/bin/env python3
"""文件解析：PDF / DOCX / 图片 → 带位置与页码的文本块。

约定：
- 只解析，不判断。抽取字段留给 extract.py。
- 解析失败不抛给上层，返回 error 字段，由调用方标记文件状态。
- 扫描件（文字少于阈值）自动转 OCR，块上标 kind=ocr。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

MAX_PAGES = 200
MAX_CHARS = 2_000_000
MIN_TEXT_PER_PAGE = 20
OCR_DPI = 180

_ocr_engine = None


def _ocr(png: bytes) -> str:
    global _ocr_engine
    from rapidocr_onnxruntime import RapidOCR

    if _ocr_engine is None:
        _ocr_engine = RapidOCR()
    res, _ = _ocr_engine(png)
    return "".join(item[1] for item in res) if res else ""


def _clean(text: str) -> str:
    text = (text or "").replace("\u00a0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _blocks(items: list[dict[str, Any]]) -> dict[str, Any]:
    total = sum(len(b["text"]) for b in items)
    return {
        "blocks": items,
        "pages": max([b.get("page") or 0 for b in items], default=0),
        "chars": total,
        "ocr_pages": sum(1 for b in items if b["kind"] == "ocr"),
        "error": None,
    }


def parse_pdf(path: Path) -> dict[str, Any]:
    import fitz

    items: list[dict[str, Any]] = []
    with fitz.open(path) as doc:
        for i, page in enumerate(doc):
            if i >= MAX_PAGES:
                break
            text = _clean(page.get_text("text"))
            kind = "text"
            if len(text) < MIN_TEXT_PER_PAGE:
                png = page.get_pixmap(dpi=OCR_DPI).tobytes("png")
                ocr_text = _clean(_ocr(png))
                if len(ocr_text) > len(text):
                    text, kind = ocr_text, "ocr"
            if text:
                items.append({"i": len(items), "page": i + 1, "kind": kind, "text": text})
    return _blocks(items)


def parse_docx(path: Path) -> dict[str, Any]:
    import docx

    items: list[dict[str, Any]] = []
    doc = docx.Document(str(path))
    for p in doc.paragraphs:
        text = _clean(p.text)
        if text:
            items.append({"i": len(items), "page": None, "kind": "text", "text": text})
    for t in doc.tables:
        for row in t.rows:
            cells = [_clean(c.text) for c in row.cells]
            line = " | ".join(c for c in cells if c)
            if line:
                items.append({"i": len(items), "page": None, "kind": "table", "text": line})
    return _blocks(items)


def parse_image(path: Path) -> dict[str, Any]:
    text = _clean(_ocr(Path(path).read_bytes()))
    items = [{"i": 0, "page": 1, "kind": "ocr", "text": text}] if text else []
    return _blocks(items)


DISPATCH = {".pdf": parse_pdf, ".docx": parse_docx, ".doc": parse_docx,
            ".jpg": parse_image, ".jpeg": parse_image, ".png": parse_image, ".webp": parse_image}


def parse(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    fn = DISPATCH.get(p.suffix.lower())
    if not fn:
        raise ValueError("unsupported")
    try:
        out = fn(p)
    except Exception as exc:  # 坏文件、加密文件、OCR 崩溃都记成失败，不炸整批
        return {"blocks": [], "pages": 0, "chars": 0, "ocr_pages": 0, "error": str(exc)[:200]}
    if out["chars"] > MAX_CHARS:
        kept, total = [], 0
        for b in out["blocks"]:
            if total + len(b["text"]) > MAX_CHARS:
                break
            kept.append(b)
            total += len(b["text"])
        out["blocks"], out["chars"] = kept, total
    return out
