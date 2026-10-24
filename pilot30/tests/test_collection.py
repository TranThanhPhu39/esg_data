from pathlib import Path

import pymupdf as fitz
import pandas as pd

from pilot30.common import file_hash
from pilot30.report_collector import Collector, MANIFEST_FIELDS
from pilot30.pdf_processor import process_pdf
import requests
import pytest


def settings():
    return dict(retries=0, backoff_seconds=0, min_interval_seconds=0,
                timeout_seconds=2, max_file_bytes=1000000, user_agent="SyntheticTest", respect_robots=True)


def synthetic_pdf(path):
    pdf = fitz.open()
    p = pdf.new_page()
    p.insert_text((50, 50), "SYNTHETIC ONLY. Total assets   1000. Interest expense   50.")
    pdf.save(path)
    pdf.close()


def test_local_import_hash_cache_and_raw_immutable(tmp_path):
    source = tmp_path / "synthetic.pdf"
    synthetic_pdf(source)
    original = file_hash(source)
    row = dict.fromkeys(MANIFEST_FIELDS, "")
    row.update(ticker="SYN", fiscal_year=2023, source_url="https://example.invalid/synthetic.pdf", source_verified=True,
               local_path=str(source), data_kind="real", document_type="annual")
    manifest = pd.DataFrame([row])
    first = Collector(tmp_path, settings()).collect(manifest)
    second = Collector(tmp_path, settings()).collect(manifest, first)
    assert first.iloc[0].download_status == "downloaded"
    assert second.iloc[0].download_status == "cached"
    assert file_hash(source) == original
    assert len(list((tmp_path / "data" / "raw").glob("*.pdf"))) == 1
    assert first.iloc[0].file_hash == second.iloc[0].file_hash


def test_unverified_never_downloaded(tmp_path):
    row = dict.fromkeys(MANIFEST_FIELDS, "")
    row.update(ticker="SYN", fiscal_year=2023, source_url="https://example.invalid/", source_verified=False)
    result = Collector(tmp_path, settings()).collect(pd.DataFrame([row]))
    assert result.iloc[0].download_status == "manual_required"


def test_mixed_scan_and_cache(tmp_path):
    source = tmp_path / "synthetic.pdf"
    synthetic_pdf(source)
    with fitz.open(source) as pdf:
        pdf.new_page()
        pdf.save(tmp_path / "mixed.pdf")
    conf = dict(minimum_page_chars=20, ocr_enabled=False, ocr_languages="vie+eng")
    result = process_pdf(tmp_path / "mixed.pdf", tmp_path / "cache", conf)
    assert result["pages"][0]["status"] == "text"
    assert result["pages"][1]["status"] == "ocr_required"
    assert not result["fully_readable"]
    assert process_pdf(tmp_path / "mixed.pdf", tmp_path / "cache", conf)["cache_hit"]


class FakeResponse:
    def __init__(self, status_code, text=""):
        self.status_code, self.text = status_code, text
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")


class FakeSession:
    def __init__(self, replies):
        self.headers, self.replies, self.calls = {}, iter(replies), []
    def mount(self, *args):
        pass
    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        reply = next(self.replies)
        if isinstance(reply, Exception):
            raise reply
        return reply


@pytest.mark.parametrize("responses,reason,expected_calls", [
    ([FakeResponse(200, "User-agent: *\nDisallow: /")], "robots_disallowed", 1),
    ([FakeResponse(503)], "robots_unavailable", 1),
    ([FakeResponse(404), FakeResponse(302)], "redirect_or_unexpected", 2),
    ([requests.Timeout("synthetic timeout")], "synthetic timeout", 1)])
def test_robots_redirects_and_timeouts_are_manual_tasks(tmp_path, responses, reason, expected_calls):
    row = dict.fromkeys(MANIFEST_FIELDS, "")
    row.update(ticker="SYN", fiscal_year="2023", source_url="https://example.invalid/synthetic.pdf", source_verified=True,
               access_terms_reviewed=True, data_kind="real", document_type="annual")
    session = FakeSession(responses)
    result = Collector(tmp_path, settings(), session=session).collect(pd.DataFrame([row]))
    assert result.iloc[0].download_status == "manual_required"
    assert reason in result.iloc[0].download_reason
    assert len(session.calls) == expected_calls
    assert all(call[1]["allow_redirects"] is False for call in session.calls)
    assert not list((tmp_path / "data" / "raw").glob("*.part"))


def test_changed_local_pdf_same_url_preserves_old_version(tmp_path):
    source = tmp_path / "synthetic.pdf"
    synthetic_pdf(source)
    row = dict.fromkeys(MANIFEST_FIELDS, "")
    row.update(ticker="SYN", fiscal_year=2023, source_url="https://example.invalid/synthetic.pdf", source_verified=True,
               local_path=str(source), data_kind="real", document_type="annual", version="original")
    first = Collector(tmp_path, settings()).collect(pd.DataFrame([row]))
    original_raw = tmp_path / first.iloc[0].local_path
    with fitz.open(source) as pdf:
        pdf.new_page()
        pdf.save(tmp_path / "revised.pdf")
    row["local_path"] = str(tmp_path / "revised.pdf")
    second = Collector(tmp_path, settings()).collect(pd.DataFrame([row]), first)
    assert second.iloc[0].file_hash != first.iloc[0].file_hash
    assert file_hash(original_raw) == first.iloc[0].file_hash
    assert len(list((tmp_path / "data" / "raw").glob("*.pdf"))) == 2
