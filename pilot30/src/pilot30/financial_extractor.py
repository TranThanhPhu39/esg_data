from __future__ import annotations

import re
import unicodedata

import pandas as pd

from .common import date, number, stable_id, truth

VALUE_FIELDS = ["ticker", "fiscal_year", "variable", "value", "unit", "document_id", "document_hash", "source_page",
                "extraction_method", "confidence", "status", "review_required", "formula", "dependencies", "missing_reason"]
REVIEW_FIELDS = ["ticker", "fiscal_year", "variable", "value", "unit", "number_locale", "document_id", "document_hash",
                 "source_page", "column_fiscal_year", "status", "reviewer", "reviewed_at", "notes"]
CANDIDATE_FIELDS = ["candidate_id", "ticker", "fiscal_year", "variable", "document_id", "document_hash", "source_page",
                    "raw_line", "numeric_cells", "unit_hint", "extraction_method", "status", "review_required"]


def fold(text):
    return "".join(c for c in unicodedata.normalize("NFD", str(text).lower().replace("đ", "d"))
                   if unicodedata.category(c) != "Mn")


def parse_amount(value, locale="vi"):
    if isinstance(value, (float, int)):
        return number(value)
    value = str(value).strip().replace("\u00a0", "").replace(" ", "")
    if value.lower() in {"", "-", "—", "n/a", "na", "none", "null"}:
        return None
    negative = value.startswith("(") and value.endswith(")")
    if negative:
        value = value[1:-1]
    if locale == "vi":
        pattern = r"[+-]?(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d+)?"
        normalized = value.replace(".", "").replace(",", ".")
    elif locale == "en":
        pattern = r"[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
        normalized = value.replace(",", "")
    else:
        raise ValueError("number_locale must be vi or en")
    if not re.fullmatch(pattern, value):
        raise ValueError(f"Invalid or ambiguous {locale} amount: {value}")
    result = number(normalized)
    return -result if negative and result is not None else result


def normalize_unit(value, unit, locale="vi"):
    n = parse_amount(value, locale)
    multipliers = {"vnd": 1, "dong": 1, "d": 1, "nghin dong": 1000, "ngan dong": 1000,
                   "thousand vnd": 1000, "trieu dong": 1000000, "million vnd": 1000000,
                   "ty dong": 1000000000, "billion vnd": 1000000000}
    key = fold(unit).strip()
    if key not in multipliers:
        raise ValueError(f"Unknown currency/unit: {unit}")
    result = n * multipliers[key] if n is not None else None
    if result is not None and number(result) is None:
        raise ValueError("Non-finite normalized amount")
    return result


def extract_candidates(document, pages, variables):
    """Generate evidence only. Never guess current vs comparative column or accept OCR numerals."""
    records = []
    for page in pages:
        text = page["text"]
        unit_hint = next((u for u in ["tỷ đồng", "triệu đồng", "nghìn đồng", "VND"] if fold(u) in fold(text)), "unknown")
        lines = text.splitlines() + ["\t".join(str(cell or "").replace("\n", " ") for cell in row)
                                    for table in page.get("tables", []) for row in table]
        for line in lines:
            normalized = fold(line.strip())
            for variable, aliases in variables.items():
                match = next((a for a in sorted(aliases, key=len, reverse=True)
                              if re.match(r"^(?:[a-z]?\d+[.)]?\s+)?" + re.escape(fold(a)) + r"(?:\s|:|$)", normalized)), None)
                if match is None:
                    continue
                tail = normalized[normalized.find(fold(match)) + len(fold(match)):]
                cells = re.findall(r"\(?[+-]?\d[\d.,]*\)?|(?<!\w)[—-](?!\w)", tail)
                records.append(dict(candidate_id=stable_id(document["document_id"], document["file_hash"], page["page"], variable, line),
                                    ticker=document["ticker"], fiscal_year=document["fiscal_year"], variable=variable,
                                    document_id=document["document_id"], document_hash=document["file_hash"],
                                    source_page=page["page"], raw_line=line, numeric_cells=" | ".join(cells),
                                    unit_hint=unit_hint, extraction_method=page["method"],
                                    status="pending_column_unit_review" if page["status"] in {"text", "ocr_success"} else "ocr_failed",
                                    review_required=True))
    result = pd.DataFrame(records, columns=CANDIDATE_FIELDS)
    return result.drop_duplicates("candidate_id")


def financial_documents(metadata, ticker, year):
    docs = metadata[(metadata.ticker == ticker) & (metadata.fiscal_year.astype(str) == str(year)) &
                    (metadata.document_type == "audited_financial") & metadata.audited.map(truth).astype(bool) &
                    metadata.selected_for_analysis.map(truth).astype(bool) & metadata.download_status.isin(["downloaded", "cached"])]
    if docs.empty:
        return docs, "missing_or_unselected_audited_report"
    if len(docs) != 1:
        return docs.iloc[:0], "conflicting_report_versions"
    doc = docs.iloc[0]
    if doc.report_scope != "consolidated" and not (doc.report_scope == "standalone" and truth(doc.standalone_fallback_approved)):
        return docs.iloc[:0], "standalone_fallback_unapproved"
    return docs, ""


def resolve_values(selected, years, metadata, candidates, reviews, variable_names, project):
    if reviews.duplicated(["ticker", "fiscal_year", "variable"]).any():
        raise ValueError("Duplicate financial review keys; resolve versions in external review input")
    unknown = set(reviews.get("variable", [])) - set(variable_names)
    if unknown:
        raise ValueError(f"Unknown reviewed variables: {sorted(unknown)}")
    records = []
    for ticker in selected.get("ticker", []):
        for year in years:
            docs, report_reason = financial_documents(metadata, ticker, year)
            year_rows = {}
            for variable in variable_names:
                row = dict.fromkeys(VALUE_FIELDS, "")
                row.update(ticker=ticker, fiscal_year=year, variable=variable, value=None, unit="VND", confidence="unverified",
                           status="missing_report" if docs.empty else "missing_indicator", review_required=True, missing_reason=report_reason)
                if len(docs):
                    row.update(document_id=docs.iloc[0].document_id, document_hash=docs.iloc[0].file_hash)
                matching = candidates[(candidates.ticker == ticker) & (candidates.fiscal_year.astype(str) == str(year)) &
                                      (candidates.variable == variable)]
                if not matching.empty and not docs.empty:
                    matching = matching[matching.document_id == docs.iloc[0].document_id]
                    if len(matching):
                        row.update(status="conflicting_candidates" if matching.numeric_cells.nunique() > 1 else "pending_review",
                                   source_page=";".join(sorted(set(matching.source_page.astype(str)))),
                                   missing_reason="column_unit_or_value_not_confirmed")
                review = reviews[(reviews.ticker == ticker) & (reviews.fiscal_year.astype(str) == str(year)) &
                                 (reviews.variable == variable)]
                if not review.empty and str(review.iloc[0].status) == "approved":
                    rv = review.iloc[0]
                    try:
                        if len(docs) != 1 or rv.document_id != docs.iloc[0].document_id:
                            raise ValueError("review_does_not_match_selected_report")
                        doc = docs.iloc[0]
                        if rv.document_hash != doc.file_hash:
                            raise ValueError("stale_review_document_hash")
                        if str(rv.column_fiscal_year) != str(year):
                            raise ValueError("comparative_column_year_mismatch")
                        page = number(rv.source_page)
                        if page is None or page != int(page) or not 1 <= page <= int(doc.page_count):
                            raise ValueError("invalid_source_page")
                        if not rv.reviewer or date(rv.reviewed_at) is None:
                            raise ValueError("reviewer_and_review_date_required")
                        amount = normalize_unit(rv.value, rv.unit, rv.number_locale or "vi")
                        if amount is None:
                            raise ValueError("approved_value_missing")
                        row.update(value=amount, document_id=doc.document_id, document_hash=doc.file_hash,
                                   source_page=int(page), extraction_method="reviewed_source", confidence="reviewed", status="approved",
                                   review_required=False, missing_reason="")
                    except ValueError as exc:
                        row.update(status="invalid_review", missing_reason=str(exc))
                year_rows[variable] = row
            if project["ebit_formula"] not in {"pbt_plus_interest", "direct_only"}:
                raise ValueError("Unsupported EBIT formula")
            ebit, pbt, interest = [year_rows[v] for v in ["ebit", "pbt", "interest_expense"]]
            if ebit["status"] != "approved" and ebit["status"] != "invalid_review" and project["ebit_formula"] == "pbt_plus_interest":
                if pbt["status"] == interest["status"] == "approved":
                    ebit.update(value=pbt["value"] + interest["value"], document_id=pbt["document_id"], document_hash=pbt["document_hash"],
                                source_page=f"{pbt['source_page']};{interest['source_page']}", extraction_method="derived_reviewed_inputs",
                                confidence="reviewed_inputs", status="derived", review_required=False, formula="pbt + interest_expense",
                                dependencies="pbt;interest_expense", missing_reason="")
            records.extend(year_rows.values())
    return pd.DataFrame(records, columns=VALUE_FIELDS)
