"""Discovery orchestration and explicit, non-destructive promotion of reviewed candidates."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from .common import atomic_csv, atomic_json, date, file_hash, load_config, read_table, truth, utc_now
from .company_discovery import COMPANY_FIELDS, SOURCE_FIELDS, discover_companies
from .discovery_http import DiscoveryClient, REQUEST_FIELDS
from .report_collector import MANIFEST_FIELDS, document_id
from .report_discovery import CRAWL_FIELDS, REPORT_FIELDS, crawl_reports
from .sample_frame import INPUT_FIELDS, PROVENANCE_FIELDS

SEED_FIELDS = ["ticker", "seed_url", "allowed_attachment_hosts", "identity_source_url", "notes"]
DISCOVERY_REVIEW_FIELDS = ["candidate_type", "candidate_id", "status", "confirmed_fields", "overrides_json", "reviewer", "reviewed_at", "notes"]


class Discovery:
    def __init__(self, pipeline, timeout=None, retries=None):
        self.pipeline = pipeline
        self.root = pipeline.root
        self.config = load_config(self.root, "discovery")
        network = pipeline.sources.copy()
        if timeout is not None:
            network["timeout_seconds"] = timeout
        if retries is not None:
            network["retries"] = retries
        self.client = DiscoveryClient(self.root, network, self.config, offline=pipeline.offline, refresh=pipeline.refresh)
        self.folder = self.root / "data" / "interim" / "discovery"
        self.out = self.root / "outputs" / "discovery"
        self._ledger_cursor = 0
        self._transaction_cursor = 0

    def save(self, name, frame):
        self.folder.mkdir(parents=True, exist_ok=True)
        self.out.mkdir(parents=True, exist_ok=True)
        # Preserve each source observation; latest views may be regenerated without losing provenance.
        archive = self.folder / f"{name}_history.csv"
        old = read_table(archive, frame.columns.tolist())
        if name == "company_candidates" and len(old):
            invalid = (old.parser == "identity_dropdown") & (old.listing_status != "directory_identity_unconfirmed")
            if invalid.any():
                rejected = old[invalid].copy()
                rejected["rejection_reason"] = "search_dropdown_does_not_establish_listing_status"
                rejected_path = self.folder / "company_candidates_rejected_history.csv"
                previous = read_table(rejected_path, rejected.columns.tolist())
                atomic_csv(pd.concat([previous, rejected], ignore_index=True).drop_duplicates("candidate_id", keep="last"), rejected_path)
                old = old[~invalid]
        keys = ["candidate_id"] if "candidate_id" in frame else None
        merged = pd.concat([old, frame], ignore_index=True)
        merged = merged.drop_duplicates(keys, keep="last") if keys else merged.drop_duplicates()
        atomic_csv(merged, archive)
        atomic_csv(frame, self.folder / f"{name}.csv")
        atomic_csv(frame, self.out / f"{name}.csv")

    def finish(self, task, details):
        self.out.mkdir(parents=True, exist_ok=True)
        requests = pd.DataFrame(self.client.ledger[self._ledger_cursor:], columns=REQUEST_FIELDS)
        atomic_csv(requests, self.out / f"{task}_requests.csv")
        state = dict(task=task, generated_at=utc_now(), offline=self.client.offline,
                     network_transactions=self.client.requests_used-self._transaction_cursor, historical_frame_complete=False,
                     research_inputs_modified=False, input_hashes=self.pipeline.fingerprint(), **details)
        atomic_json(state, self.out / f"{task}_status.json")
        self._ledger_cursor = len(self.client.ledger)
        self._transaction_cursor = self.client.requests_used
        return state

    def companies(self, source_ids=None, max_pages=None):
        known_ids = {s["id"] for s in self.config["company_sources"]}
        if source_ids and set(source_ids)-known_ids:
            raise ValueError(f"Unknown company source IDs: {sorted(set(source_ids)-known_ids)}")
        companies, sources = discover_companies(self.client, self.config, source_ids, max_pages)
        self.save("company_candidates", companies)
        self.save("company_sources", sources)
        draft, provenance = frame_draft(companies, self.pipeline.sampling["base_year"])
        atomic_csv(draft, self.out / "sample_frame_draft.csv")
        atomic_csv(provenance, self.out / "frame_provenance_draft.csv")
        return self.finish("companies", dict(company_candidates=len(companies), unique_tickers=int(companies.ticker.nunique()),
                                             sources_with_rows=int((pd.to_numeric(sources.candidate_rows, errors="coerce")>0).sum()),
                                             warning="Discovered current/delisted identities are not a complete historical frame. No assets, ICR or publication dates invented."))

    def reports(self, tickers=None, start_urls=None, limit=None, max_pages=None, probe=False):
        companies = read_table(self.folder / "company_candidates.csv", COMPANY_FIELDS)
        # User-maintained/selected identities may be available before an exchange adapter succeeds.
        external = self.pipeline.inputs("sample_frame")
        selected = read_table(self.pipeline.processed / "selected_companies.csv")
        if not selected.empty and not tickers:
            tickers = selected.ticker.tolist()
        base = external[["ticker", "company_name"]].drop_duplicates() if len(external) else pd.DataFrame(columns=["ticker", "company_name"])
        missing = base[~base.ticker.isin(companies.ticker)]
        companies = pd.concat([companies, missing], ignore_index=True).fillna("")
        # Retain all profile/website evidence when a company occurs in more than one source.
        seeds = self.pipeline.inputs("discovery_seeds").copy()
        inferred = []
        for row in companies.to_dict("records"):
            for field in ["profile_url", "website_url"]:
                if row.get(field):
                    inferred.append(dict(ticker=row["ticker"], seed_url=row[field], allowed_attachment_hosts="",
                                         identity_source_url=row.get("source_url", ""), notes="directory-derived candidate seed"))
        seeds = pd.concat([seeds, pd.DataFrame(inferred, columns=SEED_FIELDS)], ignore_index=True)
        # Explicit seed rows can be crawled even if listing collection is temporarily unavailable.
        for ticker in seeds.ticker.unique():
            if ticker not in set(companies.ticker):
                companies = pd.concat([companies, pd.DataFrame([dict(ticker=ticker, company_name="", profile_url="", website_url="")])], ignore_index=True).fillna("")
        config = self.config.copy()
        if max_pages is not None:
            config["max_pages_per_company"] = max_pages
        reports, crawls = crawl_reports(self.client, companies, seeds, config, self.pipeline.years,
                                        tickers=tickers, limit=limit, start_urls=start_urls, probe=probe)
        self.save("report_candidates", reports)
        self.save("report_crawls", crawls)
        atomic_csv(report_draft(reports), self.out / "report_manifest_draft.csv")
        unknown = crawls[(crawls.status != "candidates_found") | (crawls.reason != "")].copy()
        atomic_csv(unknown, self.out / "manual_discovery_queue.csv")
        return self.finish("reports", dict(companies_attempted=len(crawls), report_candidates=len(reports),
                                           pdf_headers_confirmed=int((reports.pdf_status == "pdf_header_confirmed").sum()),
                                           warning="URL/type/year/date are evidence candidates. Review issuer identity and metadata before promotion/download; crawling order is not sample selection."))


def frame_draft(companies, year):
    rows, provenance = [], []
    for company in companies.drop_duplicates(["ticker", "exchange"]).to_dict("records"):
        row = dict.fromkeys(INPUT_FIELDS, "")
        row.update(ticker=company["ticker"], company_name=company["company_name"], exchange=company["exchange"],
                   industry=company["industry_raw"], industry_code=company["industry_code"], listing_date=company["listing_date"],
                   delisting_date=company["delisting_date"], listing_status=company["listing_status"], fiscal_year=year,
                   data_source=company["source_url"], data_kind="real")
        rows.append(row)
        for field in ["ticker", "company_name", "exchange", "industry", "industry_code", "listing_date", "delisting_date", "listing_status"]:
            if row[field]:
                provenance.append(dict(ticker=row["ticker"], fiscal_year=year, field=field, source_url=company["source_url"],
                                       source_page="", verification_status="candidate", available_date=""))
    return pd.DataFrame(rows, columns=INPUT_FIELDS), pd.DataFrame(provenance, columns=PROVENANCE_FIELDS)


def report_draft(reports):
    rows = []
    for report in reports.to_dict("records"):
        row = dict.fromkeys(MANIFEST_FIELDS, "")
        row.update(ticker=report["ticker"], fiscal_year=report["fiscal_year"], document_type=report["document_type"],
                   publication_date=report["publication_date"], source_url=report["source_url"], report_scope=report["report_scope"],
                   source_verified=False, audited=False, access_terms_reviewed=False, publication_date_verified=False,
                   publication_date_source_url=report["publication_date_source_url"], selected_for_analysis=False,
                   standalone_fallback_approved=False, version="discovered_unreviewed", data_kind="real")
        row["document_id"] = document_id(row)
        rows.append(row)
    return pd.DataFrame(rows, columns=MANIFEST_FIELDS)


def _merge_preserving(existing, incoming, keys):
    """Only add absent keys. Existing manual/reviewed records always win."""
    if existing.duplicated(keys).any():
        raise ValueError(f"Existing duplicate keys {keys}; resolve before promoting discovery")
    existing_keys = {tuple(str(row[k]) for k in keys) for row in existing.to_dict("records")}
    new = [row for row in incoming.to_dict("records") if tuple(str(row[k]) for k in keys) not in existing_keys]
    return pd.concat([existing, pd.DataFrame(new, columns=existing.columns)], ignore_index=True)


def promote_reviewed(pipeline):
    """Explicit CLI action only. Reviewer confirmation is field-specific, never auto-approved."""
    reviews = pipeline.inputs("discovery_reviews")
    if reviews.duplicated(["candidate_type", "candidate_id"]).any():
        raise ValueError("Duplicate discovery review keys")
    if pipeline.external("sample_frame").suffix == ".xlsx" or pipeline.external("report_manifest").suffix == ".xlsx" or pipeline.external("frame_provenance").suffix == ".xlsx":
        raise ValueError("Promotion writes CSV inputs only. Merge discovery drafts into your authoritative XLSX manually; no XLSX is overwritten.")
    folder = pipeline.interim / "discovery"
    companies = read_table(folder / "company_candidates.csv", COMPANY_FIELDS).set_index("candidate_id")
    reports = read_table(folder / "report_candidates.csv", REPORT_FIELDS).set_index("candidate_id")
    if companies.index.duplicated().any() or reports.index.duplicated().any():
        raise ValueError("Duplicate discovery candidate IDs; rerun discovery or resolve source conflicts")
    company_rows, provenance_rows, report_rows = [], [], []
    for review in reviews[reviews.status == "approved"].to_dict("records"):
        if not review["reviewer"] or date(review["reviewed_at"]) is None:
            raise ValueError("Discovery approval requires reviewer and reviewed_at")
        confirmed = set(filter(None, review["confirmed_fields"].split(";")))
        overrides = json.loads(review["overrides_json"] or "{}")
        if not isinstance(overrides, dict):
            raise ValueError("overrides_json must be an object")
        if review["candidate_type"] == "company":
            if review["candidate_id"] not in companies.index:
                raise ValueError("Stale company discovery review ID")
            source = companies.loc[review["candidate_id"]].to_dict()
            source["candidate_id"] = review["candidate_id"]
            observed_fields = {"ticker", "company_name", "exchange", "industry", "industry_code", "listing_date", "delisting_date", "listing_status", "data_source"}
            if set(overrides)-(observed_fields | {"fiscal_year"}) or confirmed-observed_fields:
                raise ValueError("Company promotion only confirms directory fields; assets/risk/availability dates require their own financial sources")
            draft, _ = frame_draft(pd.DataFrame([source], columns=COMPANY_FIELDS), pipeline.sampling["base_year"])
            row = draft.iloc[0].to_dict()
            row.update(overrides)
            if not {"ticker", "company_name", "exchange"} <= confirmed:
                raise ValueError("Confirm ticker/company_name/exchange explicitly")
            if row["exchange"] not in {"HOSE", "HNX"}:
                raise ValueError("Out-of-scope exchange")
            company_rows.append(row)
            for field in confirmed & set(INPUT_FIELDS):
                if field not in {"size_group", "data_kind"}:
                    provenance_rows.append(dict(ticker=row["ticker"], fiscal_year=row["fiscal_year"], field=field,
                        source_url=source["source_url"], source_page="", verification_status="verified", available_date=""))
        elif review["candidate_type"] == "report":
            if review["candidate_id"] not in reports.index:
                raise ValueError("Stale report discovery review ID")
            source = reports.loc[review["candidate_id"]].to_dict()
            source["candidate_id"] = review["candidate_id"]
            row = report_draft(pd.DataFrame([source], columns=REPORT_FIELDS)).iloc[0].to_dict()
            if set(overrides)-set(MANIFEST_FIELDS):
                raise ValueError("Unknown report override field")
            row.update(overrides)
            required = {"ticker", "document_type", "fiscal_year", "source_url", "access_terms_reviewed"}
            if not required <= confirmed or not str(row["fiscal_year"]).isdigit() or not row["ticker"]:
                raise ValueError("Confirm report issuer/type/year/URL/access terms explicitly")
            if row["document_type"] not in {"audited_financial", "annual", "sustainability", "governance"}:
                raise ValueError("Resolve interim/unconfirmed document type before promotion")
            row.update(source_verified=True, access_terms_reviewed=True, selected_for_analysis=False)
            row["audited"] = bool("audited" in confirmed and (truth(row.get("audited")) or truth(source.get("audited_hint"))))
            row["publication_date_verified"] = bool({"publication_date", "publication_date_source_url"} <= confirmed and date(row["publication_date"]) is not None and row["publication_date_source_url"])
            row["version"] = overrides.get("version") or "discovery_reviewed_" + source["candidate_id"][:12]
            row["document_id"] = ""
            row["document_id"] = document_id(row)
            report_rows.append(row)
        else:
            raise ValueError("candidate_type must be company or report")
    tables = [
        ("sample_frame", pd.DataFrame(company_rows, columns=INPUT_FIELDS), ["ticker", "fiscal_year"]),
        ("frame_provenance", pd.DataFrame(provenance_rows, columns=PROVENANCE_FIELDS), ["ticker", "fiscal_year", "field"]),
        ("report_manifest", pd.DataFrame(report_rows, columns=MANIFEST_FIELDS), ["ticker", "fiscal_year", "document_type", "source_url"]),
    ]
    planned = []
    for name, incoming, keys in tables:
        existing = pipeline.inputs(name)
        if incoming.duplicated(keys).any():
            raise ValueError(f"Conflicting discovery approvals for {name}; resolve before importing")
        merged = _merge_preserving(existing, incoming, keys)
        planned.append((name, existing, merged))
    # All validations finish before the first authoritative input is written.
    counts = {}
    for name, existing, merged in planned:
        counts[name] = len(merged)-len(existing)
        if counts[name]:
            path = pipeline.external(name)
            backup = folder / "input_backups" / f"{name}_{file_hash(path)}.csv"
            backup.parent.mkdir(parents=True, exist_ok=True)
            if not backup.exists():
                backup.write_bytes(path.read_bytes())
            atomic_csv(merged, path)
    atomic_json(dict(generated_at=utc_now(), added=counts, note="Existing keys preserved; selection/availability dates and analytical report version still require explicit decisions"),
                pipeline.out / "discovery" / "promotion_status.json")
    return counts
