from __future__ import annotations

import time
from pathlib import Path

import pymupdf as fitz

from .common import atomic_json, file_hash, load_config


def process_pdf(path, cache_dir, config):
    """Page-level cache by bytes AND OCR settings; a mixed scanned PDF is not 'fully readable'."""
    from .common import stable_id
    digest = file_hash(path)
    settings = {k: config[k] for k in ["ocr_enabled", "ocr_languages", "minimum_page_chars"]}
    settings["extract_tables"] = config.get("extract_tables", True)
    cache = Path(cache_dir) / f"{digest}_{stable_id(settings)}.json"
    if cache.exists():
        import json
        result = json.loads(cache.read_text(encoding="utf-8"))
        result["cache_hit"] = True
        return result
    started = time.monotonic()
    pages = []
    with fitz.open(path) as pdf:
        for index, page in enumerate(pdf):
            text = page.get_text("text", sort=True)
            method, status, error = "pymupdf", "text", ""
            if len(text.strip()) < config["minimum_page_chars"]:
                method, status = "none", "ocr_required"
                if config["ocr_enabled"]:
                    try:
                        import pytesseract
                        from PIL import Image
                        pix = page.get_pixmap(dpi=200, colorspace=fitz.csRGB)
                        text = pytesseract.image_to_string(Image.frombytes("RGB", [pix.width, pix.height], pix.samples),
                                                           lang=config["ocr_languages"], timeout=90)
                        method = "tesseract"
                        status = "ocr_success" if len(text.strip()) >= config["minimum_page_chars"] else "ocr_failed"
                    except Exception as exc:
                        status, error = "ocr_unavailable_or_failed", str(exc)
            tables = []
            if config.get("extract_tables", True) and status == "text":
                try:
                    tables = [table.extract() for table in page.find_tables().tables]
                except Exception as exc:
                    error = f"table_extraction_failed: {exc}"
            pages.append(dict(page=index + 1, text=text, method=method, status=status, error=error, tables=tables))
    result = dict(file_hash=digest, pages=pages, page_count=len(pages), processing_seconds=time.monotonic() - started,
                  cache_hit=False, fully_readable=all(p["status"] in {"text", "ocr_success"} for p in pages))
    atomic_json(result, cache)
    return result
