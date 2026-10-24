"""Bounded public GETs with robots, TLS verification, cache and an auditable request ledger."""
from __future__ import annotations

import hashlib
import ipaddress
import json
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

import requests

from .common import atomic_json, file_hash, stable_id, utc_now
from .http_transport import configure_session

REQUEST_FIELDS = ["url", "final_url", "status", "reason", "http_status", "retrieved_at", "file_hash", "cache_hit", "bytes", "seconds", "tls_backend"]


def normalize_url(url, base=""):
    result = urlsplit(urljoin(base, str(url).strip()))
    if result.scheme.lower() != "https" or not result.hostname or result.username or result.password:
        raise ValueError("public_https_url_required")
    if result.hostname.lower() in {"localhost", "localhost.localdomain"}:
        raise ValueError("non_public_host")
    try:
        address = ipaddress.ip_address(result.hostname)
        if not address.is_global:
            raise ValueError("non_public_host")
    except ValueError as exc:
        if str(exc) == "non_public_host":
            raise
    if result.port not in {None, 443}:
        raise ValueError("unsupported_https_port")
    host = result.hostname.lower()
    return urlunsplit(("https", host, result.path or "/", result.query, ""))


def host_allowed(url, allowed_hosts):
    return urlsplit(url).hostname in {str(h).lower() for h in allowed_hosts}


@dataclass
class Page:
    url: str
    body: bytes
    content_type: str
    file_hash: str
    retrieved_at: str
    cache_hit: bool = False
    def text(self):
        # HTML parsers receive bytes and inspect charset. JSON/XML are normally UTF-8.
        return self.body.decode("utf-8-sig", errors="replace")


class DiscoveryClient:
    def __init__(self, root, source_config, config, offline=False, refresh=False, session=None):
        self.root, self.source_config, self.config = Path(root), source_config, config
        self.cache = self.root / "data" / "interim" / "discovery" / "http"
        self.offline, self.refresh = offline, refresh
        self.session = configure_session(source_config, root=self.root, session=session, minimum_backoff=1)
        self.robots, self.sitemaps, self.last_access = {}, {}, {}
        self.requests_used, self.ledger = 0, []

    def _wait(self, origin, delay=0):
        interval = max(self.source_config["min_interval_seconds"], delay)
        remaining = self.last_access.get(origin, 0) + interval - time.monotonic()
        if remaining > 0:
            time.sleep(remaining)
        self.last_access[origin] = time.monotonic()

    def _network(self, url, limit, headers=None):
        if self.requests_used >= self.config["max_requests"]:
            raise ValueError("request_budget_exhausted")
        self.requests_used += 1
        with self.session.get(url, timeout=self.source_config["timeout_seconds"], allow_redirects=False,
                              stream=True, headers=headers or {}) as response:
            code = response.status_code
            if code in {301, 302, 303, 307, 308}:
                return code, response.headers, b""
            chunks, size = [], 0
            for chunk in response.iter_content(65536):
                size += len(chunk)
                if size > limit:
                    raise ValueError("response_too_large")
                chunks.append(chunk)
            return code, response.headers, b"".join(chunks)

    def _robots(self, url):
        p = urlsplit(url)
        origin = f"{p.scheme}://{p.netloc}"
        if origin not in self.robots:
            self._wait(origin)
            code, _, body = self._network(origin + "/robots.txt", 524288)
            if code == 404:
                lines = ["User-agent: *", "Allow: /"]
            elif code == 200:
                lines = body.decode("utf-8-sig", errors="replace").splitlines()
                if b"<html" in body[:1000].lower():
                    raise ValueError("robots_returned_html_or_challenge")
            else:
                raise ValueError(f"robots_unavailable_http_{code}")
            robot = RobotFileParser()
            robot.parse(lines)
            self.robots[origin] = robot
            self.sitemaps[origin] = robot.site_maps() or []
        robot = self.robots[origin]
        if not robot.can_fetch(self.source_config["user_agent"], url):
            raise ValueError("robots_disallowed")
        self._wait(origin, robot.crawl_delay(self.source_config["user_agent"]) or robot.crawl_delay("*") or 0)

    def fetch(self, url, allowed_hosts, probe=False):
        start = time.monotonic()
        initial, final = str(url), str(url)
        entry = dict.fromkeys(REQUEST_FIELDS, "")
        entry.update(url=initial, status="failed", cache_hit=False, retrieved_at=utc_now(), tls_backend=self.session.pilot30_tls_backend)
        try:
            final = normalize_url(url)
            if not host_allowed(final, allowed_hosts):
                raise ValueError("host_outside_crawl_boundary")
            key = stable_id(final, "pdf_probe" if probe else "page")
            meta_path, body_path = self.cache / f"{key}.json", self.cache / f"{key}.bin"
            if not self.refresh and meta_path.exists() and body_path.exists():
                info = json.loads(meta_path.read_text(encoding="utf-8"))
                valid_age = time.time() - float(info["saved_epoch"]) <= self.config["cache_ttl_hours"]*3600
                if (valid_age or self.offline) and file_hash(body_path) == info["file_hash"] and host_allowed(info["final_url"], allowed_hosts):
                    page = Page(info["final_url"], body_path.read_bytes(), info["content_type"], info["file_hash"], info["retrieved_at"], True)
                    entry.update(final_url=page.url, status="cached", file_hash=page.file_hash, bytes=len(page.body), cache_hit=True)
                    return page
            if self.offline:
                raise ValueError("offline_cache_miss_or_expired_review_required")
            for hop in range(self.config["max_redirects"] + 1):
                self._robots(final)
                if probe:
                    # A bounded partial fetch is NOT a full PDF download or a content hash of that PDF.
                    self.requests_used += 1
                    if self.requests_used > self.config["max_requests"]:
                        raise ValueError("request_budget_exhausted")
                    with self.session.get(final, timeout=self.source_config["timeout_seconds"], allow_redirects=False,
                                          stream=True, headers={"Range": "bytes=0-4095"}) as response:
                        code, headers = response.status_code, response.headers
                        body = next(response.iter_content(4096), b"")[:4096] if code in {200, 206} else b""
                else:
                    code, headers, body = self._network(final, self.config["max_html_bytes"])
                entry["http_status"] = code
                if code not in {301, 302, 303, 307, 308}:
                    break
                if hop == self.config["max_redirects"]:
                    raise ValueError("redirect_limit")
                destination = normalize_url(headers.get("Location", ""), final)
                if not headers.get("Location") or not host_allowed(destination, allowed_hosts):
                    raise ValueError("redirect_outside_crawl_boundary")
                final = destination
            if code not in ({200, 206} if probe else {200}):
                raise ValueError(f"http_{code}")
            if probe and not body.lstrip().startswith(b"%PDF-"):
                raise ValueError("pdf_header_not_confirmed")
            content_type = headers.get("Content-Type", "").lower()
            if not probe and (body.lstrip().startswith(b"%PDF-") or "application/pdf" in content_type):
                raise ValueError("pdf_resource_use_header_probe_or_collector")
            if not probe and any(token in body[:20000].lower() for token in [b"cf-chl-", b"verify you are human", b"captcha-container"]):
                raise ValueError("access_challenge_manual_required")
            digest = hashlib.sha256(body).hexdigest()
            page = Page(final, body, content_type, digest, utc_now())
            self.cache.mkdir(parents=True, exist_ok=True)
            blob = self.cache / f"{digest}.body"
            if not blob.exists():
                blob.write_bytes(body)
            # URL cache is replaceable; immutable snapshots are retained separately for provenance.
            body_path.write_bytes(body)
            atomic_json(dict(final_url=final, file_hash=digest, content_type=content_type, retrieved_at=page.retrieved_at,
                             saved_epoch=time.time(), snapshot_path=blob.relative_to(self.root).as_posix()), meta_path)
            entry.update(final_url=final, status="ok", file_hash=digest, bytes=len(body))
            return page
        except (ValueError, OSError, json.JSONDecodeError, requests.RequestException) as exc:
            entry.update(final_url=final, reason=str(exc))
            return None
        finally:
            entry["seconds"] = time.monotonic()-start
            self.ledger.append(entry)
