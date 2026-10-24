from __future__ import annotations

import shutil
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import pymupdf as fitz
import pandas as pd
import requests

from .common import file_hash, stable_id, truth, utc_now
from .http_transport import configure_session

MANIFEST_FIELDS = ["document_id", "ticker", "document_type", "fiscal_year", "publication_date", "source_url",
                   "local_path", "source_verified", "access_terms_reviewed", "report_scope", "audited",
                   "version", "selected_for_analysis", "standalone_fallback_approved", "data_kind"]
MANIFEST_FIELDS += ["publication_date_source_url", "publication_date_verified"]
MANIFEST_FIELDS += ["expected_file_hash"]
METADATA_FIELDS = MANIFEST_FIELDS + ["retrieval_date", "file_hash", "page_count", "download_status", "download_reason", "download_seconds"]


def document_id(row):
    return row.get("document_id") or stable_id(row["ticker"], row["fiscal_year"], row["document_type"],
                                              row.get("report_scope"), row.get("version"), row["source_url"])


class Collector:
    def __init__(self, root, config, session=None, offline=False, refresh=False):
        self.root = Path(root)
        self.raw = self.root / "data" / "raw"
        self.raw.mkdir(parents=True, exist_ok=True)
        self.config = config
        self.session = configure_session(config, root=self.root, session=session)
        self.robots = {}
        self.last_access = {}
        self.urls = {}
        self.offline = offline
        self.refresh = refresh

    def _wait(self, host, interval=None):
        delay = max(self.config["min_interval_seconds"], interval or 0)
        wait = self.last_access.get(host, 0) + delay - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self.last_access[host] = time.monotonic()

    def _robots_allowed(self, url):
        if not self.config.get("respect_robots", True):
            raise ValueError("robots protection cannot be disabled")
        parsed = urlsplit(url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        if origin not in self.robots:
            self._wait(origin)
            response = self.session.get(origin + "/robots.txt", timeout=self.config["timeout_seconds"], allow_redirects=False)
            if response.status_code == 404:
                content = "User-agent: *\nAllow: /"
            elif response.status_code == 200:
                content = response.text
            else:
                raise ValueError(f"robots_unavailable_http_{response.status_code}")
            parser = RobotFileParser()
            parser.parse(content.splitlines())
            self.robots[origin] = parser
        parser = self.robots[origin]
        if not parser.can_fetch(self.config["user_agent"], url):
            raise ValueError("robots_disallowed")
        self._wait(origin, parser.crawl_delay(self.config["user_agent"]) or parser.crawl_delay("*"))

    def _cached(self, metadata):
        for old in metadata:
            path = self.root / old.get("local_path", "")
            if old.get("file_hash") and path.is_file() and file_hash(path) == old["file_hash"]:
                self.urls[(old.get("source_url"), old.get("version", ""))] = old

    def collect(self, manifest, previous=None):
        previous = [] if previous is None else previous.to_dict("records")
        self._cached(previous)
        ids, records = set(), []
        for source in manifest.to_dict("records"):
            row = {k: source.get(k, "") for k in MANIFEST_FIELDS}
            row["document_id"] = document_id(row)
            if row["document_id"] in ids:
                raise ValueError("Duplicate document_id in manifest")
            ids.add(row["document_id"])
            started = time.monotonic()
            row.update(retrieval_date=utc_now(), file_hash="", page_count="", download_status="manual_required", download_reason="")
            temp = None
            try:
                parsed = urlsplit(row["source_url"])
                if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
                    raise ValueError("verified_https_source_required")
                if not truth(row["source_verified"]) or row["data_kind"] != "real":
                    raise ValueError("unverified_or_nonreal_source")
                cached = None if self.refresh else self.urls.get((row["source_url"], row["version"]))
                local = Path(row["local_path"])
                local = local if local.is_absolute() else self.root / local
                if cached and row["expected_file_hash"] and row["expected_file_hash"] != cached["file_hash"]:
                    cached = None
                if cached and row["local_path"] and local.is_file() and file_hash(local) != cached["file_hash"]:
                    cached = None
                if cached:
                    row.update({k: cached[k] for k in ["local_path", "file_hash", "page_count", "retrieval_date"]})
                    row["download_status"] = "cached"
                else:
                    import os
                    handle, temporary = tempfile.mkstemp(dir=self.raw, suffix=".part")
                    os.close(handle)
                    temp = Path(temporary)
                    if row["local_path"] and local.is_file():
                        shutil.copyfile(local, temp)
                    else:
                        if self.offline:
                            raise ValueError("offline_no_local_file_or_valid_cache")
                        if not truth(row["access_terms_reviewed"]):
                            raise ValueError("access_terms_not_reviewed")
                        self._robots_allowed(row["source_url"])
                        with self.session.get(row["source_url"], timeout=self.config["timeout_seconds"],
                                              allow_redirects=False, stream=True) as response:
                            response.raise_for_status()
                            if response.status_code != 200:
                                raise ValueError(f"redirect_or_unexpected_status_{response.status_code}")
                            size = 0
                            with temp.open("wb") as f:
                                for chunk in response.iter_content(16384):
                                    if time.monotonic()-started > self.config.get("max_download_seconds", 600):
                                        raise ValueError("download_transfer_time_budget_exceeded")
                                    size += len(chunk)
                                    if size > self.config["max_file_bytes"]:
                                        raise ValueError("file_too_large")
                                    f.write(chunk)
                    if temp.stat().st_size > self.config["max_file_bytes"]:
                        raise ValueError("file_too_large")
                    with temp.open("rb") as f:
                        if not f.read(1024).lstrip().startswith(b"%PDF-"):
                            raise ValueError("not_a_pdf_or_access_challenge")
                    with fitz.open(temp) as pdf:
                        if pdf.is_encrypted:
                            raise ValueError("encrypted_pdf_manual_required")
                        row["page_count"] = len(pdf)
                    digest = file_hash(temp)
                    if row["expected_file_hash"] and digest != row["expected_file_hash"]:
                        raise ValueError("expected_file_hash_mismatch")
                    destination = self.raw / f"{digest}.pdf"
                    if destination.exists():
                        if file_hash(destination) != digest:
                            raise ValueError("raw_cache_integrity_error")
                        temp.unlink()
                    else:
                        temp.replace(destination)
                    row.update(local_path=destination.relative_to(self.root).as_posix(), file_hash=digest, download_status="downloaded")
                    self.urls[(row["source_url"], row["version"])] = row.copy()
            except (OSError, ValueError, RuntimeError, requests.RequestException) as error:
                row["download_reason"] = str(error)
            finally:
                if temp is not None:
                    temp.unlink(missing_ok=True)
            row["download_seconds"] = time.monotonic() - started
            records.append(row)
        return pd.DataFrame(records, columns=METADATA_FIELDS)


def expected_reports(selected, project, metadata):
    """Expose reports never discovered, not only download failures."""
    years = sorted(set(project["feature_years"] + project["target_years"]))
    missing = []
    for ticker in selected.get("ticker", []):
        for year in years:
            for kind in project["required_report_types"]:
                matches = metadata[(metadata.ticker == ticker) & (metadata.fiscal_year.astype(str) == str(year)) &
                                   (metadata.document_type == kind)]
                if matches.empty:
                    missing.append(dict(ticker=ticker, fiscal_year=year, document_type=kind, reason="not_discovered", source_url=""))
                else:
                    for row in matches.to_dict("records"):
                        if row["download_status"] not in {"downloaded", "cached"}:
                            missing.append(dict(ticker=ticker, fiscal_year=year, document_type=kind,
                                                reason=row["download_reason"], source_url=row["source_url"]))
    return pd.DataFrame(missing, columns=["ticker", "fiscal_year", "document_type", "reason", "source_url"])
