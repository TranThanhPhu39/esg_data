import pandas as pd
import pytest

from pilot30.esg_extractor import score_esg, EVIDENCE_FIELDS, ESG_REVIEW_FIELDS
from pilot30.report_collector import METADATA_FIELDS
from pilot30.temporal_validator import validate_observation


@pytest.mark.parametrize("financial,prediction,target,flag,design", [
    ("2025-04-01", "2025-01-01", "2026-03-01", "true", "invalid"),
    ("2025-04-01", "2025-05-01", "2026-03-01", "false", "within_year_forecast"),
    ("2024-05-01", "2024-12-01", "2026-03-01", "false", "full_future_period"),
    ("", "2025-05-01", "2026-03-01", "unknown", "within_year_forecast"),
    ("2025-04-01", "2026-04-01", "2026-03-01", "true", "invalid"),
    ("2025-04-01", "", "2026-03-01", "unknown", "unknown")])
def test_temporal_cutoffs(financial, prediction, target, flag, design):
    result = validate_observation(dict(feature_fiscal_year=2024, target_fiscal_year=2025,
        prediction_date=prediction, financial_report_publication_date=financial,
        esg_report_publication_date="2024-06-01", target_information_available_date=target))
    assert result["leakage_flag"] == flag
    assert result["forecast_design"] == design


def test_unknown_supplement_blocks_availability():
    result = validate_observation(dict(feature_fiscal_year=2024, target_fiscal_year=2025,
        prediction_date="2025-05-01", financial_report_publication_date="2025-04-01",
        esg_report_publication_date="2025-04-01", target_information_available_date="2026-03-01", additional_feature_dates=[""]))
    assert result["feature_available_at_prediction"] == "unknown"


def test_sampling_after_prediction_is_flagged():
    result = validate_observation(dict(feature_fiscal_year=2024, target_fiscal_year=2025,
        prediction_date="2025-05-01", financial_report_publication_date="2025-04-01",
        esg_report_publication_date="2025-04-01", target_information_available_date="2026-03-01", sample_selection_date="2026-01-01"))
    assert result["leakage_flag"] == "true"
    assert "sample_selected_after_prediction" in result["leakage_reason"]


@pytest.mark.parametrize("has_document,readable,expected", [(False, False, "missing_document"), (True, False, "extraction_error"), (True, True, "no_evidence_found")])
def test_missing_or_ocr_error_never_scores_zero(has_document, readable, expected):
    doc = dict.fromkeys(METADATA_FIELDS, "")
    doc.update(ticker="SYN", fiscal_year="2024", document_id="synthetic", document_type="annual", selected_for_analysis=True, download_status="cached")
    metadata = pd.DataFrame([doc] if has_document else [], columns=METADATA_FIELDS)
    pdf_status = pd.DataFrame([dict(document_id="synthetic", fully_readable=readable)])
    rubric = dict(version="synthetic-v1", status="provisional", criteria=[dict(id="E1", pillar="E", max_score=2, weight=1)])
    scores, totals = score_esg(pd.DataFrame([dict(ticker="SYN")]), [2024], metadata,
        pd.DataFrame(columns=EVIDENCE_FIELDS), pdf_status, pd.DataFrame(columns=ESG_REVIEW_FIELDS), rubric)
    assert scores.iloc[0].status == expected
    assert scores.iloc[0].score is None
    assert totals.iloc[0].esgdq is None
