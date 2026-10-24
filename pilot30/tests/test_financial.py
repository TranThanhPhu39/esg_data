import math

import pandas as pd
import pytest

from pilot30.distress_label import compute_icr, label_panel
from pilot30.financial_extractor import (normalize_unit, parse_amount, extract_candidates, resolve_values,
                                        CANDIDATE_FIELDS, REVIEW_FIELDS)
from pilot30.report_collector import METADATA_FIELDS


@pytest.mark.parametrize("raw,unit,locale,expected", [
    ("1.234,5", "triệu đồng", "vi", 1234500000), ("(1,234.5)", "thousand VND", "en", -1234500),
    ("0", "VND", "vi", 0), ("-", "VND", "vi", None), ("", "tỷ đồng", "vi", None),
    ("2", "nghìn đồng", "vi", 2000), ("2", "tỷ đồng", "vi", 2000000000)])
def test_unit_normalization(raw, unit, locale, expected):
    assert normalize_unit(raw, unit, locale) == expected


def test_unknown_units_and_ambiguous_amounts_rejected():
    with pytest.raises(ValueError):
        normalize_unit("100", "USD")
    with pytest.raises(ValueError):
        parse_amount("1.23.456", "vi")


@pytest.mark.parametrize("ebit,interest,label,status", [(100, 50, 0, "valid"), (50,50,0,"valid"),
    (49,50,1,"valid"), (-10,20,1,"valid"), (100,0,None,"undefined"), (100,None,None,"missing"),
    (None,20,None,"missing"), (10,-1,None,"review_required"), (float('nan'),1,None,"missing")])
def test_icr_edges(ebit, interest, label, status):
    result = compute_icr(ebit, interest)
    assert result["fd_label"] == label
    assert result["fd_label_status"] == status


def test_finance_expense_never_substitutes_for_interest():
    doc = dict(document_id="synthetic", ticker="SYN", fiscal_year=2023, file_hash="synthetic-hash")
    pages = [dict(page=1, text="Chi phí tài chính  9999\nChi phí lãi vay  10  20", method="synthetic", status="text")]
    result = extract_candidates(doc, pages, {"interest_expense": ["Chi phí lãi vay"]})
    assert len(result) == 1
    assert "9999" not in result.iloc[0].raw_line
    assert result.iloc[0].status == "pending_column_unit_review"


def test_reviewed_ebit_and_stale_review():
    selected = pd.DataFrame([dict(ticker="SYN")])
    metadata = pd.DataFrame([dict.fromkeys(METADATA_FIELDS, "")], dtype=object)
    metadata.loc[0, ["ticker","fiscal_year","document_type","audited","selected_for_analysis","download_status","report_scope","document_id","file_hash","page_count"]] = [
        "SYN", "2024", "audited_financial", True, True, "cached", "consolidated", "synthetic-doc", "hash1", 10]
    reviews = []
    for variable, value in [("pbt", "50"), ("interest_expense", "100")]:
        row = dict.fromkeys(REVIEW_FIELDS, "")
        row.update(ticker="SYN", fiscal_year="2024", variable=variable, value=value, unit="VND", number_locale="vi", document_id="synthetic-doc",
                   document_hash="hash1", source_page=2, column_fiscal_year="2024", status="approved", reviewer="Synthetic reviewer", reviewed_at="2025-04-01")
        reviews.append(row)
    config = dict(ebit_formula="pbt_plus_interest", zero_interest_policy="missing", icr_threshold=1)
    result = resolve_values(selected, [2024], metadata, pd.DataFrame(columns=CANDIDATE_FIELDS), pd.DataFrame(reviews),
                            ["ebit", "pbt", "interest_expense"], config)
    assert result[result.variable == "ebit"].iloc[0].value == 150
    assert label_panel(selected, [2024], result, config).iloc[0].icr == 1.5
    reviews[0]["document_hash"] = "stale"
    result = resolve_values(selected, [2024], metadata, pd.DataFrame(columns=CANDIDATE_FIELDS), pd.DataFrame(reviews),
                            ["ebit", "pbt", "interest_expense"], config)
    assert result[result.variable == "pbt"].iloc[0].status == "invalid_review"
    assert result[result.variable == "ebit"].iloc[0].value is None or pd.isna(result[result.variable == "ebit"].iloc[0].value)
