"""End-to-end runs use a temporary project: never production research data."""
import json
import shutil
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook

from pilot30.cli import Pipeline, STAGES, main
from pilot30.common import file_hash, write_workbook


def isolated_project(tmp_path):
    root = tmp_path / "isolated_synthetic_test_project"
    shutil.copytree(Path(__file__).parents[1] / "configs", root / "configs")
    return root


def test_empty_pipeline_honest_outputs_idempotent_and_dry_run(tmp_path):
    root = isolated_project(tmp_path)
    pipeline = Pipeline(root, offline=True)
    for stage in STAGES:
        pipeline.execute(stage)
    metrics = json.loads((root / "outputs" / "audit_metrics.json").read_text(encoding="utf-8"))
    assert metrics["selected_companies"] == 0
    assert metrics["fd_1"] == metrics["fd_0"] == metrics["fd_unknown"] == 0
    assert metrics["fd_rate"] is None and metrics["direct_text_rate"] is None
    assert metrics["pilot_complete"] is False
    for filename in ["pilot_30_companies.xlsx", "esgdq_pilot.xlsx", "financial_distress_pilot.xlsx", "pilot_summary.xlsx"]:
        wb = load_workbook(root / "outputs" / filename)
        assert wb.sheetnames and all(ws.freeze_panes == "A2" for ws in wb)
    snapshot = {str(p): file_hash(p) for p in root.rglob("*") if p.is_file()}
    assert main(["--project", str(root), "run", "--dry-run"]) == 0
    assert snapshot == {str(p): file_hash(p) for p in root.rglob("*") if p.is_file()}
    reviews = root / "data" / "external" / "financial_reviews.csv"
    raw_before = file_hash(reviews)
    for stage in STAGES:
        pipeline.execute(stage)
    assert file_hash(reviews) == raw_before


def test_external_excel_supported_and_not_overwritten(tmp_path):
    root = isolated_project(tmp_path)
    pipeline = Pipeline(root, offline=True)
    pipeline.initialize()
    frame = pipeline.inputs("predictions")
    frame.to_excel(root / "data" / "external" / "predictions.xlsx", index=False)
    original = file_hash(root / "data" / "external" / "predictions.xlsx")
    pipeline.initialize()
    assert pipeline.external("predictions").suffix == ".xlsx"
    assert file_hash(pipeline.external("predictions")) == original


def test_spreadsheet_source_text_not_executable_formula(tmp_path):
    path = tmp_path / "snapshot.xlsx"
    write_workbook(path, {"Evidence": pd.DataFrame([{"source": "=HYPERLINK(\"https://example.invalid\")"}])})
    wb = load_workbook(path)
    assert wb.active["A2"].data_type == "s"
