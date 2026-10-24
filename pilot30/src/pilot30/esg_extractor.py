from __future__ import annotations

import pandas as pd

from .common import date, number, stable_id, truth
from .financial_extractor import fold

EVIDENCE_FIELDS = ["evidence_id", "ticker", "fiscal_year", "criterion_id", "pillar", "document_id", "document_hash", "source_page",
                   "evidence_text", "extraction_method", "status"]
ESG_REVIEW_FIELDS = ["ticker", "fiscal_year", "criterion_id", "score", "evidence_ids", "disclosure_status", "status", "reviewer",
                     "reviewed_at", "full_scope_reviewed", "rationale", "rubric_version", "scope_hash"]
SCORE_FIELDS = ["ticker", "fiscal_year", "criterion_id", "pillar", "score", "max_score", "weight", "evidence_ids", "status",
                "disclosure_status", "rubric_version", "rubric_status", "review_required", "review_reason", "scope_hash"]


def extract_evidence(document, pages, rubric):
    records = []
    for page in pages:
        if page["status"] not in {"text", "ocr_success"}:
            continue
        # Keep line blocks readable; keywords route evidence but never assign quality scores.
        paragraphs = [page["text"][i:i + 1800] for i in range(0, len(page["text"]), 1800)]
        for paragraph in paragraphs:
            for criterion in rubric["criteria"]:
                if any(fold(keyword) in fold(paragraph) for keyword in criterion["keywords"]):
                    records.append(dict(evidence_id=stable_id(document["document_id"], document["file_hash"], page["page"], criterion["id"], paragraph),
                                        ticker=document["ticker"], fiscal_year=document["fiscal_year"], criterion_id=criterion["id"],
                                        pillar=criterion["pillar"], document_id=document["document_id"], document_hash=document["file_hash"],
                                        source_page=page["page"], evidence_text=paragraph, extraction_method=page["method"], status="candidate"))
    return pd.DataFrame(records, columns=EVIDENCE_FIELDS)


def score_esg(selected, years, metadata, evidence, pdf_status, reviews, rubric):
    criteria = rubric["criteria"]
    if rubric.get("aggregation", "complete_only") != "complete_only":
        raise ValueError("Only complete_only ESG aggregation is implemented; partial missing must remain visible")
    if not criteria or len({c["id"] for c in criteria}) != len(criteria):
        raise ValueError("Rubric criteria must be nonempty and unique")
    if any(number(c["max_score"]) is None or c["max_score"] <= 0 or c["weight"] <= 0 for c in criteria):
        raise ValueError("Rubric max scores and weights must be positive")
    if reviews.duplicated(["ticker", "fiscal_year", "criterion_id"]).any():
        raise ValueError("Duplicate ESG review keys")
    if set(reviews.criterion_id) - {c["id"] for c in criteria}:
        raise ValueError("Unknown ESG criterion in review")
    rows, totals = [], []
    for ticker in selected.get("ticker", []):
        for year in years:
            docs = metadata[(metadata.ticker == ticker) & (metadata.fiscal_year.astype(str) == str(year)) &
                            metadata.document_type.isin(["annual", "sustainability", "governance"]) &
                            metadata.selected_for_analysis.map(truth).astype(bool) & metadata.download_status.isin(["downloaded", "cached"])]
            doc_ids = set(docs.document_id)
            info = pdf_status[pdf_status.document_id.isin(doc_ids)]
            scope_readable = bool(len(info) == len(docs) and len(docs) and info.fully_readable.map(truth).astype(bool).all())
            has_annual = (docs.document_type == "annual").any()
            scope_hash = stable_id(rubric, sorted((r.document_id, r.file_hash) for r in docs.itertuples()))
            year_scores = []
            for criterion in criteria:
                found = evidence[(evidence.ticker == ticker) & (evidence.fiscal_year.astype(str) == str(year)) &
                                 (evidence.criterion_id == criterion["id"]) & evidence.document_id.isin(doc_ids)]
                status = "missing_document" if docs.empty else ("extraction_error" if not scope_readable else (
                    "pending_review" if len(found) else "no_evidence_found"))
                row = dict(ticker=ticker, fiscal_year=year, criterion_id=criterion["id"], pillar=criterion["pillar"], score=None,
                           max_score=criterion["max_score"], weight=criterion["weight"], evidence_ids=";".join(found.evidence_id),
                           status=status, disclosure_status="unknown", rubric_version=rubric["version"], rubric_status=rubric["status"],
                           review_required=True, review_reason="")
                row["scope_hash"] = scope_hash
                matching = reviews[(reviews.ticker == ticker) & (reviews.fiscal_year.astype(str) == str(year)) &
                                   (reviews.criterion_id == criterion["id"])]
                if len(matching) and matching.iloc[0].status == "approved":
                    rv = matching.iloc[0]
                    score = number(rv.score)
                    requested_ids = set(filter(None, str(rv.evidence_ids).split(";")))
                    if rv.rubric_version != rubric["version"]:
                        row["review_reason"] = "stale_rubric_version"
                    elif rv.get("scope_hash", "") != scope_hash:
                        row["review_reason"] = "stale_document_scope_or_rubric"
                    elif not rv.reviewer or date(rv.reviewed_at) is None:
                        row["review_reason"] = "missing_reviewer_or_date"
                    elif score is None or not 0 <= score <= criterion["max_score"]:
                        row["review_reason"] = "invalid_score_range"
                    elif rv.disclosure_status not in {"low_disclosure", "disclosed", "not_disclosed"}:
                        row["review_reason"] = "invalid_disclosure_status"
                    elif not scope_readable or not has_annual or not truth(rv.full_scope_reviewed):
                        row["review_reason"] = "incomplete_or_unreadable_scope"
                    elif requested_ids - set(found.evidence_id):
                        row["review_reason"] = "evidence_not_in_current_document_or_criterion"
                    elif score > 0 and (not requested_ids or rv.disclosure_status == "not_disclosed"):
                        row["review_reason"] = "positive_score_requires_evidence_and_disclosure"
                    elif score == 0 and (rv.disclosure_status != "not_disclosed" or not rv.rationale):
                        row["review_reason"] = "zero_requires_explicit_scope_review_and_non_disclosure_rationale"
                    else:
                        row.update(score=score, status="reviewed", disclosure_status=rv.disclosure_status,
                                   evidence_ids=";".join(sorted(requested_ids)), review_required=False)
                    if row["review_reason"]:
                        row["status"] = "invalid_review"
                rows.append(row)
                year_scores.append(row)
            complete = all(r["score"] is not None for r in year_scores)
            total = sum(r["score"] / r["max_score"] * r["weight"] for r in year_scores) / sum(r["weight"] for r in year_scores) if complete else None
            totals.append(dict(ticker=ticker, fiscal_year=year, esgdq=total, status="reviewed" if complete else "incomplete",
                               rubric_version=rubric["version"], rubric_status=rubric["status"], criteria_reviewed=sum(r["score"] is not None for r in year_scores)))
    return pd.DataFrame(rows, columns=SCORE_FIELDS), pd.DataFrame(totals, columns=["ticker", "fiscal_year", "esgdq", "status", "rubric_version", "rubric_status", "criteria_reviewed"])
