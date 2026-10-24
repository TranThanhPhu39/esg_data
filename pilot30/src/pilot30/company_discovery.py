"""Exchange directory adapters. Discovered identities are candidates, not a historical sample."""
from __future__ import annotations

import json
import re
from collections import deque
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import pandas as pd
from bs4 import BeautifulSoup

from .common import stable_id
from .discovery_http import host_allowed, normalize_url
from .financial_extractor import fold

COMPANY_FIELDS = ["candidate_id", "ticker", "company_name", "exchange", "industry_raw", "industry_code", "listing_date",
                  "first_trading_date", "delisting_date", "last_trading_date", "listing_status", "profile_url", "website_url",
                  "source_id", "source_url", "source_snapshot_hash", "retrieved_at", "parser", "field_evidence",
                  "financial_sector_hint", "verification_status"]
SOURCE_FIELDS = ["source_id", "exchange", "source_url", "status", "pages_fetched", "candidate_rows", "reported_total",
                 "pagination_complete", "historical_frame_complete", "reason"]
HEADERS = {
    "ticker": ["ma ck", "ma chung khoan", "ma co phieu", "stock code", "ticker", "symbol", "code"],
    "company_name": ["ten to chuc phat hanh", "ten doanh nghiep", "ten cong ty", "ten to chuc niem yet", "company name", "name"],
    "industry_raw": ["nganh", "nganh nghe", "sector", "industry"],
    "listing_date": ["ngay niem yet", "listing date"],
    "first_trading_date": ["ngay gd dau tien", "ngay giao dich dau tien", "first trading date"],
    "delisting_date": ["ngay huy niem yet", "delisting date"],
    "last_trading_date": ["ngay gd cuoi cung", "ngay giao dich cuoi cung", "last trading date"],
    "listing_status": ["tinh trang chung khoan", "trang thai", "listing status"],
}


def valid_ticker(value):
    return bool(re.fullmatch(r"[A-Z][A-Z0-9]{2,4}", str(value)))


def normalized_header(value):
    return re.sub(r"\s+", " ", fold(value).replace("\n", " ")).strip(" .:")


def source_date(value):
    value = str(value).strip()
    if not value:
        return ""
    # Exchange tables use day/month/year, not US month/day/year.
    for pattern in [r"\d{2}/\d{2}/\d{4}", r"\d{4}-\d{2}-\d{2}(?:T.*)?"]:
        if re.fullmatch(pattern, value):
            parsed = pd.to_datetime(value, dayfirst="/" in value, errors="coerce", utc=True)
            return "" if pd.isna(parsed) else parsed.date().isoformat()
    return ""


def _record(values, page, source, parser, evidence):
    row = dict.fromkeys(COMPANY_FIELDS, "")
    row.update(values)
    row.update(source_id=source["id"], source_url=page.url, source_snapshot_hash=page.file_hash,
               retrieved_at=page.retrieved_at, parser=parser, field_evidence=json.dumps(evidence, ensure_ascii=False),
               verification_status="candidate")
    row["exchange"] = values.get("exchange") or source["exchange"]
    row["listing_status"] = values.get("listing_status") or source.get("listing_status", "unknown")
    row["financial_sector_hint"] = "financial" if any(k in fold(row["industry_raw"] + " " + row["company_name"])
        for k in ["tai chinh", "ngan hang", "bao hiem", "chung khoan", "bank", "insurance", "securities"]) else "unknown"
    row["candidate_id"] = stable_id("company", row["ticker"], row["exchange"], row["listing_status"], page.url, page.file_hash)
    return row


def parse_company_html(page, source):
    soup = BeautifulSoup(page.body, "html.parser")
    records, seen = [], set()
    for table in soup.find_all("table"):
        rows = table.find_all("tr")
        header_index, columns = None, {}
        for index, tr in enumerate(rows[:5]):
            headings = [normalized_header(c.get_text(" ", strip=True)) for c in tr.find_all(["th", "td"], recursive=False)]
            mapped = {field: i for i, header in enumerate(headings) for field, aliases in HEADERS.items() if header in aliases}
            if "ticker" in mapped and "company_name" in mapped:
                header_index, columns = index, mapped
                break
        if header_index is None:
            continue
        for tr in rows[header_index+1:]:
            cells = tr.find_all(["td", "th"], recursive=False)
            if not cells or max(columns.values()) >= len(cells):
                continue
            values = {field: cells[index].get_text(" ", strip=True) for field, index in columns.items()}
            values["ticker"] = values["ticker"].strip().upper()
            if not valid_ticker(values["ticker"]) or not values["company_name"]:
                continue
            evidence = {field: {"raw": value, "column": columns[field]+1, "status": "candidate"} for field,value in values.items()}
            for field in ["listing_date", "first_trading_date", "delisting_date", "last_trading_date"]:
                if field in values:
                    values[field] = source_date(values[field])
            for field in ["ticker", "company_name"]:
                anchor = cells[columns[field]].find("a", href=True)
                if anchor:
                    try:
                        profile = normalize_url(anchor["href"], page.url)
                        if host_allowed(profile, source["allowed_hosts"]):
                            values["profile_url"] = profile
                    except ValueError:
                        pass
            record = _record(values, page, source, "html_table", evidence)
            if record["candidate_id"] not in seen:
                records.append(record)
                seen.add(record["candidate_id"])
    # Many HNX pages publish the full identity dropdown but only one table page.
    # Keep it as a distinct evidence method; do not claim the entire table was paginated.
    existing = {r["ticker"] for r in records}
    # The delisting page reuses the CURRENT issuer search dropdown. It is not
    # evidence that every dropdown issuer has been delisted.
    options = soup.select("select option") if source.get("listing_status") != "delisted" else []
    for option in options:
        match = re.fullmatch(r"([A-Z][A-Z0-9]{2,4})\s*[-–]\s*(.{5,})", option.get_text(" ", strip=True))
        if match and match[1] not in existing:
            records.append(_record(dict(ticker=match[1], company_name=match[2], listing_status="directory_identity_unconfirmed"), page, source, "identity_dropdown",
                                   {"ticker": match[1], "company_name": match[2], "status": "candidate"}))
            existing.add(match[1])
    links = []
    for a in soup.find_all("a", href=True):
        label = fold(a.get_text(" ", strip=True))
        if a.get("rel") and "next" in a["rel"] or label in {"next", "tiep", "sau", ">", "»"} or (label.isdigit() and any(k in a["href"].lower() for k in ["page=", "pageindex=", "page/"])):
            try:
                link = normalize_url(a["href"], page.url)
                if host_allowed(link, source["allowed_hosts"]) and link != page.url:
                    links.append(link)
            except ValueError:
                pass
    total = re.search(r"tong so\s*([\d.,]+)\s*ban ghi", fold(soup.get_text(" ", strip=True)))
    total = int(re.sub(r"\D", "", total[1])) if total else None
    return records, list(dict.fromkeys(links)), total


def json_path(data, path):
    for key in str(path).split(".") if path else []:
        data = data.get(key) if isinstance(data, dict) else None
    return data


def parse_company_json(page, source):
    data = json.loads(page.body)
    items = json_path(data, source["records_path"])
    if not isinstance(items, list):
        raise ValueError("json_records_schema_changed")
    records = []
    for item in items:
        values = {field: json_path(item, path) for field,path in source["columns"].items()}
        values = {key: str(value).strip() for key,value in values.items() if value is not None}
        values["ticker"] = values.get("ticker", "").upper()
        if not valid_ticker(values["ticker"]) or not values.get("company_name"):
            continue
        if values.get("exchange", source["exchange"]) not in {"HOSE", "HNX"}:
            continue
        for field in ["listing_date", "first_trading_date", "delisting_date", "last_trading_date"]:
            if field in values:
                if source.get("date_formats", {}).get(field) == "unix_seconds":
                    raw_epoch = pd.to_numeric(values[field], errors="coerce")
                    converted = pd.to_datetime(raw_epoch, unit="s", errors="coerce", utc=True) if pd.notna(raw_epoch) and raw_epoch > 0 else pd.NaT
                    values[field] = converted.date().isoformat() if pd.notna(converted) else ""
                else:
                    values[field] = source_date(values[field])
        if values.get("website_url"):
            # The host is supplied by the directory; HTTPS is merely a crawl candidate
            # until fetched with a valid certificate, not an invented report URL.
            website = values["website_url"]
            if "://" not in website:
                website = "https://" + website
            try:
                values["website_url"] = normalize_url(website)
            except ValueError:
                values["website_url"] = ""
        if not values.get("profile_url") and source.get("profile_url_template"):
            public_id = json_path(item, source.get("profile_id_path", "id"))
            if public_id is not None:
                values["profile_url"] = source["profile_url_template"].format(ticker=values["ticker"], id=public_id)
        records.append(_record(values, page, source, "json_records", {"paths": source["columns"], "raw": item}))
    total = json_path(data, source.get("total_path", ""))
    total = int(total) if isinstance(total, (int, float)) else None
    links = []
    pagination = source.get("pagination", {})
    if pagination:
        query = dict(parse_qsl(urlsplit(page.url).query))
        param, size_param = pagination["page_param"], pagination["size_param"]
        index, size = int(query.get(param, 1)), int(query.get(size_param, 30))
        if items and (index*size < total if total is not None else len(items) >= size):
            query[param] = str(index+1)
            parsed = urlsplit(page.url)
            links.append(urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(query), "")))
    return records, links, total


def discover_companies(client, config, source_ids=None, max_pages=None):
    records, statuses = [], []
    for source in config["company_sources"]:
        if not source.get("enabled", True) or source_ids and source["id"] not in source_ids:
            continue
        status = dict(source_id=source["id"], exchange=source["exchange"], source_url=source["url"], status="unavailable",
                      pages_fetched=0, candidate_rows=0, reported_total=None, pagination_complete=False,
                      historical_frame_complete=False, reason="")
        queue, visited, source_records, totals = deque([source["url"]]), set(), [], []
        while queue and len(visited) < (max_pages or config["max_pages_per_source"]):
            url = queue.popleft()
            if url in visited:
                continue
            visited.add(url)
            page = client.fetch(url, source["allowed_hosts"])
            if page is None:
                status["reason"] = client.ledger[-1]["reason"]
                continue
            status["pages_fetched"] += 1
            try:
                parser = parse_company_json if source["adapter"] == "json_records" else parse_company_html
                rows, next_links, total = parser(page, source)
                source_records.extend(rows)
                if total is not None:
                    totals.append(total)
                queue.extend(link for link in next_links if link not in visited)
            except (ValueError, TypeError, KeyError) as exc:
                status["reason"] = f"parse_error: {exc}"
        unique = {r["ticker"] for r in source_records}
        status["candidate_rows"] = len(unique)
        status["reported_total"] = max(totals) if totals else None
        # Total metadata is needed to claim complete pagination; no total means unknown.
        detailed = {r["ticker"] for r in source_records if r["parser"] != "identity_dropdown"}
        status["pagination_complete"] = bool(totals and len(detailed) == max(totals) and not queue and not status["reason"])
        if source_records:
            status["status"] = "parsed" if status["pagination_complete"] else "partial"
            if not status["reason"] and not status["pagination_complete"]:
                status["reason"] = "pagination_or_directory_coverage_not_confirmed"
                if len(detailed) < len(unique):
                    status["reason"] += ";identity_dropdown_does_not_replace_table_pagination"
        elif status["pages_fetched"] and not status["reason"]:
            status.update(status="no_parseable_directory", reason="javascript_rendering_or_schema_change_or_empty_directory")
        if queue:
            status["reason"] += ";page_budget_reached"
        records.extend(source_records)
        statuses.append(status)
    frame = pd.DataFrame(records, columns=COMPANY_FIELDS)
    return frame.drop_duplicates("candidate_id"), pd.DataFrame(statuses, columns=SOURCE_FIELDS)
