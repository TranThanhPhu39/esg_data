"""Resumable, local page OCR of the collection; never approves research inputs."""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, wait, FIRST_COMPLETED

import pymupdf as fitz

from .common import atomic_json, file_hash, utc_now

VERSION = "page-ocr-v1"


def text_quality(text):
    visible = [c for c in text if not c.isspace()]
    bad = sum(c == "\ufffd" or (ord(c) < 32 and c not in "\n\r\t") for c in visible)
    return dict(characters=len(text.strip()), replacement_or_control_ratio=bad / max(1, len(visible)))


def ocr_reason(text, image_coverage, minimum=40):
    quality = text_quality(text)
    if quality["characters"] < minimum:
        return "short_native_text"
    if quality["replacement_or_control_ratio"] > .02:
        return "damaged_native_encoding"
    if image_coverage >= .65 and quality["characters"] < 160:
        return "image_page_with_short_text_layer"
    return ""


def parse_tsv(tsv):
    words = []
    # Tesseract TSV contains literal quote characters, not CSV-escaped fields.
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        if row.get("level") != "5" or not row.get("text", "").strip():
            continue
        try:
            conf = float(row["conf"])
            if conf >= 0:
                words.append((row["text"], conf))
        except (ValueError, KeyError):
            continue
    if not words:
        return dict(word_count=0, mean_confidence=None, low_confidence_word_fraction=None)
    return dict(word_count=len(words), mean_confidence=sum(c for _, c in words)/len(words),
                low_confidence_word_fraction=sum(c < 50 for _, c in words)/len(words))


def classify_ocr(text, quality, error="", minimum=40):
    if error:
        return "ocr_error"
    if len(text.strip()) < minimum:
        return "ocr_sparse_or_blank_review"
    if quality.get("mean_confidence") is None or quality["mean_confidence"] < 70:
        return "ocr_low_confidence_review"
    if quality["low_confidence_word_fraction"] > .30 or text_quality(text)["replacement_or_control_ratio"] > .02:
        return "ocr_low_confidence_review"
    return "ocr_text_candidate"


def page_path(cache, digest, number):
    return Path(cache) / digest / f"page_{number:04}.json"


def load_page(path, signature, digest, number):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if (data["settings_id"], data["file_hash"], data["page"]) != (signature, digest, number):
            return None
        if "text" not in data or "status" not in data:
            return None
        if data.get("text_sha256") != hashlib.sha256(data["text"].encode("utf-8")).hexdigest():
            return None
        if data.get("tsv_file") and not (Path(path).parent / data["tsv_file"]).is_file():
            return None
        return data
    except (OSError, ValueError, KeyError, TypeError):
        return None


def load_candidate_corpus(root, hashes):
    """Read a published batch snapshot with matching manifest and page checksums."""
    out = Path(root) / "outputs/ocr"
    corpus = out / "corpus.jsonl"
    if not corpus.is_file():
        return "missing_corpus", {}
    try:
        summary = json.loads((out / "ocr_status.json").read_text(encoding="utf-8"))
        manifest = json.loads((out / "run_manifest.json").read_text(encoding="utf-8"))
        signature = summary["settings_id"]
        if (signature != manifest["settings_id"] or signature != settings_id(manifest["settings"])
                or not summary["source_pdf_hashes_unchanged"]):
            return "invalid_corpus_settings", {}
        digest = hashlib.sha256()
        pages = {}
        count = 0
        with corpus.open("rb") as stream:
            for line in stream:
                digest.update(line)
                count += 1
                row = json.loads(line)
                identity = row["file_hash"]
                number = row["page"]
                if identity not in hashes:
                    continue
                document = pages.setdefault(identity, {})
                if (row["settings_id"] != signature or type(number) is not int or number < 1
                        or number in document
                        or hashlib.sha256(row["text"].encode("utf-8")).hexdigest() != row["text_sha256"]):
                    return "invalid_corpus_page", {}
                if row["status"] == "ocr_text_candidate" and (
                        row["selected_text_source"] not in {"ocr", "ocr_orientation_retry"}
                        or row["method"] != "tesseract"
                        or row["text"] != row["ocr_text"]
                        or len(row["text"].strip()) < manifest["settings"]["minimum_page_chars"]):
                    return "invalid_corpus_page", {}
                document[number] = row
        if digest.hexdigest() != summary["corpus_sha256"] or count != summary["corpus_pages"]:
            return "invalid_corpus_integrity", {}
        return summary["status"] if pages else "no_matching_corpus_pages", pages
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return "invalid_corpus_artifacts", {}


def _atomic_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(text, encoding="utf-8")
    os.replace(temp, path)


def engine_settings(executable, languages="vie+eng", dpi=300, psm=3):
    exe = str(Path(executable).resolve())
    version = subprocess.run([exe, "--version"], capture_output=True, check=True).stdout.decode("utf-8", "replace").splitlines()[0]
    available = subprocess.run([exe, "--list-langs"], capture_output=True, check=True).stdout.decode("utf-8", "replace")
    missing = [lang for lang in languages.split("+") if lang not in available.splitlines()]
    if missing:
        raise ValueError(f"Missing Tesseract languages: {missing}")
    # Resolve the engine's actual tessdata directory, including TESSDATA_PREFIX.
    first_line = available.splitlines()[0]
    tessdata = Path(first_line.split('"')[1]) if '"' in first_line else Path(exe).parent / "tessdata"
    models = {lang: file_hash(tessdata / f"{lang}.traineddata") for lang in languages.split("+")}
    return dict(version=VERSION, engine=version, executable=exe, executable_sha256=file_hash(exe),
                languages=languages, language_model_sha256=models, dpi=dpi, psm=psm,
                minimum_page_chars=40, ocr_mean_confidence_review_threshold=70,
                preprocessing="grayscale_render_white_background_no_crop", omp_threads=1,
                timeout_seconds=120, pymupdf_version=fitz.VersionBind)


def settings_id(settings):
    return hashlib.sha256(json.dumps(settings, sort_keys=True).encode()).hexdigest()[:24]


def build_plan(root, settings, metadata=None):
    root = Path(root).resolve()
    metadata = Path(metadata) if metadata is not None else root / "outputs/collection/document_metadata.csv"
    with metadata.open(encoding="utf-8-sig", newline="") as stream:
        rows = [r for r in csv.DictReader(stream) if r["download_status"] in {"downloaded", "cached"}]
    grouped = {}
    for row in rows:
        grouped.setdefault(row["file_hash"], []).append(row)
    documents, pages = [], []
    fitz.TOOLS.mupdf_display_errors(False)
    for doc_index, (digest, refs) in enumerate(grouped.items(), 1):
        source = (root / refs[0]["local_path"]).resolve()
        if not source.is_relative_to(root / "data/raw"):
            raise ValueError(f"Source outside raw collection: {source}")
        if file_hash(source) != digest:
            raise ValueError(f"Source hash mismatch: {source}")
        with fitz.open(source) as pdf:
            if any(int(r["page_count"]) != len(pdf) for r in refs):
                raise ValueError(f"Page count mismatch: {source}")
            documents.append(dict(file_hash=digest, local_path=refs[0]["local_path"], page_count=len(pdf), references=refs))
            for index, page in enumerate(pdf):
                native = page.get_text("text", sort=True)
                coverage = 0.0
                if len(native.strip()) < 160:
                    area = max(1, page.rect.get_area())
                    coverage = min(1, sum((fitz.Rect(im["bbox"]) & page.rect).get_area()
                                          for im in page.get_image_info()) / area)
                reason = ocr_reason(native, coverage, settings["minimum_page_chars"])
                pages.append(dict(file_hash=digest, local_path=refs[0]["local_path"], page=index+1,
                                  native_text=native, image_coverage=coverage, ocr_reason=reason,
                                  rotation=page.rotation, width_points=page.rect.width, height_points=page.rect.height))
        if doc_index % 20 == 0:
            print(json.dumps(dict(status="planning", documents=doc_index, total_documents=len(grouped), pages=len(pages))), flush=True)
    return dict(generated_at=utc_now(), metadata_sha256=file_hash(metadata), settings=settings,
                settings_id=settings_id(settings), documents=documents, pages=pages)


def process_page(job):
    """A worker uses its own MuPDF process; no unsafe shared PDF threads."""
    page, settings, root, cache, signature = job
    digest, number = page["file_hash"], page["page"]
    destination = page_path(cache, digest, number)
    cached = load_page(destination, signature, digest, number)
    if cached is not None:
        return dict(file_hash=digest, page=number, status=cached["status"], cached=True)
    start = time.monotonic()
    result = dict(page, settings_id=signature, generated_at=utc_now(), review_status="not_reviewed",
                  native_text_sha256=hashlib.sha256(page["native_text"].encode("utf-8")).hexdigest(),
                  ocr_text="", text=page["native_text"], method="pymupdf", status="native_text_unreviewed",
                  error="", engine_stderr="", tsv_file="", word_count=0,
                  mean_confidence=None, low_confidence_word_fraction=None)
    if page["ocr_reason"]:
        result["method"] = "tesseract"
        try:
            fitz.TOOLS.mupdf_display_errors(False)
            temp_root = Path(cache) / "tmp"
            temp_root.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=temp_root, prefix="page_") as work:
                image_path = Path(work) / "input.png"
                output = Path(work) / "recognized"
                with fitz.open(Path(root) / page["local_path"]) as pdf:
                    pix = pdf[number-1].get_pixmap(dpi=settings["dpi"], colorspace=fitz.csGRAY, alpha=False)
                    pix.save(image_path)
                    result.update(render_width=pix.width, render_height=pix.height)
                    del pix
                env = dict(os.environ, OMP_THREAD_LIMIT="1")
                command = [settings["executable"], str(image_path), str(output), "-l", settings["languages"],
                           "--dpi", str(settings["dpi"]), "--psm", str(settings["psm"]), "txt", "tsv"]
                run = subprocess.run(command, capture_output=True, env=env, timeout=settings["timeout_seconds"])
                result["engine_exit_code"] = run.returncode
                result["engine_stderr"] = run.stderr.decode("utf-8", "replace")[-4000:]
                if run.returncode:
                    raise RuntimeError(f"tesseract_exit_{run.returncode}: {result['engine_stderr']}")
                recognized = output.with_suffix(".txt").read_text(encoding="utf-8")
                tsv_bytes = output.with_suffix(".tsv").read_bytes()
                result.update(parse_tsv(tsv_bytes.decode("utf-8")))
                destination.parent.mkdir(parents=True, exist_ok=True)
                tsv_path = destination.with_suffix(".tsv.gz")
                temp_tsv = tsv_path.with_suffix(".gz.tmp")
                temp_tsv.write_bytes(gzip.compress(tsv_bytes, mtime=0))
                os.replace(temp_tsv, tsv_path)
                result.update(ocr_text=recognized, tsv_file=tsv_path.name,
                              tsv_sha256=hashlib.sha256(tsv_bytes).hexdigest())
                # Preserve both original streams; selection is mechanical, never approval.
                if len(recognized.strip()) >= len(page["native_text"].strip()):
                    result["text"] = recognized
                    result["selected_text_source"] = "ocr"
                else:
                    result["selected_text_source"] = "native_fallback"
        except Exception as exc:
            result["error"] = f"{type(exc).__name__}: {exc}"
        result["status"] = classify_ocr(result["ocr_text"], result, result["error"], settings["minimum_page_chars"])
    result["text_sha256"] = hashlib.sha256(result["text"].encode("utf-8")).hexdigest()
    result["processing_seconds"] = time.monotonic()-start
    # Compact page JSON retains the complete native and OCR streams without a keyword filter.
    _atomic_text(destination, json.dumps(result, ensure_ascii=False, allow_nan=False))
    return dict(file_hash=digest, page=number, status=result["status"], cached=False)


def _write_csv(path, rows, fields):
    with io.StringIO(newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
        _atomic_text(path, "\ufeff" + stream.getvalue())


def refresh_quality(root):
    """Recompute review signals from the immutable OCR TSV, without rerunning recognition."""
    root=Path(root).resolve()
    out=root/"outputs/ocr"
    manifest=json.loads((out/"run_manifest.json").read_text(encoding="utf-8"))
    if manifest["status"] == "running":
        raise ValueError("Wait for the main OCR producer before refreshing quality")
    repair_path=out/"orientation_repairs.json"
    if repair_path.exists() and json.loads(repair_path.read_text(encoding="utf-8"))["status"] == "running":
        raise ValueError("Wait for orientation repairs before refreshing quality")
    cache=root/manifest["cache_path"]
    processed=changed=status_changed=selection_flags=0
    for path in cache.glob("*/page_*.json"):
        data=load_page(path,manifest["settings_id"],path.parent.name,int(path.stem.split("_")[-1]))
        if data is None or not data.get("tsv_file"):
            continue
        raw=gzip.decompress((path.parent/data["tsv_file"]).read_bytes())
        if hashlib.sha256(raw).hexdigest()!=data["tsv_sha256"]:
            raise ValueError(f"TSV checksum mismatch: {path}")
        quality=parse_tsv(raw.decode("utf-8"))
        previous={k:data.get(k) for k in ["word_count","mean_confidence","low_confidence_word_fraction","status"]}
        metrics_changed=any(data.get(k)!=v for k,v in quality.items())
        data.update(quality)
        data["status"]=classify_ocr(data["ocr_text"],quality,data.get("error",""))
        first=data.get("first_pass")
        if first and first.get("tsv_file"):
            first_raw=gzip.decompress((path.parent/first["tsv_file"]).read_bytes())
            if hashlib.sha256(first_raw).hexdigest()!=first["tsv_sha256"]:
                raise ValueError(f"First-pass TSV checksum mismatch: {path}")
            first_quality=parse_tsv(first_raw.decode("utf-8"))
            first.update(first_quality)
            first["status"]=classify_ocr(first["ocr_text"],first_quality)
            from .ocr_repair import prefer_retry
            if not prefer_retry(first,data["ocr_text"],quality):
                data["status"]="ocr_low_confidence_review"
                data["orientation_checked"]["selection_recheck"]="needs_review_after_literal_tsv_parse"
                selection_flags+=1
        elif metrics_changed and data["status"] in {"ocr_low_confidence_review","ocr_sparse_or_blank_review"}:
            check=data.get("orientation_checked",{})
            if check.get("result")=="no_rotation_selected" and check.get("angle",0) in {90,180,270}:
                data.setdefault("orientation_check_history",[]).append(check)
                data["orientation_checked"]={**check,"result":"quality_refresh_retry_pending"}
        if metrics_changed or previous["status"]!=data["status"]:
            data.setdefault("quality_refresh_history",[]).append(dict(previous=previous,at=utc_now()))
            changed+=1
        status_changed+=previous["status"]!=data["status"]
        data["quality_assessment_version"]="literal-tsv-v2"
        _atomic_text(path,json.dumps(data,ensure_ascii=False,allow_nan=False))
        processed+=1
    result=dict(generated_at=utc_now(),version="literal-tsv-v2",ocr_pages_recomputed=processed,
                pages_with_changed_metrics=changed,pages_with_changed_status=status_changed,
                orientation_selection_review_flags=selection_flags,
                text_and_source_unchanged=True,description="Only word confidence/review metadata recomputed from retained TSV")
    atomic_json(result,out/"quality_refresh.json")
    print(json.dumps(result),flush=True)
    return result


def supplement_native(root,workers=2):
    """OCR ambiguous image-heavy pages with 160-599 native characters as an additional pass."""
    root=Path(root).resolve()
    out=root/"outputs/ocr"
    plan=json.loads((out/"page_plan.json").read_text(encoding="utf-8"))
    signature=plan["settings_id"]
    settings=plan["settings"]
    cache=root/"data/interim/ocr"/signature
    supplemental_cache=cache/"native_supplement_cache"
    supplemental_cache.mkdir(parents=True,exist_ok=True)
    groups={}
    for page in plan["pages"]:
        if not page["ocr_reason"] and len(page["native_text"].strip())<600:
            groups.setdefault(page["local_path"],[]).append(page)
    candidates=[]
    for source,pages in groups.items():
        if file_hash(root/source)!=pages[0]["file_hash"]:
            raise ValueError("Supplement source hash mismatch")
        with fitz.open(root/source) as pdf:
            for page in pages:
                image_page=pdf[page["page"]-1]
                coverage=min(1,sum((fitz.Rect(im["bbox"]) & image_page.rect).get_area()
                                   for im in image_page.get_image_info())/max(1,image_page.rect.get_area()))
                if coverage>=.65:
                    candidates.append({**page,"image_coverage":coverage,"ocr_reason":"native_image_supplement_under600"})
    extension=dict(version="native-image-supplement-v1",base_settings_id=signature,
                   maximum_native_characters_exclusive=600,minimum_image_coverage=.65,
                   reason="Check image content not represented by a short native layer; retain both streams")
    extension_id=settings_id(extension)
    record=dict(started_at=utc_now(),status="running",settings=extension,selection_extension_id=extension_id,
                pages_requested=len(candidates),pages_completed=0,pages=[{k:p[k] for k in ["file_hash","page","local_path"]} for p in candidates])
    atomic_json(record,out/"native_image_supplement.json")
    jobs=[(p,settings,str(root),str(supplemental_cache),signature) for p in candidates]
    # Workers write to a separate cache; publish only completed page checkpoints.
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for result in pool.map(process_page,jobs,chunksize=1):
            origin=page_path(supplemental_cache,result["file_hash"],result["page"])
            data=load_page(origin,signature,result["file_hash"],result["page"])
            if data is None:
                raise ValueError("Missing supplemental page checkpoint")
            destination=page_path(cache,result["file_hash"],result["page"])
            existing=load_page(destination,signature,result["file_hash"],result["page"])
            # Rerunning the extension must not overwrite subsequent orientation fixes.
            if existing is None or not existing.get("selection_extension_id"):
                data["selection_extension_id"]=extension_id
                data["selection_extension"]=extension
                data["native_first_pass_status"]=existing["status"] if existing else "missing_native_checkpoint"
                if data.get("tsv_file"):
                    shutil.copyfile(origin.parent/data["tsv_file"],destination.parent/data["tsv_file"])
                _atomic_text(destination,json.dumps(data,ensure_ascii=False,allow_nan=False))
            record["pages_completed"]+=1
            if record["pages_completed"]%25==0:
                atomic_json(record,out/"native_image_supplement.json")
                print(json.dumps(dict(status="native_supplement",completed=record["pages_completed"],total=len(candidates))),flush=True)
    record.update(status="completed",finished_at=utc_now())
    atomic_json(record,out/"native_image_supplement.json")
    return record


def summarize(root, plan, cache, out):
    root, cache, out = Path(root), Path(cache), Path(out)
    signature = plan["settings_id"]
    counts = Counter()
    page_rows, documents, review = [], [], []
    text_dir = out / "text"
    text_dir.mkdir(parents=True, exist_ok=True)
    corpus_tmp = out / "corpus.jsonl.tmp"
    processed = 0
    with corpus_tmp.open("w", encoding="utf-8", newline="\n") as corpus:
        for doc in plan["documents"]:
            statuses, segments = Counter(), []
            for number in range(1, doc["page_count"]+1):
                path = page_path(cache, doc["file_hash"], number)
                data = load_page(path, signature, doc["file_hash"], number)
                if data is None:
                    statuses["pending"] += 1
                    counts["pending"] += 1
                    continue
                processed += 1
                # Reviewed text may combine two orientations or a manual correction.
                # Only the original OCR and orientation retry qualify for automatic extraction.
                if data.get("followup_review") and data["status"] == "ocr_text_candidate":
                    data["status"] = "ocr_followup_review"
                counts[data["status"]] += 1
                statuses[data["status"]] += 1
                row = {k: data.get(k, "") for k in ["file_hash", "page", "method", "status", "ocr_reason", "mean_confidence",
                                                      "low_confidence_word_fraction", "word_count", "error", "text_sha256"]}
                row.update(native_characters=len(data["native_text"].strip()), ocr_characters=len(data["ocr_text"].strip()),
                           text_characters=len(data["text"].strip()), page_json=str(path.relative_to(root)).replace("\\", "/"),
                           rotation_correction_clockwise=data.get("rotation_correction_clockwise",0),
                           selection_extension_id=data.get("selection_extension_id",""),
                           quality_assessment_version=data.get("quality_assessment_version","first_pass"),
                           review_status="not_reviewed")
                followup=data.get("followup_review",{})
                row.update(agent_review_outcome=followup.get("outcome",""),
                           agent_review_scope=followup.get("scope",""),
                           review_revision=followup.get("revision",""),
                           has_unresolved_text=followup.get("has_unresolved_text", ""),
                           unresolved_regions=json.dumps(followup.get("unresolved_regions", []), ensure_ascii=False))
                page_rows.append(row)
                if data["status"] not in {"native_text_unreviewed", "ocr_text_candidate"}:
                    review.append(row)
                corpus.write(json.dumps(dict(file_hash=doc["file_hash"], page=number, text=data["text"],
                                             native_text=data["native_text"], ocr_text=data["ocr_text"],
                                             page_json=row["page_json"],
                                             selected_text_source=data.get("selected_text_source","native"),
                                             rotation_correction_clockwise=data.get("rotation_correction_clockwise",0),
                                             method=data["method"], status=data["status"], settings_id=signature,
                                             text_sha256=data["text_sha256"], review_status="not_reviewed",
                                             followup_review=followup,
                                             followup_history=data.get("followup_history",[]),
                                             auxiliary_recognition=data.get("auxiliary_recognition",{}),
                                             document_ids=[r["document_id"] for r in doc["references"]],
                                             tickers=sorted(set(r["ticker"] for r in doc["references"]))), ensure_ascii=False)+"\n")
                segments.append(f"[PAGE {number}]\n"+data["text"])
            text_file = text_dir / f"{doc['file_hash']}.txt"
            _atomic_text(text_file, "\n\f\n".join(segments))
            for ref in doc["references"]:
                documents.append(dict(document_id=ref["document_id"], ticker=ref["ticker"], fiscal_year=ref["fiscal_year"],
                                      document_type=ref["document_type"], file_hash=doc["file_hash"], page_count=doc["page_count"],
                                      pages_processed=doc["page_count"]-statuses["pending"], native_pages=statuses["native_text_unreviewed"],
                                      ocr_text_candidate_pages=statuses["ocr_text_candidate"],
                                      ocr_low_confidence_pages=statuses["ocr_low_confidence_review"],
                                      sparse_or_blank_pages=statuses["ocr_sparse_or_blank_review"], ocr_error_pages=statuses["ocr_error"],
                                      pending_pages=statuses["pending"], text_path=str(text_file.relative_to(root)).replace("\\", "/"),
                                      source_pdf=ref["local_path"], source_url=ref["source_url"], review_status="not_reviewed"))
    os.replace(corpus_tmp, out / "corpus.jsonl")
    if page_rows:
        _write_csv(out / "page_index.csv", page_rows, list(page_rows[0]))
        _write_csv(out / "manual_review_pages.csv", review, list(page_rows[0]))
    if documents:
        _write_csv(out / "document_index.csv", documents, list(documents[0]))
        browse = ["# Mở văn bản OCR theo doanh nghiệp và năm", "",
                  "Năm/loại báo cáo lấy từ metadata ứng viên, chưa được OCR xác minh. Tất cả nội dung còn chưa được duyệt. "
                  "Text là toàn bộ PDF, giữ số trang vật lý; số trang đã xử lý không phải số trang đã kiểm tra đúng.", "",
                  "| Mã | Năm ứng viên | Loại tài liệu | ID | Trang đã xử lý/tổng | Text | PDF gốc |",
                  "| --- | --- | --- | --- | --- | --- | --- |"]
        for doc in sorted(documents, key=lambda d:(d["ticker"],str(d["fiscal_year"]),d["document_type"],d["document_id"])):
            text_link = "text/"+Path(doc["text_path"]).name
            browse.append(f"| {doc['ticker']} | {doc['fiscal_year']} | {doc['document_type']} | {doc['document_id']} | "
                          f"{doc['pages_processed']}/{doc['page_count']} | [Text]({text_link}) | [PDF](../../{doc['source_pdf']}) |")
        _atomic_text(out/"documents.md", "\n".join(browse)+"\n")
    source_ok = all(file_hash(root/d["local_path"]) == d["file_hash"] for d in plan["documents"])
    summary = dict(generated_at=utc_now(), settings_id=signature, engine=plan["settings"]["engine"],
                   status="completed" if counts["pending"] == 0 else "partial", unique_pdf_files=len(plan["documents"]),
                   metadata_records=len(documents), companies=len(set(d["ticker"] for d in documents)),
                   unique_pages=len(plan["pages"]), pages_processed=processed,
                   ocr_pages_requested=sum(bool(p["ocr_reason"]) for p in page_rows),
                   supplemental_ocr_pages=sum(bool(p["selection_extension_id"]) for p in page_rows),
                   rotation_corrected_pages=sum(bool(p["rotation_correction_clockwise"]) for p in page_rows),
                   page_status_counts=dict(counts), manual_review_flagged_pages=len(review),
                   source_pdf_hashes_unchanged=source_ok, corpus_sha256=file_hash(out/"corpus.jsonl"),
                   corpus_pages=processed, approved_ocr_pages=0, approved_esgdq_scores=0,
                   review_status="not_reviewed", numeric_table_validation="not_performed")
    summary["agent_compared_pages"]=sum(bool(p["review_revision"]) for p in page_rows)
    if not source_ok:
        raise ValueError("Raw source changed during OCR")
    atomic_json(summary, out/"ocr_status.json")
    report = ["# Kết quả trích xuất text và OCR lô 30 doanh nghiệp", "",
              "Kết quả máy tạo, **chưa được duyệt nội dung**. Ngày giờ bên trong JSON lưu UTC; ngày chạy xem manifest.", "",
              f"Đã xử lý {processed}/{len(plan['pages'])} trang duy nhất từ {len(plan['documents'])} PDF; "
              f"liên kết {len(documents)} bản metadata, {summary['companies']} doanh nghiệp.", "",
              "Đếm trang theo hash PDF, không cộng lại các bản metadata trùng tệp. Không đồng nhất số trang với số quan sát ESG doanh nghiệp–năm.", "",
              "| Trạng thái máy | Số trang |", "| --- | --- |"]
    report += [f"| {key} | {value} |" for key, value in sorted(counts.items())]
    report += ["", f"Số trang có cờ cần kiểm tra: **{len(review)}**. Các trang còn lại vẫn chưa có người duyệt; "
               "độ tin cậy Tesseract không phải tỷ lệ chính xác đã được kiểm định.", "",
               "- [Mở text/PDF theo mã doanh nghiệp và năm](documents.md)",
               "- [Chỉ mục doanh nghiệp, tài liệu và đường dẫn text](document_index.csv)",
               "- [Chỉ mục từng trang và trạng thái](page_index.csv)",
               "- [Danh sách trang có cờ cần kiểm tra](manual_review_pages.csv)",
               "- [Toàn bộ văn bản theo trang JSONL](corpus.jsonl)",
               "- [Thông số, hash mô hình và nguồn](run_manifest.json)", "",
               "Văn bản đầy đủ được giữ độc lập bộ lọc ESG. Mỗi tệp text dùng [PAGE n] và ký tự form-feed để phân trang; "
               "chỉ mục nối tới mã chứng khoán, năm ứng viên, loại tài liệu và PDF gốc. Metadata năm/scope chưa được xác minh bởi OCR.", "",
               "Cache từng trang giữ riêng native_text, ocr_text, text được chọn, SHA-256 nguồn/văn bản và thiết lập OCR. "
               "TSV nén gzip lưu tọa độ/từ/độ tin cậy để có thể đối chiếu bảng và bố cục; chưa chuyển các bảng scan thành số liệu tài chính đã duyệt.", "",
               "Trang ít chữ có thể là bìa, ảnh, trang trống hoặc nhận dạng thất bại; không tự xóa hay xác nhận không công bố. "
               "Trang có text gốc dài nhưng thứ tự đọc lỗi vẫn có thể cần kiểm tra. Chỉ mục tự động chưa chứng minh đã đọc được toàn bộ nội dung hoặc đúng mọi dấu tiếng Việt.", "",
               "Không chấm ESGDQ, không nhập review vào data/external, không tạo FD, không duyệt ngày công bố và không thay mẫu nghiên cứu. "
               "Chỉ nên áp bộ lọc để tạo bằng chứng ứng viên; dùng điểm/số liệu cho nghiên cứu cần đối chiếu PDF và duyệt riêng."]
    if (out/"visual_spot_checks.md").exists():
        report += ["", "Xem [các trang đối chiếu vận hành](visual_spot_checks.md); đây chưa phải kiểm định độ chính xác toàn bộ corpus."]
    if summary["agent_compared_pages"]:
        revisions=sorted({p["review_revision"] for p in page_rows if p["review_revision"]})
        report += ["",f"Đã bổ sung đối chiếu bởi trợ lý cho {summary['agent_compared_pages']} trang trong corpus hiện tại. "
                   "Xem kết quả theo trang và phạm vi kiểm tra; trạng thái máy/duyệt số liệu tài chính vẫn tách riêng."]
        report += [f"- [Bản đối chiếu {r}]({r}/index.html) · [Kết quả chi tiết]({r}/review_results.csv)" for r in revisions]
    _atomic_text(out/"ocr_report.md", "\n".join(report)+"\n")
    return summary


def run_batch(root, executable, workers=6, dpi=300, limit=None, action="run", *, metadata=None, output_dir=None):
    root = Path(root).resolve()
    metadata = Path(metadata) if metadata is not None else root / "outputs/collection/document_metadata.csv"
    out = Path(output_dir) if output_dir is not None else root / "outputs/ocr"
    out.mkdir(parents=True, exist_ok=True)
    settings = engine_settings(executable, dpi=dpi)
    plan_path = out / "page_plan.json"
    plan = None
    if plan_path.is_file():
        candidate = json.loads(plan_path.read_text(encoding="utf-8"))
        if (candidate["settings_id"] == settings_id(settings)
                and candidate["metadata_sha256"] == file_hash(metadata)):
            if not all(file_hash(root/d["local_path"]) == d["file_hash"] for d in candidate["documents"]):
                raise ValueError("Source hash mismatch on resume")
            plan = candidate
    if plan is None:
        plan = build_plan(root, settings, metadata)
        atomic_json(plan, plan_path)
    signature = plan["settings_id"]
    cache = root / "data/interim/ocr" / signature
    cache.mkdir(parents=True, exist_ok=True)
    manifest = dict(started_at=utc_now(), status="planned", settings_id=signature, settings=settings,
                    metadata_sha256=plan["metadata_sha256"], unique_documents=len(plan["documents"]),
                    unique_pages=len(plan["pages"]), ocr_pages_requested=sum(bool(p["ocr_reason"]) for p in plan["pages"]),
                    source_documents=plan["documents"], cache_path=str(cache.relative_to(root)).replace("\\", "/"))
    if action == "summarize":
        summary = summarize(root, plan, cache, out)
        existing_path = out/"run_manifest.json"
        existing = json.loads(existing_path.read_text(encoding="utf-8")) if existing_path.exists() else manifest
        if existing.get("settings_id") != signature:
            existing = manifest
        existing.update(status=summary["status"], summarized_at=utc_now())
        atomic_json(existing, existing_path)
        progress_path = out/"progress.json"
        progress = json.loads(progress_path.read_text(encoding="utf-8")) if progress_path.exists() else {}
        progress.update(status=summary["status"], summary_generated_at=summary["generated_at"])
        atomic_json(progress, progress_path)
        return summary
    atomic_json(manifest, out/"run_manifest.json")
    print(json.dumps({k: manifest[k] for k in ["status", "settings_id", "unique_documents", "unique_pages", "ocr_pages_requested"]}), flush=True)
    if action == "plan":
        return manifest
    pending = [p for p in plan["pages"] if load_page(page_path(cache,p["file_hash"],p["page"]),signature,p["file_hash"],p["page"]) is None]
    # Write native text first so already-readable pages need no OCR worker.
    native = [p for p in pending if not p["ocr_reason"]]
    for page in native:
        process_page((page, settings, str(root), str(cache), signature))
    pending = [p for p in pending if p["ocr_reason"]]
    total_remaining = len(pending)
    if limit is not None:
        pending = pending[:limit]
    manifest.update(status="running", cached_or_native_pages=len(plan["pages"])-total_remaining,
                    pending_not_scheduled=total_remaining-len(pending), ocr_jobs_this_run=len(pending))
    atomic_json(manifest, out/"run_manifest.json")
    start = time.monotonic()
    done_count, statuses, last_report = 0, Counter(), 0.0
    progress = dict(generated_at=utc_now(), status="running", completed_this_run=0,
                    ocr_jobs_this_run=len(pending), elapsed_seconds=0, status_counts={})
    with ProcessPoolExecutor(max_workers=workers) as pool:
        iterator = iter(pending)
        futures = {}
        def submit_next():
            page = next(iterator, None)
            if page is not None:
                future = pool.submit(process_page, (page, settings, str(root), str(cache), signature))
                futures[future] = page
        for _ in range(workers*2):
            submit_next()
        while futures:
            completed, _ = wait(futures, timeout=15, return_when=FIRST_COMPLETED)
            for future in completed:
                page = futures.pop(future)
                try:
                    result = future.result()
                    statuses[result["status"]] += 1
                except Exception:
                    # Do not disguise worker/storage failures as successful page recognition.
                    for queued in futures:
                        queued.cancel()
                    raise
                done_count += 1
                submit_next()
            elapsed = time.monotonic()-start
            if elapsed-last_report >= 20 or not futures:
                progress = dict(generated_at=utc_now(), status="running", completed_this_run=done_count,
                                ocr_jobs_this_run=len(pending), elapsed_seconds=round(elapsed,1), status_counts=dict(statuses),
                                remaining_estimate_seconds=round(elapsed/max(1,done_count)*(len(pending)-done_count),1))
                atomic_json(progress, out/"progress.json")
                print(json.dumps(progress), flush=True)
                last_report = elapsed
    summary = summarize(root, plan, cache, out)
    manifest.update(status=summary["status"], finished_at=utc_now(), processing_seconds=round(time.monotonic()-start,2))
    atomic_json(manifest, out/"run_manifest.json")
    progress.update(status=summary["status"], summary_generated_at=summary["generated_at"])
    atomic_json(progress, out/"progress.json")
    print(json.dumps(summary), flush=True)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", default=".")
    parser.add_argument("--tesseract", default=shutil.which("tesseract") or "C:/Program Files/Tesseract-OCR/tesseract.exe")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--dpi", type=int, default=300)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--action", choices=["plan", "run", "summarize", "refresh-quality", "supplement-native"], default="run")
    args = parser.parse_args()
    if args.workers < 1 or args.dpi < 100 or (args.limit is not None and args.limit < 0):
        parser.error("workers >= 1, dpi >= 100, limit >= 0 required")
    if args.action == "refresh-quality":
        refresh_quality(args.project)
    elif args.action == "supplement-native":
        supplement_native(args.project,args.workers)
    else:
        run_batch(args.project, args.tesseract, args.workers, args.dpi, args.limit, args.action)


if __name__ == "__main__":
    main()
