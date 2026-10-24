from __future__ import annotations

import pandas as pd

from .common import date, truth

TEMPORAL_FIELDS = ["ticker", "feature_fiscal_year", "target_fiscal_year", "prediction_date", "financial_report_publication_date",
                   "esg_report_publication_date", "target_information_available_date", "feature_available_at_prediction",
                   "leakage_flag", "leakage_reason", "forecast_design", "temporal_status", "feature_document_ids", "sample_selection_date"]
PREDICTION_FIELDS = ["ticker", "feature_fiscal_year", "prediction_date", "target_period_start", "target_period_end"]


def validate_observation(row):
    row = row.copy()
    prediction = date(row.get("prediction_date"))
    financial = date(row.get("financial_report_publication_date"))
    esg = date(row.get("esg_report_publication_date"))
    target = date(row.get("target_information_available_date"))
    reasons, unknowns = [], []
    start = date(row.get("target_period_start") or f"{row['target_fiscal_year']}-01-01")
    end = date(row.get("target_period_end") or f"{row['target_fiscal_year']}-12-31")
    if prediction is None:
        unknowns.append("prediction_date_unknown")
    if financial is None:
        unknowns.append("financial_publication_date_unknown")
    if esg is None:
        unknowns.append("esg_publication_date_unknown")
    if target is None:
        unknowns.append("target_information_date_unknown")
    if start is None or end is None or end < start:
        unknowns.append("invalid_target_period_dates")
    if int(row["target_fiscal_year"]) <= int(row["feature_fiscal_year"]):
        reasons.append("target_not_after_feature_year")
    dates = [financial, esg]
    extra = row.get("additional_feature_dates", [])
    dates.extend(date(d) for d in extra)
    if any(d is None for d in dates):
        unknowns.append("feature_source_date_unknown")
    if prediction is not None:
        selection_date = date(row.get("sample_selection_date"))
        if selection_date is not None and selection_date > prediction:
            reasons.append("sample_selected_after_prediction")
        if any(d is not None and d > prediction for d in dates):
            reasons.append("feature_published_after_prediction")
        if target is not None and target <= prediction:
            reasons.append("target_already_available_at_prediction")
        if end is not None and prediction > end:
            reasons.append("target_period_already_ended")
    row["feature_available_at_prediction"] = "unknown" if prediction is None or any(d is None for d in dates) else str(all(d <= prediction for d in dates)).lower()
    row["leakage_flag"] = "true" if reasons else ("unknown" if unknowns else "false")
    row["leakage_reason"] = ";".join(reasons + sorted(set(unknowns)))
    row["temporal_status"] = "invalid" if reasons else ("unknown" if unknowns else "valid")
    if reasons:
        design = "invalid"
    elif prediction is None or start is None:
        design = "unknown"
    elif prediction < start:
        design = "full_future_period"
    else:
        design = "within_year_forecast"
    row["forecast_design"] = design
    return row


def _publication(docs):
    if "publication_date_verified" in docs and not docs.publication_date_verified.map(truth).astype(bool).all():
        return ""
    if "publication_date_source_url" in docs and not docs.publication_date_source_url.astype(str).str.startswith("https://").all():
        return ""
    parsed = [date(d) for d in docs.publication_date]
    # One undated supplement invalidates a max-date shortcut.
    if not parsed or any(d is None for d in parsed):
        return ""
    return max(parsed).isoformat()


def validate_panel(selected, project, predictions, metadata, values, labels):
    if predictions.duplicated(["ticker", "feature_fiscal_year"]).any():
        raise ValueError("Duplicate prediction dates")
    rows = []
    for ticker in selected.get("ticker", []):
        for feature_year, target_year in zip(project["feature_years"], project["target_years"], strict=True):
            pred = predictions[(predictions.ticker == ticker) & (predictions.feature_fiscal_year.astype(str) == str(feature_year))]
            prediction = pred.iloc[0].to_dict() if len(pred) else {}
            source_values = values[(values.ticker == ticker) & (values.fiscal_year.astype(str) == str(feature_year)) &
                                   values.status.isin(["approved", "derived"])]
            financial_ids = set(source_values.document_id)
            financial = metadata[metadata.document_id.isin(financial_ids)]
            esg = metadata[(metadata.ticker == ticker) & (metadata.fiscal_year.astype(str) == str(feature_year)) &
                           metadata.document_type.isin(["annual", "sustainability", "governance"]) &
                           metadata.selected_for_analysis.map(truth).astype(bool) & metadata.download_status.isin(["downloaded", "cached"])]
            label = labels[(labels.ticker == ticker) & (labels.label_fiscal_year.astype(str) == str(target_year))]
            label_ids = set(str(label.iloc[0].document_id).split(";")) if len(label) else set()
            target = metadata[metadata.document_id.isin(label_ids)]
            row = dict(ticker=ticker, feature_fiscal_year=feature_year, target_fiscal_year=target_year,
                       sample_selection_date=selected[selected.ticker == ticker].iloc[0].get("sample_selection_date", ""),
                       prediction_date=prediction.get("prediction_date", ""), target_period_start=prediction.get("target_period_start", ""),
                       target_period_end=prediction.get("target_period_end", ""),
                       financial_report_publication_date=_publication(financial), esg_report_publication_date=_publication(esg),
                       target_information_available_date=_publication(target), feature_document_ids=";".join(sorted(financial_ids | set(esg.document_id))))
            rows.append(validate_observation(row))
    return pd.DataFrame(rows, columns=TEMPORAL_FIELDS)
