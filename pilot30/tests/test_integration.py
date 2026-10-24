"""Entirely synthetic integration fixture in pytest tmp_path, never outputs/ production data."""
import json
import shutil
from pathlib import Path

import pymupdf as fitz
import pandas as pd
import pytest
import yaml

from pilot30.cli import Pipeline, STAGES
from pilot30.common import atomic_csv, file_hash
from pilot30.esg_extractor import ESG_REVIEW_FIELDS
from pilot30.financial_extractor import REVIEW_FIELDS
from pilot30.report_collector import MANIFEST_FIELDS, document_id
from pilot30.sample_frame import INPUT_FIELDS, FRAME_FIELDS, PROVENANCE_FIELDS, MAPPING_FIELDS
from pilot30.temporal_validator import PREDICTION_FIELDS


def test_synthetic_reviewed_full_pipeline_and_statistics(tmp_path):
    root = tmp_path / "SYNTHETIC_ONLY"
    shutil.copytree(Path(__file__).parents[1] / "configs", root / "configs")
    config_path = root / "configs" / "sampling.yaml"
    sampling = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    sampling.update(n=2, selection_date="2024-04-01", historical_frame_complete=True)
    config_path.write_text(yaml.safe_dump(sampling), encoding="utf-8")
    pipeline = Pipeline(root, offline=True)
    pipeline.initialize()
    external = root / "data" / "external"
    frames, provenance = [], []
    for i in range(2):
        row = dict.fromkeys(INPUT_FIELDS, "")
        row.update(ticker=f"SYN{i}", company_name=f"SYNTHETIC ONLY {i}", exchange="HNX", industry_code="SYN_N",
                   listing_date="2010-01-01", listing_status="listed", fiscal_year="2023", total_assets=str(1000*(i+1)),
                   financial_risk_proxy=str(i*2), data_kind="real", assets_available_date="2024-03-01",
                   risk_available_date="2024-03-01", record_available_date="2024-03-01", data_source="https://example.invalid/synthetic")
        frames.append(row)
        for field in FRAME_FIELDS:
            if field != "size_group":
                provenance.append(dict(ticker=row["ticker"], fiscal_year="2023", field=field,
                                       source_url="https://example.invalid/synthetic", source_page=1,
                                       verification_status="verified", available_date="2024-03-01"))
    atomic_csv(pd.DataFrame(frames), external / "sample_frame.csv")
    atomic_csv(pd.DataFrame(provenance, columns=PROVENANCE_FIELDS), external / "frame_provenance.csv")
    atomic_csv(pd.DataFrame([dict(industry_code="SYN_N", industry="Synthetic Manufacturing", industry_system=sampling["industry_system"],
        is_financial=False, source_url="https://example.invalid/synthetic", verification_status="verified")], columns=MAPPING_FIELDS), external / "industry_mapping.csv")
    pipeline.execute("build-frame")
    pipeline.execute("select")
    assert len(pipeline.selected()) == 2
    manifest = []
    for ticker in ["SYN0", "SYN1"]:
        for year in [2023, 2024, 2025]:
            for kind in ["audited_financial", "annual"]:
                path = root / f"SYNTHETIC_{ticker}_{year}_{kind}.pdf"
                with fitz.open() as pdf:
                    page = pdf.new_page()
                    page.insert_text((40, 50), f"SYNTHETIC ONLY {ticker} {year} {kind}\nTotal assets  1000\nProfit before tax  50\nInterest expense  100\nEnvironment emissions energy. Employees training safety. Governance board audit.")
                    pdf.save(path)
                row = dict.fromkeys(MANIFEST_FIELDS, "")
                row.update(ticker=ticker, document_type=kind, fiscal_year=str(year), publication_date=f"{year+1}-03-01",
                    source_url=f"https://example.invalid/SYNTHETIC/{ticker}/{year}/{kind}.pdf", local_path=str(path),
                    source_verified=True, report_scope="consolidated", audited=True, version="synthetic-original", selected_for_analysis=True,
                    data_kind="real", publication_date_verified=True, publication_date_source_url="https://example.invalid/SYNTHETIC")
                row["document_id"] = document_id(row)
                manifest.append(row)
    atomic_csv(pd.DataFrame(manifest), external / "report_manifest.csv")
    pipeline.execute("download")
    pipeline.execute("extract-financial")
    pipeline.execute("extract-esg")
    metadata = pipeline.metadata()
    reviews = []
    for doc in metadata[metadata.document_type == "audited_financial"].to_dict("records"):
        for variable in pipeline.variables:
            if variable == "ebit":
                continue # Exercise derived EBIT.
            row = dict.fromkeys(REVIEW_FIELDS, "")
            value = "50" if variable == "pbt" else "100"
            if variable == "pbt" and doc["ticker"] == "SYN1":
                value = "-200"
            row.update(ticker=doc["ticker"], fiscal_year=doc["fiscal_year"], variable=variable, value=value, unit="VND", number_locale="en",
                document_id=doc["document_id"], document_hash=doc["file_hash"], source_page=1, column_fiscal_year=doc["fiscal_year"],
                status="approved", reviewer="Synthetic test reviewer", reviewed_at="2026-10-01")
            reviews.append(row)
    atomic_csv(pd.DataFrame(reviews, columns=REVIEW_FIELDS), external / "financial_reviews.csv")
    evidence = pd.read_csv(root / "data" / "interim" / "esg_evidence.csv")
    initial_scores = pd.read_csv(root / "data" / "processed" / "esg_scores.csv")
    esg_reviews = []
    for ticker in ["SYN0", "SYN1"]:
        for year in [2023, 2024]:
            for criterion in pipeline.rubric["criteria"]:
                found = evidence[(evidence.ticker == ticker) & (evidence.fiscal_year == year) & (evidence.criterion_id == criterion["id"])]
                row = dict.fromkeys(ESG_REVIEW_FIELDS, "")
                row.update(ticker=ticker, fiscal_year=str(year), criterion_id=criterion["id"], score="1", evidence_ids=found.iloc[0].evidence_id,
                    disclosure_status="low_disclosure", status="approved", reviewer="Synthetic test reviewer", reviewed_at="2026-10-01",
                    full_scope_reviewed=True, rubric_version=pipeline.rubric["version"])
                row["scope_hash"] = initial_scores[(initial_scores.ticker == ticker) & (initial_scores.fiscal_year == year)].iloc[0].scope_hash
                esg_reviews.append(row)
    atomic_csv(pd.DataFrame(esg_reviews), external / "esg_reviews.csv")
    atomic_csv(pd.DataFrame([dict(ticker=ticker, feature_fiscal_year=str(year), prediction_date=f"{year+1}-05-01", target_period_start="", target_period_end="")
                            for ticker in ["SYN0", "SYN1"] for year in [2023, 2024]], columns=PREDICTION_FIELDS), external / "predictions.csv")
    for stage in STAGES[3:]:
        pipeline.execute(stage)
    metrics = json.loads((root / "outputs" / "audit_metrics.json").read_text(encoding="utf-8"))
    assert metrics["fd_1"] == metrics["fd_0"] == 2
    assert metrics["fd_unknown"] == 0
    assert metrics["fd_rate"] == 0.5
    assert metrics["financial_values_accepted"] == metrics["financial_values_expected"] == 60
    assert metrics["analysis_ready_observations"] == 4
    # This flag concerns technical prerequisites in this isolated synthetic fixture only.
    assert metrics["pilot_complete"] is True
    baseline = file_hash(external / "financial_reviews.csv")
    raw = {str(p): file_hash(p) for p in (root / "data" / "raw").glob("*.pdf")}
    for stage in STAGES:
        pipeline.execute(stage)
    assert file_hash(external / "financial_reviews.csv") == baseline
    assert raw == {str(p): file_hash(p) for p in (root / "data" / "raw").glob("*.pdf")}
    # A changed review file must not be hidden by a stale report.
    with (external / "financial_reviews.csv").open("a", encoding="utf-8") as stream:
        stream.write("\n")
    with pytest.raises(ValueError, match="Stale upstream"):
        pipeline.execute("report")
