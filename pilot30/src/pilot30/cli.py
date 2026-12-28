from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path

import pandas as pd

from .common import (atomic_csv, atomic_json, file_hash, load_config, read_table, truth, utc_now, write_workbook)
from .distress_label import FD_FIELDS, label_panel
from .esg_extractor import (ESG_REVIEW_FIELDS, EVIDENCE_FIELDS, SCORE_FIELDS, extract_evidence, score_esg)
from .financial_extractor import (CANDIDATE_FIELDS, REVIEW_FIELDS, VALUE_FIELDS, extract_candidates, resolve_values)
from .pdf_processor import process_pdf
from .quality_audit import audit_quality
from .report_collector import (Collector, MANIFEST_FIELDS, METADATA_FIELDS, document_id, expected_reports)
from .reporting import make_report
from .sample_frame import INPUT_FIELDS, MAPPING_FIELDS, PROVENANCE_FIELDS, build_frame
from .sample_selection import select_sample
from .temporal_validator import PREDICTION_FIELDS, TEMPORAL_FIELDS, validate_panel
from .discovery import Discovery, SEED_FIELDS, DISCOVERY_REVIEW_FIELDS, promote_reviewed

LOG = logging.getLogger("pilot30")
PDF_FIELDS = ["document_id", "ticker", "fiscal_year", "direct_text", "ocr_required", "ocr_complete", "fully_readable",
              "page_count", "processing_seconds", "cache_hit", "text_pages", "ocr_pages", "unreadable_pages", "error"]
TOTAL_FIELDS = ["ticker", "fiscal_year", "esgdq", "status", "rubric_version", "rubric_status", "criteria_reviewed"]
STAGES = ["build-frame", "select", "download", "extract-financial", "extract-esg", "compute-fd", "validate-time", "audit", "report"]
TEMPLATES = {"sample_frame": INPUT_FIELDS, "frame_provenance": PROVENANCE_FIELDS, "industry_mapping": MAPPING_FIELDS,
             "report_manifest": MANIFEST_FIELDS, "financial_reviews": REVIEW_FIELDS, "esg_reviews": ESG_REVIEW_FIELDS,
             "predictions": PREDICTION_FIELDS}
TEMPLATES.update(discovery_seeds=SEED_FIELDS, discovery_reviews=DISCOVERY_REVIEW_FIELDS)
PREREQUISITES = {"build-frame": [], "select": ["build-frame"], "download": ["select"],
                 "extract-financial": ["download"], "extract-esg": ["download"], "compute-fd": ["extract-financial"],
                 "validate-time": ["compute-fd", "extract-esg"], "audit": ["validate-time"], "report": ["audit"]}


class Pipeline:
    def __init__(self, root, offline=False, refresh=False):
        self.root = Path(root).resolve()
        self.project = load_config(root, "project")
        self.sampling = load_config(root, "sampling")
        self.sources = load_config(root, "data_sources")
        self.variables = load_config(root, "financial_variables")["variables"]
        self.rubric = load_config(root, "esgdq_rubric")
        self.offline = offline
        self.refresh = refresh
        self.interim = self.root / "data" / "interim"
        self.processed = self.root / "data" / "processed"
        self.out = self.root / "outputs"
        self.years = sorted(set(self.project["feature_years"] + self.project["target_years"]))
        if len(self.project["feature_years"]) != len(self.project["target_years"]) or not self.project["feature_years"]:
            raise ValueError("Feature and target year lists must be nonempty, equally sized and paired")
        if len(set(self.project["feature_years"])) != len(self.project["feature_years"]):
            raise ValueError("Duplicate feature years")
        if self.project["data_mode"] != "real":
            raise ValueError("Production CLI accepts only real mode; synthetic data belong exclusively in isolated tests")

    def external(self, name):
        base = self.root / "data" / "external" / name
        excel = base.with_suffix(".xlsx")
        return excel if excel.exists() else base.with_suffix(".csv")

    def initialize(self):
        for folder in [self.interim, self.processed, self.out, self.root / "data" / "raw", self.root / "data" / "external"]:
            folder.mkdir(parents=True, exist_ok=True)
        for name, columns in TEMPLATES.items():
            path = self.external(name)
            if not path.exists():
                atomic_csv(pd.DataFrame(columns=columns), path)

    def inputs(self, name):
        table = read_table(self.external(name), TEMPLATES[name])
        missing = set(TEMPLATES[name]) - set(table)
        if missing:
            raise ValueError(f"{name}: missing columns {sorted(missing)}")
        return table

    def required(self, folder, name, columns=None):
        path = folder / f"{name}.csv"
        if not path.exists():
            raise ValueError(f"Prerequisite missing: {path.name}. Run preceding CLI stages or 'run'.")
        return read_table(path, columns)

    def selected(self):
        return self.required(self.processed, "selected_companies")

    def metadata(self):
        return self.required(self.interim, "document_metadata", METADATA_FIELDS)

    def fingerprint(self):
        paths = sorted((self.root / "configs").glob("*.yaml")) + [self.external(n) for n in TEMPLATES]
        return {p.relative_to(self.root).as_posix(): file_hash(p) for p in paths if p.exists()}

    def stage_inputs(self, stage):
        configs = {"build-frame": ["sampling"], "select": ["sampling"], "download": ["project", "data_sources"],
                   "extract-financial": ["project", "financial_variables"], "extract-esg": ["project", "esgdq_rubric"],
                   "compute-fd": ["project"], "validate-time": ["project"], "audit": ["project", "sampling"], "report": []}
        external = {"build-frame": ["sample_frame", "frame_provenance", "industry_mapping"], "download": ["report_manifest"],
                    "extract-financial": ["financial_reviews"], "extract-esg": ["esg_reviews"], "validate-time": ["predictions"]}
        paths = [self.root / "configs" / f"{name}.yaml" for name in configs[stage]]
        paths += [self.external(name) for name in external.get(stage, [])]
        fingerprints = {str(p.relative_to(self.root)): file_hash(p) for p in paths if p.exists()}
        for parent in PREREQUISITES[stage]:
            fingerprints.update(self.stage_outputs(parent))
        return fingerprints

    def stage_outputs(self, stage):
        names = {"build-frame": [self.processed / "sample_frame.csv", self.processed / "frame_provenance.csv"],
                 "select": [self.processed / "selected_companies.csv", self.processed / "selection_status.json"],
                 "download": [self.interim / "document_metadata.csv"],
                 "extract-financial": [self.processed / "financial_values.csv"],
                 "extract-esg": [self.processed / "esg_scores.csv", self.processed / "esg_totals.csv"],
                 "compute-fd": [self.processed / "distress_labels.csv"],
                 "validate-time": [self.processed / "temporal_validation.csv"],
                 "audit": [self.out / "audit_metrics.json"], "report": [self.out / "pilot_report.md"]}
        return {str(p.relative_to(self.root)): file_hash(p) for p in names[stage] if p.exists()}

    def verify_upstream(self, stage, state, visited=None):
        visited = set() if visited is None else visited
        for parent in PREREQUISITES[stage]:
            if parent in visited:
                continue
            visited.add(parent)
            checkpoint = state.get(parent, {})
            if checkpoint.get("status") != "completed":
                raise ValueError(f"Run '{parent}' first, or run the whole pipeline")
            if checkpoint.get("dependencies") != self.stage_inputs(parent) or checkpoint.get("outputs") != self.stage_outputs(parent):
                raise ValueError(f"Stale upstream stage '{parent}': inputs/config or derived output changed. Rerun from '{parent}' or use 'run'.")
            self.verify_upstream(parent, state, visited)

    def execute(self, stage, **kwargs):
        self.initialize()
        state_path = self.interim / "checkpoints.json"
        state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
        self.verify_upstream(stage, state)
        start = time.monotonic()
        state[stage] = dict(status="running", started_at=utc_now(), inputs=self.fingerprint(), dependencies=self.stage_inputs(stage))
        atomic_json(state, state_path)
        LOG.info("Starting %s", stage)
        try:
            getattr(self, stage.replace("-", "_"))(**kwargs)
            state[stage].update(status="completed", seconds=time.monotonic()-start, outputs=self.stage_outputs(stage))
        except Exception as exc:
            state[stage].update(status="failed", error=str(exc), seconds=time.monotonic()-start)
            raise
        finally:
            atomic_json(state, state_path)
        LOG.info("Completed %s (%.3fs)", stage, time.monotonic()-start)

    def build_frame(self):
        frame, provenance, info = build_frame(self.external("sample_frame"), self.external("frame_provenance"),
                                              self.external("industry_mapping"), self.sampling)
        atomic_csv(frame, self.processed / "sample_frame.csv")
        atomic_csv(provenance, self.processed / "frame_provenance.csv")
        atomic_json(info, self.processed / "frame_status.json")
        if not info["historical_frame_complete"]:
            LOG.warning("Historical frame not attested complete. Input rows: %s", info["input_rows"])

    def select(self, n=None, seed=None):
        frame = self.required(self.processed, "sample_frame")
        selected, allocation, info = select_sample(frame, self.sampling, n, seed)
        atomic_csv(selected, self.processed / "selected_companies.csv")
        atomic_csv(allocation, self.processed / "sampling_allocation.csv")
        atomic_json(info, self.processed / "selection_status.json")
        write_workbook(self.out / "pilot_30_companies.xlsx", {
            "Companies": selected, "Allocation": allocation,
            "Selection": pd.DataFrame([dict(key=k, value=json.dumps(v, ensure_ascii=False)) for k,v in info.items()]),
            "Provenance": read_table(self.processed / "frame_provenance.csv", PROVENANCE_FIELDS),
        })
        if info["shortfall"]:
            LOG.warning("Sample shortfall: %s; no company observations fabricated", info["shortfall"])

    def download(self):
        selected = self.selected()
        manifest = self.inputs("report_manifest")
        manifest = manifest[manifest.ticker.isin(selected.ticker) & manifest.fiscal_year.astype(str).isin(map(str, self.years))]
        previous = read_table(self.interim / "document_metadata.csv", METADATA_FIELDS)
        # Preserve old cache index even if a manifest temporarily removes a document.
        archive = read_table(self.interim / "document_cache.csv", METADATA_FIELDS)
        history = pd.concat([archive, previous], ignore_index=True).drop_duplicates(["source_url", "file_hash"], keep="last")
        result = Collector(self.root, self.sources, offline=self.offline, refresh=self.refresh).collect(manifest, history)
        atomic_csv(result, self.interim / "document_metadata.csv")
        merged = pd.concat([history, result[result.download_status.isin(["downloaded", "cached"])]], ignore_index=True)
        atomic_csv(merged.drop_duplicates(["source_url", "file_hash"], keep="last"), self.interim / "document_cache.csv")
        atomic_csv(expected_reports(selected, self.project, result), self.out / "manual_report_queue.csv")

    def pdfs(self):
        """Process each document once; a cached result preserves the original measured parsing time."""
        metadata = self.metadata()
        statuses, content = [], {}
        for doc in metadata[metadata.download_status.isin(["downloaded", "cached"])].to_dict("records"):
            try:
                path = self.root / doc["local_path"]
                if file_hash(path) != doc["file_hash"]:
                    raise ValueError("raw_pdf_hash_changed")
                result = process_pdf(path, self.interim / "text_cache", self.project)
                pages = result["pages"]
                required = [p for p in pages if p["method"] != "pymupdf"]
                content[doc["document_id"]] = pages
                statuses.append(dict(document_id=doc["document_id"], ticker=doc["ticker"], fiscal_year=doc["fiscal_year"],
                    direct_text=bool(pages) and not required, ocr_required=bool(required),
                    ocr_complete=bool(required) and all(p["status"] == "ocr_success" for p in required), fully_readable=result["fully_readable"],
                    page_count=len(pages), processing_seconds=result["processing_seconds"], cache_hit=result["cache_hit"],
                    text_pages=sum(p["status"] == "text" for p in pages), ocr_pages=sum(p["status"] == "ocr_success" for p in pages),
                    unreadable_pages=sum(p["status"] not in {"text", "ocr_success"} for p in pages), error=""))
            except Exception as exc:
                LOG.warning("PDF %s: %s", doc["document_id"], exc)
                statuses.append(dict(document_id=doc["document_id"], ticker=doc["ticker"], fiscal_year=doc["fiscal_year"],
                    direct_text=False, ocr_required=True, ocr_complete=False, fully_readable=False, error=str(exc)))
        status = pd.DataFrame(statuses, columns=PDF_FIELDS)
        atomic_csv(status, self.interim / "pdf_status.csv")
        return content, status

    def extract_financial(self):
        pages, status = self.pdfs()
        metadata = self.metadata()
        candidates = []
        for doc in metadata[metadata.document_type == "audited_financial"].to_dict("records"):
            if doc["document_id"] in pages:
                candidates.append(extract_candidates(doc, pages[doc["document_id"]], self.variables))
        evidence = pd.concat(candidates, ignore_index=True) if candidates else pd.DataFrame(columns=CANDIDATE_FIELDS)
        atomic_csv(evidence, self.interim / "financial_candidates.csv")
        result = resolve_values(self.selected(), self.years, metadata, evidence, self.inputs("financial_reviews"), list(self.variables), self.project)
        # Distinguish unreadable reports from a readable report lacking a variable.
        bad = set(status.loc[~status.fully_readable.map(truth).astype(bool), "document_id"])
        for index, row in result.iterrows():
            if row.status not in {"approved", "derived", "invalid_review", "missing_report"}:
                docs = metadata[(metadata.ticker == row.ticker) & (metadata.fiscal_year.astype(str) == str(row.fiscal_year)) &
                                (metadata.document_type == "audited_financial") & metadata.selected_for_analysis.map(truth).astype(bool)]
                if set(docs.document_id) & bad:
                    result.loc[index, ["status", "missing_reason"]] = ["ocr_or_extraction_failed", "unreadable_financial_report"]
        atomic_csv(result, self.processed / "financial_values.csv")
        atomic_csv(result[result.review_required.map(truth).astype(bool)], self.out / "financial_review_queue.csv")

    def extract_esg(self):
        pages, status = self.pdfs()
        metadata = self.metadata()
        candidates = []
        for doc in metadata[metadata.document_type.isin(["annual", "sustainability", "governance"]) & metadata.selected_for_analysis.map(truth).astype(bool)].to_dict("records"):
            if doc["document_id"] in pages:
                candidates.append(extract_evidence(doc, pages[doc["document_id"]], self.rubric))
        evidence = pd.concat(candidates, ignore_index=True) if candidates else pd.DataFrame(columns=EVIDENCE_FIELDS)
        atomic_csv(evidence, self.interim / "esg_evidence.csv")
        scores, totals = score_esg(self.selected(), self.project["feature_years"], metadata, evidence, status,
                                   self.inputs("esg_reviews"), self.rubric)
        atomic_csv(scores, self.processed / "esg_scores.csv")
        atomic_csv(totals, self.processed / "esg_totals.csv")
        write_workbook(self.out / "esgdq_pilot.xlsx", {"Scores": totals, "Criteria": scores, "Evidence": evidence})

    def compute_fd(self):
        result = label_panel(self.selected(), self.project["target_years"], self.required(self.processed, "financial_values", VALUE_FIELDS), self.project)
        atomic_csv(result, self.processed / "distress_labels.csv")
        write_workbook(self.out / "financial_distress_pilot.xlsx", {"Labels": result, "Financial_values": self.required(self.processed, "financial_values")})

    def validate_time(self):
        result = validate_panel(self.selected(), self.project, self.inputs("predictions"), self.metadata(),
                                self.required(self.processed, "financial_values", VALUE_FIELDS), self.required(self.processed, "distress_labels", FD_FIELDS))
        atomic_csv(result, self.processed / "temporal_validation.csv")

    def audit(self):
        selected, metadata = self.selected(), self.metadata()
        values = self.required(self.processed, "financial_values", VALUE_FIELDS)
        scores = self.required(self.processed, "esg_scores", SCORE_FIELDS)
        labels = self.required(self.processed, "distress_labels", FD_FIELDS)
        temporal = self.required(self.processed, "temporal_validation", TEMPORAL_FIELDS)
        sampling = self.sampling.copy()
        info = json.loads((self.processed / "selection_status.json").read_text(encoding="utf-8"))
        sampling["n"] = info["requested"]
        metrics, tables = audit_quality(selected, metadata, self.required(self.interim, "pdf_status", PDF_FIELDS),
                                         values, scores, labels, temporal, self.project, sampling,
                                         frame=self.required(self.processed, "sample_frame"), selection_info=info)
        atomic_json(metrics, self.out / "audit_metrics.json")
        for name, table in tables.items():
            atomic_csv(table, self.interim / f"audit_{name}.csv")
        queues = []
        for table, source in [(values[values.review_required.map(truth).astype(bool)], "financial"),
                              (scores[scores.review_required.map(truth).astype(bool)], "esg"),
                              (temporal[temporal.temporal_status != "valid"], "temporal")]:
            table = table.copy()
            table["queue_type"] = source
            queues.append(table)
        atomic_csv(pd.concat(queues, ignore_index=True), self.out / "manual_review_queue.csv")

    def report(self):
        path = self.out / "audit_metrics.json"
        if not path.exists():
            raise ValueError("Run audit first")
        metrics = json.loads(path.read_text(encoding="utf-8"))
        tables = {name: read_table(self.interim / f"audit_{name}.csv") for name in
                  ["sample_distribution", "sampling_coverage", "financial_missingness", "missing_reasons", "fd_groups", "scaling", "company_timing"]}
        numeric_columns = {"companies", "expected", "accepted", "missing", "missing_rate", "count", "observations", "valid", "fd_1", "fd_0", "unknown", "fd_rate",
                           "expected_required_reports", "estimated_pdf_seconds", "estimated_manual_documents", "pdf_documents", "pdf_processing_seconds", "current_download_seconds"}
        numeric_columns.update(["eligible_candidates", "selected", "sample_share", "frame_share"])
        for table in tables.values():
            for column in set(table) & numeric_columns:
                table[column] = pd.to_numeric(table[column], errors="coerce")
        make_report(self.root, metrics, tables, self.metadata(), self.required(self.processed, "temporal_validation"),
                     read_table(self.out / "manual_report_queue.csv"), read_table(self.out / "manual_review_queue.csv"))

    def dry_run(self):
        return dict(mode="dry_run_no_mutations_no_network", root=str(self.root), stages=STAGES,
                    feature_years=self.project["feature_years"], target_years=self.project["target_years"],
                    frame_rows=len(self.inputs("sample_frame")), manifest_rows=len(self.inputs("report_manifest")),
                    historical_frame_complete=self.sampling["historical_frame_complete"],
                    selection_date=self.sampling.get("selection_date"), rubric_status=self.rubric["status"],
                    warning="No completed real pilot can be inferred from dry run or synthetic tests")


def find_root(explicit):
    if explicit:
        return Path(explicit)
    cwd = Path.cwd()
    if (cwd / "configs" / "project.yaml").exists():
        return cwd
    if (cwd / "pilot30" / "configs" / "project.yaml").exists():
        return cwd / "pilot30"
    raise ValueError("Project config not found. Run from project directory or use --project PATH")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Traceable ESGDQ/FD pilot; no embedded company data")
    parser.add_argument("--project", help="Directory containing configs and data")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init", help="Create missing input templates without overwriting existing files")
    materials = sub.add_parser("collect-materials", help="Collect real PDFs in a provisional cohort; preserve validated research inputs")
    materials.add_argument("--prepare", action="store_true", help="Fetch pinned source data and freeze a reproducible 30-company collection cohort")
    materials.add_argument("--offline", action="store_true")
    materials.add_argument("--tickers", help="Resume only these cohort tickers, comma-separated")
    materials.add_argument("--summary-only", action="store_true")
    materials.add_argument("--extract", action="store_true", help="Extract downloaded real PDFs into collection staging; no automatic approvals")
    materials.add_argument("--use-ocr", action="store_true", help="Use verified batch OCR artifact integrity for staging candidates")
    for name in ["discover", "discover-companies", "discover-reports"]:
        discovery = sub.add_parser(name, help="Find public company identities/report URLs; save unverified candidates only")
        discovery.add_argument("--offline", action="store_true")
        discovery.add_argument("--refresh", action="store_true")
        discovery.add_argument("--timeout", type=float)
        discovery.add_argument("--retries", type=int)
        discovery.add_argument("--source", action="append", help="Company source ID, repeatable")
        discovery.add_argument("--max-pages", type=int)
        discovery.add_argument("--limit-companies", type=int)
        discovery.add_argument("--tickers", help="Comma-separated tickers; defaults to selected sample, then bounded candidates")
        discovery.add_argument("--start-url", action="append", help="Issuer IR URL; requires exactly one --tickers value")
        discovery.add_argument("--probe-pdfs", action="store_true", help="Check a bounded PDF header; does not download full PDF")
    sub.add_parser("import-discovery", help="Merge explicitly approved discovery reviews; preserve existing input records")
    for stage in STAGES:
        command = sub.add_parser(stage)
        if stage == "select":
            command.add_argument("--n", type=int)
            command.add_argument("--seed", type=int)
        if stage == "download":
            command.add_argument("--offline", action="store_true")
            command.add_argument("--refresh", action="store_true", help="Revalidate/retrieve sources; preserve all raw file versions")
    run = sub.add_parser("run")
    run.add_argument("--dry-run", action="store_true", help="Read config/input schema and print plan only; no file mutations or network")
    run.add_argument("--offline", action="store_true", help="Import verified local PDFs/cache only")
    run.add_argument("--refresh", action="store_true")
    run.add_argument("--n", type=int)
    run.add_argument("--seed", type=int)
    run.add_argument("--discover", action="store_true", help="Discover companies first and report URLs after selection; candidates need separate review/import")
    args = parser.parse_args(argv)
    try:
        root = find_root(args.project)
        pipeline = Pipeline(root, offline=getattr(args, "offline", False), refresh=getattr(args, "refresh", False))
        if getattr(args, "dry_run", False):
            plan = pipeline.dry_run()
            if getattr(args, "discover", False):
                plan["optional_discovery_stages"] = ["discover-companies", "discover-reports (after select)"]
            print(json.dumps(plan, ensure_ascii=False, indent=2))
            return 0
        pipeline.initialize()
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=[
            logging.StreamHandler(), logging.FileHandler(pipeline.out / "pipeline.log", encoding="utf-8")], force=True)
        if args.command == "init":
            LOG.info("Input templates ready; existing external files preserved")
            return 0
        if args.command == "collect-materials":
            from .collection_batch import MaterialCollection
            materials = MaterialCollection(root, offline=args.offline)
            if args.prepare:
                materials.bootstrap()
                cohort = materials.cohort()
                print(cohort[["ticker", "exchange", "icbCode2", "size_group", "risk_group"]].to_string(index=False))
                return 0
            tickers = [t.strip().upper() for t in args.tickers.split(",") if t.strip()] if args.tickers else None
            if args.use_ocr and not args.extract:
                raise ValueError("--use-ocr requires --extract")
            if args.tickers is not None and not tickers:
                raise ValueError("--tickers requires at least one ticker")
            if args.extract:
                result = materials.extract(tickers, use_ocr=args.use_ocr)
            elif args.summary_only:
                result = materials.write_collection_report()
            else:
                result = materials.run(tickers)
            print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
            return 0
        if args.command in {"discover", "discover-companies", "discover-reports"}:
            for flag in ["max_pages", "limit_companies", "timeout"]:
                value = getattr(args, flag)
                if value is not None and value <= 0:
                    raise ValueError(f"--{flag.replace('_', '-')} must be positive")
            if args.retries is not None and args.retries < 0:
                raise ValueError("--retries must be nonnegative")
            discovery = Discovery(pipeline, timeout=args.timeout, retries=args.retries)
            states = []
            if args.command in {"discover", "discover-companies"}:
                states.append(discovery.companies(args.source, args.max_pages))
            if args.command in {"discover", "discover-reports"}:
                tickers = list(dict.fromkeys(t.strip().upper() for t in args.tickers.split(",") if t.strip())) if args.tickers else None
                states.append(discovery.reports(tickers=tickers, start_urls=args.start_url, limit=args.limit_companies,
                                                max_pages=args.max_pages, probe=args.probe_pdfs))
            print(json.dumps(states, ensure_ascii=False, indent=2))
            return 0
        if args.command == "import-discovery":
            print(json.dumps(promote_reviewed(pipeline), ensure_ascii=False, indent=2))
            return 0
        discovery = Discovery(pipeline) if getattr(args, "discover", False) else None
        if discovery:
            discovery.companies()
        stages = STAGES if args.command == "run" else [args.command]
        for stage in stages:
            if discovery and stage == "download":
                selected_tickers = pipeline.selected().ticker.tolist()
                # A run with an empty sample must not silently crawl arbitrary alphabetic firms.
                if selected_tickers:
                    discovery.reports(tickers=selected_tickers, limit=len(selected_tickers))
                else:
                    discovery.finish("reports_skipped", dict(companies_attempted=0, report_candidates=0,
                        warning="No selected companies; previous standalone report-discovery results preserved. Run discover-reports separately if building source coverage."))
            pipeline.execute(stage, **({"n": getattr(args, "n", None), "seed": getattr(args, "seed", None)} if stage == "select" else {}))
        atomic_json(dict(generated_at=utc_now(), command=args.command, input_hashes=pipeline.fingerprint()), pipeline.out / "run_manifest.json")
        if args.command in {"run", "report", "audit"}:
            metrics = json.loads((pipeline.out / "audit_metrics.json").read_text(encoding="utf-8"))
            print(json.dumps({k: metrics[k] for k in ["pilot_complete", "selected_companies", "reports_downloaded", "valid_icr", "fd_unknown"]}, indent=2))
        return 0
    except Exception as exc:
        LOG.error("%s", exc, exc_info=False)
        return 1
