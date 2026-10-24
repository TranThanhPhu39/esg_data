from __future__ import annotations

import pandas as pd

from .common import number, truth


def rate(numerator, denominator):
    return numerator / denominator if denominator else None


def audit_quality(selected, metadata, pdfs, values, scores, labels, temporal, project, sampling, frame=None, selection_info=None):
    success = metadata[metadata.download_status.isin(["downloaded", "cached"])]
    valid_labels = labels[labels.fd_label_status == "valid"]
    positive = int((pd.to_numeric(valid_labels.fd_label, errors="coerce") == 1).sum())
    negative = len(valid_labels) - positive
    accepted = values.status.isin(["approved", "derived"]) & ~values.review_required.map(truth).astype(bool) & pd.to_numeric(values.value, errors="coerce").notna()
    missingness = []
    for variable, group in values.groupby("variable", sort=True):
        mask = accepted.loc[group.index]
        missingness.append(dict(variable=variable, expected=len(group), accepted=int(mask.sum()), missing=int((~mask).sum()),
                                missing_rate=rate(int((~mask).sum()), len(group))))
    reasons = values[~accepted].groupby(["variable", "status", "missing_reason"], dropna=False).size().reset_index(name="count")
    groups = []
    dimensions = [c for c in ["industry", "size_group"] if c in selected]
    attached = labels.merge(selected[["ticker"] + dimensions], on="ticker", how="left", validate="many_to_one")
    for dimension in ["label_fiscal_year"] + dimensions:
        for group_name, group in attached.groupby(dimension, dropna=False):
            valid = group[group.fd_label_status == "valid"]
            fd1 = int((pd.to_numeric(valid.fd_label, errors="coerce") == 1).sum())
            groups.append(dict(dimension=dimension, group=str(group_name), observations=len(group), valid=len(valid), fd_1=fd1,
                               fd_0=len(valid)-fd1, unknown=len(group)-len(valid), fd_rate=rate(fd1, len(valid))))
    distribution = []
    for field in ["industry", "size_group", "exchange", "listing_status", "risk_group"]:
        if field in selected:
            for value, count in selected.groupby(field, dropna=False).size().items():
                distribution.append(dict(dimension=field, group=value, companies=int(count)))
    coverage = []
    if frame is not None and len(frame):
        candidates = frame[frame.eligibility_status == "eligible"].copy()
        thresholds = (selection_info or {}).get("size_thresholds_vnd")
        if thresholds:
            assets = pd.to_numeric(candidates.total_assets, errors="coerce")
            candidates["size_group"] = assets.map(lambda v: "Small" if v <= thresholds[0] else ("Medium" if v <= thresholds[1] else "Large"))
        for field in ["industry", "size_group", "exchange", "listing_status"]:
            if field in candidates:
                for value, group in candidates.groupby(field, dropna=False):
                    n_selected = int((selected[field] == value).sum()) if field in selected else 0
                    coverage.append(dict(dimension=field, group=value, eligible_candidates=len(group), selected=n_selected,
                                         sample_share=rate(n_selected, len(selected)), frame_share=rate(len(group),len(candidates)),
                                         status="unrepresented" if n_selected == 0 else "represented"))
    direct = int(pdfs.direct_text.map(truth).astype(bool).sum()) if len(pdfs) else 0
    ocr_needed = int(pdfs.ocr_required.map(truth).astype(bool).sum()) if len(pdfs) else 0
    ocr_success = int(pdfs.ocr_complete.map(truth).astype(bool).sum()) if len(pdfs) else 0
    extraction_ok = int(pdfs.fully_readable.map(truth).astype(bool).sum()) if len(pdfs) else 0
    unreadable_ids = set(pdfs.loc[~pdfs.fully_readable.map(truth).astype(bool), "document_id"]) if len(pdfs) else set()
    reviewed_financial_docs = set(values.loc[~accepted & (values.document_id != ""), "document_id"])
    esg_unresolved = scores[scores.review_required.map(truth).astype(bool)][["ticker", "fiscal_year"]].drop_duplicates()
    esg_manual_ids = set()
    for row in esg_unresolved.to_dict("records"):
        docs = success[(success.ticker == row["ticker"]) & (success.fiscal_year.astype(str) == str(row["fiscal_year"])) &
                       success.document_type.isin(["annual", "sustainability", "governance"])]
        esg_manual_ids.update(docs.document_id)
    manual_docs = len(unreadable_ids | reviewed_financial_docs | esg_manual_ids)
    # Unresolved candidates are also a manual task, independent of PDF legibility.
    unresolved_firms = set(values.loc[~accepted, "ticker"])
    temporal_valid = int((temporal.temporal_status == "valid").sum())
    ready = 0
    for row in temporal.to_dict("records"):
        ticker, feature_year, target_year = row["ticker"], str(row["feature_fiscal_year"]), str(row["target_fiscal_year"])
        f = values[(values.ticker == ticker) & (values.fiscal_year.astype(str) == feature_year)]
        e = scores[(scores.ticker == ticker) & (scores.fiscal_year.astype(str) == feature_year)]
        label = labels[(labels.ticker == ticker) & (labels.label_fiscal_year.astype(str) == target_year)]
        if len(f) and accepted.loc[f.index].all() and len(e) and (e.status == "reviewed").all() and len(label) and label.iloc[0].fd_label_status == "valid" and row["temporal_status"] == "valid":
            ready += 1
    observed_seconds = sum(number(v) or 0 for v in pdfs.get("processing_seconds", []))
    download_seconds = sum(number(v) or 0 for v in metadata.get("download_seconds", []))
    metrics = dict(
        data_mode=project["data_mode"], selected_companies=len(selected), requested_companies=sampling["n"],
        historical_frame_complete=bool(sampling["historical_frame_complete"]),
        collected_companies=int(success.ticker.nunique()), reports_found=len(metadata), reports_downloaded=len(success),
        expected_required_reports=len(selected)*len(set(project["feature_years"]+project["target_years"]))*len(project["required_report_types"]),
        download_success_rate=rate(len(success), len(metadata)), pdfs_processed=len(pdfs),
        direct_text_rate=rate(direct, len(pdfs)), ocr_required_rate=rate(ocr_needed, len(pdfs)),
        ocr_success_rate=rate(ocr_success, ocr_needed), extraction_success_rate=rate(extraction_ok, len(pdfs)),
        manual_document_count=manual_docs, unresolved_financial_companies=len(unresolved_firms),
        financial_values_expected=len(values), financial_values_accepted=int(accepted.sum()), financial_values_missing=int((~accepted).sum()),
        esg_missing_documents=int((scores.status == "missing_document").sum()), esg_extraction_errors=int((scores.status == "extraction_error").sum()),
        esg_no_evidence=int((scores.status == "no_evidence_found").sum()), esg_reviewed_criteria=int((scores.status == "reviewed").sum()),
        fd_observations=len(labels), valid_icr=len(valid_labels), fd_1=positive, fd_0=negative, fd_unknown=len(labels)-len(valid_labels),
        fd_rate=rate(positive, len(valid_labels)), minority_class_share=rate(min(positive,negative),len(valid_labels)),
        temporal_valid=temporal_valid, temporal_unknown=int((temporal.temporal_status == "unknown").sum()),
        leakage_cases=int((temporal.leakage_flag == "true").sum()), analysis_ready_observations=ready,
        pdf_processing_seconds=observed_seconds, current_download_seconds=download_seconds,
        processing_seconds_per_document=rate(observed_seconds, len(pdfs)),
        processing_seconds_per_company=rate(observed_seconds, len(selected)),
    )
    # Completion is about usable real observations, never just a successful CLI exit code.
    metrics["pilot_complete"] = bool(project["data_mode"] == "real" and len(selected) == sampling["n"] and
                                     sampling["historical_frame_complete"] and ready == len(selected)*len(project["feature_years"]) and ready > 0)
    scaling = []
    company_timing = []
    for ticker in selected.get("ticker", []):
        pdf_times = pdfs[pdfs.ticker == ticker]
        download_times = metadata[metadata.ticker == ticker]
        company_timing.append(dict(ticker=ticker, pdf_documents=len(pdf_times),
                                   pdf_processing_seconds=sum(number(v) or 0 for v in pdf_times.processing_seconds),
                                   current_download_seconds=sum(number(v) or 0 for v in download_times.download_seconds)))
    for n in [100, 120, 150]:
        scaling.append(dict(companies=n, expected_required_reports=n*len(set(project["feature_years"]+project["target_years"]))*len(project["required_report_types"]),
                            estimated_pdf_seconds=observed_seconds*n/len(selected) if len(selected) and len(pdfs) else None,
                            estimated_manual_documents=manual_docs*n/len(selected) if len(selected) and len(pdfs) else None,
                            assumption="Linear scaling with observed document mix; PDF processing only; excludes collection/discovery and human review time; null if unmeasured"))
    return metrics, {
        "sample_distribution": pd.DataFrame(distribution, columns=["dimension", "group", "companies"]),
        "sampling_coverage": pd.DataFrame(coverage, columns=["dimension", "group", "eligible_candidates", "selected", "sample_share", "frame_share", "status"]),
        "financial_missingness": pd.DataFrame(missingness, columns=["variable", "expected", "accepted", "missing", "missing_rate"]),
        "missing_reasons": reasons,
        "fd_groups": pd.DataFrame(groups, columns=["dimension", "group", "observations", "valid", "fd_1", "fd_0", "unknown", "fd_rate"]),
        "scaling": pd.DataFrame(scaling),
        "company_timing": pd.DataFrame(company_timing, columns=["ticker", "pdf_documents", "pdf_processing_seconds", "current_download_seconds"]),
    }
