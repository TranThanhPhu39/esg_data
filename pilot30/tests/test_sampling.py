"""Every observation in this module is synthetic and stays under tests/."""
import pandas as pd
import pytest

from pilot30.sample_selection import select_sample
from pilot30.sample_frame import build_frame, INPUT_FIELDS, PROVENANCE_FIELDS, MAPPING_FIELDS


def config():
    return dict(n=30, seed=42, size_quantiles=[1/3, 2/3], risk_threshold=1,
                minimum_per_stratum=1, base_year=2023, selection_date="2024-06-30",
                require_verified_fields=False, industry_system="synthetic")


def synthetic_frame():
    return pd.DataFrame([dict(ticker=f"SYN{i:03}", industry=f"test_sector_{i % 5}",
                             total_assets=1000 * (i+1), financial_risk_proxy=i % 4,
                             eligibility_status="eligible") for i in range(90)])


def test_seed_unique_size_and_input_order():
    frame = synthetic_frame()
    a, allocation, meta = select_sample(frame, config())
    b, _, _ = select_sample(frame.sample(frac=1, random_state=2), config())
    assert len(a) == 30 and a.ticker.nunique() == 30
    assert a.ticker.tolist() == b.ticker.tolist()
    assert allocation.allocated.sum() == 30
    assert set(a.size_group) == {"Large", "Medium", "Small"}
    assert set(a.risk_group) == {"risk", "healthy"}
    assert meta["shortfall"] == 0


def test_no_excluded_firms_or_future_label_dependence():
    frame = synthetic_frame()
    frame.loc[0, "eligibility_status"] = "excluded_or_review"
    a, _, _ = select_sample(frame, config())
    frame["future_fd"] = 1
    frame["esg_score"] = 100
    b, _, _ = select_sample(frame, config())
    assert "SYN000" not in set(a.ticker)
    assert a.ticker.tolist() == b.ticker.tolist()


def test_shortfall_and_overcapacity_minima():
    a, _, meta = select_sample(synthetic_frame().iloc[:7], config())
    assert len(a) == 7 and meta["shortfall"] == 23
    a, _, meta = select_sample(synthetic_frame(), config(), n=2)
    assert len(a) == 2 and meta["adjustments"]


def test_financial_sector_excluded_delisted_retained(tmp_path):
    rows = []
    for ticker, sector in [("SYNFIN", "F"), ("SYNDEL", "N")]:
        row = dict.fromkeys(INPUT_FIELDS, "")
        row.update(ticker=ticker, company_name="Synthetic only", exchange="HNX", industry_code=sector,
                   listing_date="2010-01-01", delisting_date="2023-09-01", listing_status="delisted",
                   fiscal_year="2023", total_assets="100", financial_risk_proxy="0.5", data_kind="real",
                   assets_available_date="2024-03-01", risk_available_date="2024-03-01", record_available_date="2024-03-01")
        rows.append(row)
    pd.DataFrame(rows).to_csv(tmp_path / "frame.csv", index=False)
    pd.DataFrame(columns=PROVENANCE_FIELDS).to_csv(tmp_path / "prov.csv", index=False)
    pd.DataFrame([dict(industry_code=s, industry="Synthetic sector", industry_system="synthetic",
                       is_financial=flag, source_url="https://example.invalid/test", verification_status="verified")
                  for s, flag in [("F", "true"), ("N", "false")]], columns=MAPPING_FIELDS).to_csv(tmp_path / "map.csv", index=False)
    frame, _, _ = build_frame(tmp_path / "frame.csv", tmp_path / "prov.csv", tmp_path / "map.csv", config())
    assert frame.iloc[0].eligibility_status != "eligible"
    assert frame.iloc[1].eligibility_status == "eligible"


def test_duplicate_identity_rejected():
    with pytest.raises(ValueError, match="unique"):
        select_sample(pd.concat([synthetic_frame(), synthetic_frame().iloc[:1]]), config())
