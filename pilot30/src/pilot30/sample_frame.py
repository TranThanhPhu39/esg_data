from __future__ import annotations

import pandas as pd

from .common import date, number, read_table

FRAME_FIELDS = ["ticker", "company_name", "exchange", "industry", "industry_code", "listing_date",
                "delisting_date", "listing_status", "fiscal_year", "total_assets", "size_group",
                "financial_risk_proxy", "report_availability", "data_source"]
INPUT_FIELDS = FRAME_FIELDS + ["assets_available_date", "risk_available_date", "record_available_date", "data_kind"]
PROVENANCE_FIELDS = ["ticker", "fiscal_year", "field", "source_url", "source_page", "verification_status", "available_date"]
MAPPING_FIELDS = ["industry_code", "industry", "industry_system", "is_financial", "source_url", "verification_status"]


def build_frame(input_path, provenance_path, mapping_path, config):
    raw = read_table(input_path, INPUT_FIELDS)
    provenance = read_table(provenance_path, PROVENANCE_FIELDS)
    mapping = read_table(mapping_path, MAPPING_FIELDS)
    for field in INPUT_FIELDS:
        if field not in raw:
            raw[field] = ""
    for table, required in [(provenance, PROVENANCE_FIELDS), (mapping, MAPPING_FIELDS)]:
        if set(required) - set(table):
            raise ValueError(f"Missing schema columns: {sorted(set(required) - set(table))}")
    if mapping.industry_code.duplicated().any():
        raise ValueError("Duplicate industry mappings")
    mapped = mapping.set_index("industry_code").to_dict("index")
    raw["ticker"] = raw.ticker.astype(str).str.strip().str.upper()
    if raw.duplicated(["ticker", "fiscal_year"]).any():
        raise ValueError("Duplicate ticker/year in frame: resolve historical exchange/version conflicts explicitly")
    rows = []
    select_date = date(config.get("selection_date"))
    for record in raw.to_dict("records"):
        issues = []
        industry = mapped.get(str(record["industry_code"]), {})
        if record["exchange"] not in {"HOSE", "HNX"}:
            issues.append("exchange_out_of_scope")
        if not industry or industry.get("verification_status") != "verified" or not industry.get("source_url"):
            issues.append("industry_mapping_unverified")
        elif str(industry.get("is_financial", "")).lower() not in {"false", "0", "no"}:
            issues.append("financial_or_unknown_sector")
        if industry and industry.get("industry_system") != config["industry_system"]:
            issues.append("inconsistent_industry_system")
        record["industry"] = industry.get("industry", record["industry"])
        if str(record["fiscal_year"]) != str(config["base_year"]):
            issues.append("not_base_year")
        if record["data_kind"] != "real":
            issues.append("not_real_data")
        if not record["ticker"] or not record["company_name"]:
            issues.append("missing_identity")
        if number(record["total_assets"]) is None or number(record["total_assets"]) <= 0:
            issues.append("invalid_assets")
        if number(record["financial_risk_proxy"]) is None:
            issues.append("missing_historical_icr")
        # Delisted and suspended companies remain eligible if listed during the base year.
        listed, delisted = date(record["listing_date"]), date(record["delisting_date"])
        start, end = date(f"{config['base_year']}-01-01"), date(f"{config['base_year']}-12-31")
        if listed is None or listed > end or (delisted is not None and delisted < start):
            issues.append("no_base_year_listing_evidence")
        if record["delisting_date"] and delisted is None:
            issues.append("invalid_delisting_date")
        for field in ["assets_available_date", "risk_available_date", "record_available_date"]:
            d = date(record[field])
            if select_date is None or d is None or d > select_date:
                issues.append(f"{field}_unavailable_at_selection")
        evidence = provenance[(provenance.ticker == record["ticker"]) &
                              (provenance.fiscal_year.astype(str) == str(record["fiscal_year"]))]
        for field in FRAME_FIELDS:
            if field == "size_group": # Derived during selection, with thresholds recorded.
                continue
            found = evidence[evidence.field == field]
            if config.get("require_verified_fields", True) and not (
                len(found) == 1 and found.iloc[0].verification_status == "verified" and found.iloc[0].source_url
            ):
                issues.append(f"unverified_{field}")
            elif config.get("require_verified_fields", True):
                available = date(found.iloc[0].available_date)
                if available is None or select_date is None or available > select_date:
                    issues.append(f"{field}_source_unavailable_at_selection")
        record["eligibility_status"] = "eligible" if not issues else "excluded_or_review"
        record["eligibility_reason"] = ";".join(issues)
        rows.append(record)
    frame = pd.DataFrame(rows, columns=INPUT_FIELDS + ["eligibility_status", "eligibility_reason"])
    return frame, provenance, {"historical_frame_complete": bool(config.get("historical_frame_complete")),
                              "input_rows": len(raw), "eligible_rows": int((frame.eligibility_status == "eligible").sum()),
                              "warning": "Historical frame completeness requires researcher attestation; current listings are insufficient."}
