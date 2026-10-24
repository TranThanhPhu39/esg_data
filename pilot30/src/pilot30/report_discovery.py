"""Bounded issuer-site crawling: PDF links, article pages, pagination and sitemaps."""
from __future__ import annotations

import json
import re
from collections import deque
from pathlib import PurePosixPath
from urllib.parse import parse_qs, unquote, urljoin, urlsplit
from xml.etree import ElementTree

import pandas as pd
from bs4 import BeautifulSoup

from .common import stable_id, truth
from .company_discovery import valid_ticker
from .discovery_http import host_allowed, normalize_url
from .financial_extractor import fold

REPORT_FIELDS = ["candidate_id", "ticker", "company_name", "document_type", "fiscal_year", "year_evidence", "report_scope",
                 "audited_hint", "title", "source_url", "discovered_on_url", "source_snapshot_hash", "retrieved_at",
                 "publication_date", "publication_date_evidence", "publication_date_source_url", "pdf_status",
                 "identity_status", "classification_reason", "verification_status", "conflicts", "alternate_evidence"]
CRAWL_FIELDS = ["ticker", "seed_url", "status", "pages_visited", "report_candidates", "reason"]


def link_title(anchor):
    return anchor.get_text(" ", strip=True) or anchor.get("title", "") or anchor.get("aria-label", "") or " ".join(
        image.get("alt", "") for image in anchor.find_all("img"))


def classify_report(title, url, context=""):
    filename = unquote(PurePosixPath(urlsplit(url).path).name)
    # Opaque storage IDs can contain digit groups such as "2045". They do not
    # provide a report year, unlike a descriptive report filename.
    if re.fullmatch(r"(?:[a-fA-F0-9]{32}|[a-fA-F0-9]{64}|[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12})\.pdf", filename, re.I):
        filename = ""
    primary = fold(title).replace("_", " ").replace("-", " ")
    secondary = fold(filename).replace("_", " ").replace("-", " ")
    combined = primary + " " + secondary
    quarterly = bool(re.search(r"\b(quy|q[1-4]|quarter(?:ly)?|ban nien|6 thang|9 thang|semi annual|interim)\b|\bquy\s*[1-4ivx]", combined))
    annual = any(word in combined for word in ["bao cao thuong nien", "bao cao tai chinh thuong nien", "annual report", "bctn"])
    sustainability = any(word in combined for word in ["phat trien ben vung", "sustainability report", "esg report", "bao cao esg"])
    governance = any(word in combined for word in ["bao cao quan tri", "tinh hinh quan tri", "governance report"])
    financial = any(word in combined for word in ["bao cao tai chinh", "financial statement", "bctc"])
    audited = any(word in combined for word in ["kiem toan", "audited"])
    if sustainability:
        kind = "sustainability"
    elif annual:
        kind = "annual"
    elif governance:
        kind = "governance_interim" if quarterly else "governance"
    elif financial:
        kind = "interim_financial" if quarterly else ("audited_financial" if audited else "financial_unconfirmed")
    else:
        kind = "unclassified"
    # Never infer fiscal year from publication URL directories, upload dates or crawl dates.
    # Issuer archives append publication dates to report labels, and CDN names
    # often start with a full upload date. Keep the original evidence, but do
    # not mistake those dates for fiscal years or a conflicting report year.
    def report_years(text):
        text = re.sub(r"(?<!\d)(?:0?[1-9]|[12]\d|3[01])[/. -](?:0?[1-9]|1[0-2])[/. -]20\d{2}(?!\d)", " ", text)
        text = re.sub(r"(?<!\d)20\d{2}[/. -](?:0?[1-9]|1[0-2])[/. -](?:0?[1-9]|[12]\d|3[01])(?!\d)", " ", text)
        return set(re.findall(r"(?<!\d)(20\d{2})(?!\d)", text))
    title_years = report_years(primary)
    file_years = report_years(secondary)
    years = title_years or file_years
    year = next(iter(years)) if len(years) == 1 else ""
    source = "title" if title_years else "filename" if file_years else "unknown"
    if len(years) > 1:
        source = "ambiguous_years"
    # Conflicting explicit title/filename years remain unresolved.
    if title_years and file_years and title_years != file_years:
        year, source = "", "title_filename_year_conflict"
    scope = "consolidated" if any(w in combined for w in ["hop nhat", "consolidated"]) else (
        "standalone" if any(w in combined for w in ["rieng le", "standalone", "separate financial"]) or re.search(r"\brieng\b", combined) else "unknown")
    return dict(document_type=kind, fiscal_year=year, year_evidence=source, report_scope=scope, audited_hint=audited,
                classification_reason=f"text_rules;year={source};quarterly={quarterly}")


def _local_context(anchor, soup):
    # Keep the nearest article/card. Do not attach every heading/year on an archive page to every PDF.
    for parent in list(anchor.parents)[:9]:
        headings = parent.find_all(["h1", "h2", "h3", "h4"])
        pdfs = parent.find_all("a", href=re.compile(r"\.pdf(?:$|[?#])", re.I))
        if len(headings) == 1 and len(pdfs) <= 2:
            return parent
    node = anchor.find_parent(["article", "li", "tr"])
    if node is None:
        node = anchor.find_parent(class_=re.compile(r"(?:^|[-_\s])(card|post|item)(?:[-_\s]|$)", re.I))
    if node is None:
        single = soup.find("article")
        if single is not None and len(soup.find_all("article")) == 1:
            node = single
    return node


def _publication(node, soup):
    tags = node.find_all("time") if node else []
    for tag in tags:
        raw = tag.get("datetime", "")
        if re.match(r"^\d{4}-\d{2}-\d{2}", raw):
            value = pd.to_datetime(raw, errors="coerce", utc=True)
            if pd.notna(value):
                return value.date().isoformat(), str(tag)[:600]
    # Article-level meta only on a single article page, not an archive/listing.
    if len(soup.find_all("article")) <= 1:
        meta = soup.find("meta", attrs={"property": "article:published_time"})
        if meta and re.match(r"^\d{4}-\d{2}-\d{2}", meta.get("content", "")):
            value = pd.to_datetime(meta["content"], errors="coerce", utc=True)
            if pd.notna(value):
                return value.date().isoformat(), str(meta)
    return "", ""


def document_base(soup, page_url):
    base = soup.find("base", href=True)
    if base:
        try:
            return normalize_url(base["href"], page_url)
        except ValueError:
            pass
    return page_url


def extract_report_links(page, ticker, company_name="", desired_years=None):
    soup = BeautifulSoup(page.body, "html.parser")
    base_url = document_base(soup, page.url)
    records = []
    elements = soup.find_all("a", href=True) + soup.find_all(["iframe", "embed"], src=True) + soup.find_all("object", data=True)
    for anchor in elements:
        try:
            url = normalize_url(anchor.get("href") or anchor.get("src") or anchor.get("data"), base_url)
            query = parse_qs(urlsplit(url).query)
            for key in ["url", "file"]:
                nested = query.get(key, [""])[0]
                if nested and re.search(r"\.pdf(?:$|[?#])", nested, re.I):
                    url = normalize_url(nested, base_url)
                    break
        except ValueError:
            continue
        pdf_link = bool(re.search(r"\.pdf(?:$|[?#])", url, re.I)) or anchor.get("type", "").lower() == "application/pdf"
        if not pdf_link:
            continue
        title = link_title(anchor)
        node = _local_context(anchor, soup)
        heading = node.find(["h1", "h2", "h3", "h4"]) if node else soup.find("h1")
        tokens = set(fold(title).split())
        generic_title = bool(tokens) and tokens <= {"tai", "ve", "download", "xem", "view", "pdf", "chi", "tiet", "file"}
        if not title or generic_title:
            if heading:
                title = heading.get_text(" ", strip=True)
        title = title or unquote(PurePosixPath(urlsplit(url).path).name)
        classification = classify_report(title, url)
        if classification["document_type"] == "unclassified":
            continue
        # Keep unresolved year/type for review, but never turn an out-of-range year into a requested year.
        if desired_years and classification["fiscal_year"] and int(classification["fiscal_year"]) not in desired_years:
            continue
        publication, date_evidence = _publication(node, soup)
        identity = "issuer_seed_context_unverified"
        # A different, explicit ticker in a filename cannot be silently attributed to the seed issuer.
        tokens = re.findall(r"(?<![A-Za-z0-9])([A-Z]{3,4})(?![A-Za-z0-9])", unquote(urlsplit(url).path))
        excluded_acronyms = {"BCTC", "BCTN", "ESG", "PDF", "VND", "HNX", "HOSE", "IFRS", "VAS"}
        apparent_symbols = set(tokens)-excluded_acronyms
        if apparent_symbols and ticker not in apparent_symbols:
            identity = "possible_other_issuer_review_required"
        records.append(dict(candidate_id=stable_id("report", ticker, url, classification["document_type"], classification["fiscal_year"], page.file_hash),
                            ticker=ticker, company_name=company_name, **classification, title=title, source_url=url,
                            discovered_on_url=page.url, source_snapshot_hash=page.file_hash, retrieved_at=page.retrieved_at,
                            publication_date=publication, publication_date_evidence=date_evidence,
                            publication_date_source_url=page.url if publication else "", pdf_status="link_discovered_not_fetched",
                            identity_status=identity, verification_status="candidate"))
    return records, soup


def relevant_link(url, text, config):
    value = fold(unquote(url) + " " + text)
    return any(fold(word).replace("_", "-") in value.replace("_", "-") for word in config["report_keywords"])


def consolidate_reports(records):
    """One issuer/URL record, retaining every conflicting page/title rather than counting duplicates."""
    grouped = {}
    for record in records:
        grouped.setdefault((record["ticker"], record["source_url"]), []).append(record)
    result = []
    for (_, url), evidence in grouped.items():
        row = max(evidence, key=lambda r: (r["year_evidence"] == "title", len(r["title"]))).copy()
        conflicts = []
        for field, unresolved in [("document_type", "ambiguous"), ("fiscal_year", ""), ("report_scope", "unknown"), ("publication_date", "")]:
            values = {str(r[field]) for r in evidence if str(r[field]) not in {"", "unknown", "unclassified"}}
            if len(values) > 1:
                row[field] = unresolved
                conflicts.append(field)
                if field == "fiscal_year":
                    row["year_evidence"] = "conflicting_page_contexts"
                if field == "publication_date":
                    row["publication_date_evidence"] = row["publication_date_source_url"] = ""
        details = sorted(set(json.dumps({k:r.get(k, "") for k in ["discovered_on_url", "source_snapshot_hash", "title", "document_type", "fiscal_year", "report_scope", "publication_date"]},
                                       ensure_ascii=False, sort_keys=True) for r in evidence))
        row["alternate_evidence"] = "[" + ",".join(details) + "]"
        row["conflicts"] = ";".join(conflicts)
        row["candidate_id"] = stable_id("report_aggregate", row["ticker"], url, row["alternate_evidence"])
        if conflicts:
            row["classification_reason"] += ";conflicting_contexts_require_review"
        if any(r["pdf_status"] == "pdf_header_confirmed" for r in evidence):
            row["pdf_status"] = "pdf_header_confirmed"
        result.append(row)
    return result


def issuer_links(page):
    """Issuer websites found on an exchange profile; association still needs review."""
    soup = BeautifulSoup(page.body, "html.parser")
    base_url = document_base(soup, page.url)
    links = []
    for anchor in soup.find_all("a", href=True):
        context = fold(anchor.get_text(" ", strip=True) + " " + (anchor.parent.get_text(" ", strip=True)[:400] if anchor.parent else ""))
        if "website" in context or "trang web" in context:
            try:
                url = normalize_url(anchor["href"], base_url)
                if urlsplit(url).hostname != urlsplit(page.url).hostname:
                    links.append(url)
            except ValueError:
                pass
    return list(dict.fromkeys(links))


def crawl_reports(client, companies, seeds, config, years, tickers=None, limit=None, start_urls=None, probe=False):
    records, statuses = [], []
    companies = companies.copy()
    if tickers:
        companies = companies[companies.ticker.isin(tickers)]
        # An explicitly supplied ticker+start URL is useful before a directory is complete.
        if start_urls:
            for ticker in tickers:
                if ticker not in set(companies.ticker):
                    companies = pd.concat([companies, pd.DataFrame([dict(ticker=ticker, company_name="", profile_url="", website_url="")])], ignore_index=True)
    companies = companies.drop_duplicates("ticker").sort_values("ticker").head(limit or config["max_companies"])
    if start_urls and (not tickers or len(tickers) != 1):
        raise ValueError("--start-url requires exactly one explicit --tickers value to avoid wrong issuer attribution")
    for company in companies.to_dict("records"):
        ticker = company["ticker"]
        if not valid_ticker(ticker):
            continue
        issuer_seeds = seeds[seeds.ticker == ticker] if len(seeds) else seeds
        urls = [company.get("profile_url", ""), company.get("website_url", "")]
        urls += issuer_seeds.seed_url.tolist() if "seed_url" in issuer_seeds else []
        urls += start_urls or []
        urls = list(dict.fromkeys(u for u in urls if isinstance(u, str) and u))
        hosts = {urlsplit(u).hostname for u in urls if urlsplit(u).scheme == "https"}
        # Additional attachment/CDN hosts come only from explicit seed configuration.
        for value in issuer_seeds.get("allowed_attachment_hosts", []):
            hosts.update(filter(None, str(value).lower().split(";")))
        queue, visited, company_records, sitemaps_seen = deque((u, 0) for u in urls), set(), [], set()
        reasons = []
        if not urls:
            reasons.append("issuer_website_or_profile_not_found")
        while queue and len(visited) < config["max_pages_per_company"]:
            url, depth = queue.popleft()
            if url in visited or depth > config["max_depth"]:
                continue
            visited.add(url)
            page = client.fetch(url, hosts)
            if page is None:
                reasons.append(client.ledger[-1]["reason"])
                continue
            if "xml" in page.content_type or page.body.lstrip().startswith(b"<?xml"):
                try:
                    tree = ElementTree.fromstring(page.body)
                    locs = [str(e.text or "").strip() for e in tree.iter() if e.tag.split("}")[-1] == "loc"]
                    for loc in locs:
                        try:
                            candidate = normalize_url(loc, page.url)
                        except ValueError:
                            continue
                        if not host_allowed(candidate, hosts):
                            continue
                        is_sitemap = urlsplit(candidate).path.endswith(".xml")
                        if is_sitemap and len(sitemaps_seen) < config["max_sitemaps_per_company"]:
                            sitemaps_seen.add(candidate)
                            queue.append((candidate, depth+1))
                        elif relevant_link(candidate, "", config) and not urlsplit(candidate).path.lower().endswith(".pdf"):
                            queue.append((candidate, depth+1))
                except ElementTree.ParseError:
                    reasons.append("sitemap_parse_error")
                continue
            found, soup = extract_report_links(page, ticker, company.get("company_name", ""), set(years))
            base_url = document_base(soup, page.url)
            for record in found:
                if probe or config.get("probe_pdf_headers"):
                    # Explicit outgoing PDF links may use a CDN. Probe only that one linked URL;
                    # do not add its host to the HTML crawl frontier.
                    target_hosts = hosts | {urlsplit(record["source_url"]).hostname}
                    pdf = client.fetch(record["source_url"], target_hosts, probe=True)
                    record["pdf_status"] = "pdf_header_confirmed" if pdf else "pdf_probe_failed: " + client.ledger[-1]["reason"]
                    if pdf:
                        record["source_url"] = pdf.url
                company_records.append(record)
            # A profile may expose the official issuer website. That exact outbound link
            # expands the boundary; arbitrary external article links never do.
            if url == company.get("profile_url"):
                for issuer_url in issuer_links(page):
                    hosts.add(urlsplit(issuer_url).hostname)
                    queue.append((issuer_url, depth+1))
            frontier = []
            for anchor in soup.find_all("a", href=True):
                try:
                    link = normalize_url(anchor["href"], base_url)
                except ValueError:
                    continue
                if not host_allowed(link, hosts) or link in visited or re.search(r"\.(pdf|zip|xlsx?|docx?|jpe?g|png|mp4)(?:$|[?])", link, re.I):
                    continue
                title = link_title(anchor)
                is_next = "next" in (anchor.get("rel") or []) or fold(title) in {"next", "tiep", "sau", ">", "»"}
                if relevant_link(link, title, config) or is_next:
                    # Prioritize report detail pages for requested fiscal years over generic navigation.
                    priority = int(any(str(year) in link+title for year in years))*2 + int(is_next)
                    frontier.append((priority, link))
            for _, link in sorted(set(frontier), key=lambda pair: (-pair[0], pair[1])):
                queue.append((link, depth+1))
            origin = f"https://{urlsplit(page.url).netloc}"
            for sitemap in client.sitemaps.get(origin, []):
                if len(sitemaps_seen) >= config["max_sitemaps_per_company"]:
                    break
                try:
                    sitemap = normalize_url(sitemap)
                    if host_allowed(sitemap, hosts) and sitemap not in sitemaps_seen:
                        sitemaps_seen.add(sitemap)
                        queue.append((sitemap, depth+1))
                except ValueError:
                    pass
        if queue:
            reasons.append("page_budget_reached")
        deduped = consolidate_reports(company_records)
        records.extend(deduped)
        statuses.append(dict(ticker=ticker, seed_url=";".join(urls), status="candidates_found" if deduped else "no_candidate_yet",
                             pages_visited=len(visited), report_candidates=len(deduped), reason=";".join(dict.fromkeys(reasons))))
    return pd.DataFrame(records, columns=REPORT_FIELDS), pd.DataFrame(statuses, columns=CRAWL_FIELDS)
