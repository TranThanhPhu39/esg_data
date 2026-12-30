"""Versioned OCR follow-up: preserve inputs, compare candidates, package offline review.

An improved engine score is never a content approval. Decisions are bound to the
original PDF/page/text hashes; original extractions are retained in frozen snapshots.
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
import csv
import gzip
import hashlib
import html
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import zipfile

import pymupdf as fitz
from PIL import Image
from openpyxl import load_workbook

from .common import file_hash, utc_now
from .ocr_batch import _atomic_text, _write_csv, parse_tsv, classify_ocr


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, value):
    _atomic_text(path, json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+"\n")


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_csv(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def inside(root, relative):
    result = (Path(root)/relative).resolve()
    if not result.is_relative_to(Path(root).resolve()):
        raise ValueError("Path escapes project")
    return result


def page_id(digest, page):
    if not re.fullmatch(r"[0-9a-f]{64}", digest) or int(page) < 1:
        raise ValueError("Invalid PDF/page key")
    return f"{digest}_{int(page):04}"


def prepare(root, workbook, destination):
    root, workbook, destination = Path(root).resolve(), Path(workbook).resolve(), Path(destination).resolve()
    if not destination.is_relative_to(root/"outputs/ocr"):
        raise ValueError("Review output must be within outputs/ocr")
    manifest_path = destination/"review_manifest.json"
    if manifest_path.exists():
        previous = read_json(manifest_path)
        if previous["input_workbook_sha256"] != file_hash(workbook):
            raise ValueError("Workbook changed: use a new revision directory")
        return previous
    queue = read_csv(root/"outputs/ocr/manual_review_pages.csv")
    lookup = {(r["file_hash"], int(r["page"])): r for r in queue}
    docs = read_csv(root/"outputs/ocr/document_index.csv")
    book = load_workbook(workbook, read_only=True, data_only=True)
    try:
        values = list(book["Review"].values)
    finally:
        book.close()
    expected = ["STT", "Mã DN", "Năm", "Loại tài liệu", "Trang (vật lý)", "Trạng thái máy",
                "Kết quả đối chiếu", "Ghi nhận và xử lý", "Căn cứ", "Người kiểm tra",
                "Ngày kiểm tra", "file_hash", "page", "text_sha256"]
    if list(values[0]) != expected:
        raise ValueError("Unexpected review workbook columns")
    rows, seen = [], set()
    for excel_row, row in enumerate(values[1:], 2):
        if not any(v is not None for v in row):
            continue
        digest, number = str(row[11]), int(row[12])
        key = (digest, number)
        identifier = page_id(digest, number)
        if key in seen or key not in lookup:
            raise ValueError("Duplicate or unknown PDF/page in workbook")
        seen.add(key)
        original = lookup[key]
        if row[13] != original["text_sha256"] or row[4] != number:
            raise ValueError("Stale text hash or mismatched physical page")
        references = [d for d in docs if d["file_hash"] == digest]
        if not any(d["ticker"] == row[1] and d["fiscal_year"] == str(row[2]) for d in references):
            raise ValueError("Workbook company/year differs from document index")
        cache = read_json(inside(root, original["page_json"]))
        if sha(cache["text"]) != row[13]:
            raise ValueError("Original cache differs from workbook text")
        rows.append(dict(id=identifier, excel_row=excel_row, ticker=row[1], fiscal_year=str(row[2]),
                         document_type=row[3], page=number, file_hash=digest,
                         original_text_sha256=row[13], submitted_conclusion=row[6] or "",
                         submitted_note=row[7] or "", submitted_basis=row[8] or "",
                         original_page_json=original["page_json"], source_pdf=references[0]["source_pdf"],
                         references=references, original_status=original["status"]))
    if seen != set(lookup):
        raise ValueError("Workbook does not cover original review queue exactly")
    destination.mkdir(parents=True, exist_ok=True)
    for name in ["before", "before/pages", "candidates", "images", "pages"]:
        (destination/name).mkdir(exist_ok=True)
    # All source validation happens before publishing a revision manifest.
    source_hashes = {}
    for d in docs:
        if d["file_hash"] not in source_hashes:
            source = inside(root, d["source_pdf"])
            digest = file_hash(source)
            if digest != d["file_hash"]:
                raise ValueError("Raw PDF checksum mismatch")
            source_hashes[d["file_hash"]] = source.stat().st_size
    for r in rows:
        shutil.copyfile(inside(root, r["original_page_json"]), destination/"before/pages"/(r["id"]+".json"))
    shutil.copyfile(workbook, destination/"before/submitted_review.xlsx")
    snapshot = {}
    for name in ["manual_review_pages.csv", "document_index.csv", "page_index.csv", "ocr_status.json", "corpus.jsonl"]:
        path = root/"outputs/ocr"/name
        shutil.copyfile(path, destination/"before"/name)
        snapshot[name] = file_hash(path)
    manifest = dict(version="ocr-followup-v1", prepared_at=utc_now(),
                    input_workbook_sha256=file_hash(workbook), base_files_sha256=snapshot,
                    pages=rows, page_count=len(rows), source_pdf_bytes=source_hashes,
                    settings=read_json(root/"outputs/ocr/run_manifest.json")["settings"],
                    ignored_columns=["Người kiểm tra", "Ngày kiểm tra"],
                    semantic_approval_automatic=False, financial_cell_validation="not_performed")
    write_json(manifest_path, manifest)
    return manifest


def run_engine(image, directory, settings, label, psm=3, dpi=400):
    target = directory/label
    image_path = directory/(label+".png")
    image.save(image_path, dpi=(dpi,dpi))
    command = [settings["executable"],str(image_path),str(target),"-l",settings["languages"],
               "--dpi",str(dpi),"--psm",str(psm),
               "-c","tessedit_create_txt=1","-c","tessedit_create_tsv=1"]
    if settings.get("tessdata_dir"):
        command[3:3] = ["--tessdata-dir", settings["tessdata_dir"]]
    run = subprocess.run(command, capture_output=True, timeout=180,
                         env=dict(os.environ, OMP_THREAD_LIMIT="1"))
    if run.returncode:
        raise RuntimeError(f"Tesseract exit {run.returncode}: "+run.stderr.decode("utf-8","replace")[-500:])
    text = target.with_suffix(".txt").read_text(encoding="utf-8")
    raw = target.with_suffix(".tsv").read_bytes()
    return dict(text=text, text_sha256=sha(text), **parse_tsv(raw.decode("utf-8")),
                tsv_sha256=hashlib.sha256(raw).hexdigest()), raw


def candidate_score(candidate):
    if candidate["word_count"] < 3:
        return -100
    return (candidate["mean_confidence"] or 0)-20*(candidate["low_confidence_word_fraction"] or 0)


def recognize_page(job):
    root, destination, row, settings = job
    root, destination = Path(root), Path(destination)
    target = destination/"candidates"/(row["id"]+".json")
    if target.exists():
        data = read_json(target)
        if data["original_text_sha256"] != row["original_text_sha256"]:
            raise ValueError("Stale revision candidate")
        return dict(id=row["id"], result="cached")
    original = read_json(destination/"before/pages"/(row["id"]+".json"))
    fitz.TOOLS.mupdf_display_errors(False)
    with fitz.open(inside(root,row["source_pdf"])) as pdf:
        page = pdf[row["page"]-1]
        pix = page.get_pixmap(dpi=150,colorspace=fitz.csGRAY,alpha=False)
        small = Image.frombytes("L",[pix.width,pix.height],pix.samples)
        pix = page.get_pixmap(dpi=400,colorspace=fitz.csGRAY,alpha=False)
        image = Image.frombytes("L",[pix.width,pix.height],pix.samples)
    preview = small.copy()
    preview.thumbnail((1500,1900))
    preview.save(destination/"images"/(row["id"]+".jpg"),quality=90)
    candidates = [dict(label="original", text=original["text"], text_sha256=original["text_sha256"],
                       word_count=original["word_count"], mean_confidence=original["mean_confidence"],
                       low_confidence_word_fraction=original["low_confidence_word_fraction"],
                       rotation_clockwise=0, dpi=300, psm=3)]
    errors=[]
    with tempfile.TemporaryDirectory(prefix="review_",dir=destination) as work:
        work=Path(work)
        try:
            # Low-resolution probes are suggestions only; images are visually compared later.
            probes=[]
            for angle in [0,90,270]:
                rotated=small.rotate(-angle,expand=True,fillcolor=255)
                probe,_=run_engine(rotated,work,settings,f"probe{angle}",psm=6,dpi=150)
                probes.append((candidate_score(probe),angle,probe))
            probes.sort(key=lambda x:x[0],reverse=True)
            angle=probes[0][1]
            if probes[0][0]-next(p[0] for p in probes if p[1]==0)<8:
                angle=0
            oriented=image.rotate(-angle,expand=True,fillcolor=255)
            for psm in [3,6]:
                label=f"r{angle}_psm{psm}_400"
                data,tsv=run_engine(oriented,work,settings,label,psm=psm)
                data.update(label=label,rotation_clockwise=angle,dpi=400,psm=psm,
                            width=oriented.width,height=oriented.height,
                            coordinate_frame="rendered_rotated_page")
                sidecar=destination/"candidates"/(row["id"]+"_"+label+".tsv.gz")
                sidecar.write_bytes(gzip.compress(tsv,mtime=0))
                data["tsv_file"]=sidecar.name
                candidates.append(data)
            # Two facing pages need separate reading order. Each half may have its own rotation.
            if image.width/image.height>=1.65:
                halves=[];parts=[]
                for half,(left,right) in enumerate([(0,image.width//2),(image.width//2,image.width)]):
                    crop=image.crop((left,0,right,image.height))
                    low=crop.copy();low.thumbnail((1000,1400))
                    hp=[]
                    for a in [0,90,270]:
                        probe,_=run_engine(low.rotate(-a,expand=True,fillcolor=255),work,settings,f"half{half}_probe{a}",psm=6,dpi=150)
                        hp.append((candidate_score(probe),a))
                    hp.sort(reverse=True)
                    a=hp[0][1] if hp[0][0]-next(v for v,b in hp if b==0)>=8 else 0
                    data,tsv=run_engine(crop.rotate(-a,expand=True,fillcolor=255),work,settings,f"half{half}_final",psm=3)
                    sidecar=destination/"candidates"/(row["id"]+f"_split_half{half}.tsv.gz")
                    sidecar.write_bytes(gzip.compress(tsv,mtime=0))
                    data.update(tsv_file=sidecar.name,rotation_clockwise=a,crop_box=[left,0,right,image.height])
                    halves.append(data);parts.append(data["text"])
                combined="\n\n".join(parts)
                n=sum(h["word_count"] for h in halves)
                candidates.append(dict(label="split_facing_pages_400",text=combined,text_sha256=sha(combined),
                    word_count=n,mean_confidence=sum((h["mean_confidence"] or 0)*h["word_count"] for h in halves)/max(1,n),
                    low_confidence_word_fraction=sum((h["low_confidence_word_fraction"] or 0)*h["word_count"] for h in halves)/max(1,n),
                    halves=halves,rotation_clockwise=0,dpi=400,psm=3,
                    coordinate_frame="separate_cropped_halves_then_rotated"))
            else:
                halves=[]
        except Exception as exc:
            errors.append(f"{type(exc).__name__}: {exc}")
    for candidate in candidates:
        candidate["technical_status"]=classify_ocr(candidate["text"],candidate)
    ranked=sorted(candidates,key=candidate_score,reverse=True)
    best=ranked[0]
    # Keep originals when no worthwhile technical improvement; explicit visual decisions can override.
    if candidate_score(best)<candidate_score(candidates[0])+3:
        best=candidates[0]
    result=dict(id=row["id"], file_hash=row["file_hash"],page=row["page"],
                original_text_sha256=row["original_text_sha256"],generated_at=utc_now(),
                suggested_candidate=best["label"],candidates=candidates,errors=errors,
                approval="not_approved", suggestion_basis="engine_score_only_not_semantic_validation")
    write_json(target,result)
    return dict(id=row["id"],result="generated",suggested=best["label"],errors=errors)


def recognize(root,destination,workers=4):
    root,destination=Path(root).resolve(),Path(destination).resolve()
    manifest=read_json(destination/"review_manifest.json")
    settings=manifest["settings"]
    if file_hash(settings["executable"])!=settings["executable_sha256"]:
        raise ValueError("OCR executable changed")
    jobs=[(str(root),str(destination),r,settings) for r in manifest["pages"]]
    counts=Counter();errors=[]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures=[pool.submit(recognize_page,job) for job in jobs]
        for future in as_completed(futures):
            result=future.result();counts[result["result"]]+=1
            if result.get("errors"):errors.append(result)
            if sum(counts.values())%5==0:
                progress=dict(completed=sum(counts.values()),total=len(jobs),counts=dict(counts),errors=errors)
                write_json(destination/"progress.json",progress)
                print(json.dumps(progress,ensure_ascii=False),flush=True)
    write_json(destination/"progress.json",dict(completed=len(jobs),total=len(jobs),counts=dict(counts),errors=errors))


def apply_review(root, destination):
    """Apply explicit, hash-bound visual decisions; never infer approvals from scores."""
    root,destination=Path(root).resolve(),Path(destination).resolve()
    manifest=read_json(destination/"review_manifest.json")
    observations=read_json(destination/"visual_observations.json")
    if set(observations)!={str(r["excel_row"]) for r in manifest["pages"]}:
        raise ValueError("Every input page needs an explicit visual decision")
    active={d["file_hash"] for d in read_csv(root/"outputs/ocr/document_index.csv")}
    operations=[];ledger=[]
    # Validate the complete transaction before changing any cache.
    for row in manifest["pages"]:
        observed=observations[str(row["excel_row"])]
        if observed["id"]!=row["id"] or observed["original_text_sha256"]!=row["original_text_sha256"]:
            raise ValueError("Visual decision is bound to another page/version")
        identifier=row["id"]
        before=read_json(destination/"before/pages"/(identifier+".json"))
        candidates=read_json(destination/"candidates"/(identifier+".json"))
        if candidates["original_text_sha256"]!=row["original_text_sha256"]:
            raise ValueError("Candidate was generated from another version")
        choice=observed["choice"]
        selected=None
        if choice=="manual":
            text=observed["manual_text"]
        elif choice=="native":
            text=before["native_text"]
        else:
            label=candidates["suggested_candidate"] if choice=="suggested" else choice
            selected=next(c for c in candidates["candidates"] if c["label"]==label)
            text=selected["text"]
            if sha(text)!=selected["text_sha256"]:raise ValueError("Corrupt candidate text")
            choice=label
        secondary=None
        if selected and selected.get("engine") not in {None,"tesseract"}:
            evidence=inside(root,selected["evidence_path"])
            if file_hash(evidence)!=selected["evidence_sha256"]:
                raise ValueError("Secondary OCR evidence checksum mismatch")
            details=read_json(evidence)
            if (details["id"],details["file_hash"],details["page"])!=(identifier,row["file_hash"],row["page"]):
                raise ValueError("Secondary OCR evidence belongs to another page")
            support=selected.get("supporting_source")
            if support != details.get("supporting_source"):
                raise ValueError("Supporting source differs from secondary OCR evidence")
            if support:
                source_info=support["support"]
                if file_hash(inside(root,source_info["path"]))!=source_info["sha256"]:
                    raise ValueError("Supporting PDF checksum mismatch")
                if support.get("mapping_approval")!="visually_confirmed":
                    raise ValueError("Supporting page mapping needs visual confirmation")
            secondary={k:selected[k] for k in ["engine","label","evidence_path","evidence_sha256",
                       "confidence_unit","supporting_source","manual_patches"] if k in selected}
        source=inside(root,row["source_pdf"])
        if file_hash(source)!=row["file_hash"]:raise ValueError("Source PDF changed")
        path=inside(root,row["original_page_json"])
        current=read_json(path)
        if current["text_sha256"] not in {row["original_text_sha256"],sha(text)}:
            raise ValueError("Cache changed after this review started")
        decision=dict(revision=destination.name,original_text_sha256=row["original_text_sha256"],
                      selected_text_sha256=sha(text),choice=choice,outcome=observed["outcome"],
                      scope=observed["visual_scope"],note=observed["note"],
                      decision_sha256=sha(json.dumps(observed,ensure_ascii=False,sort_keys=True)),
                      financial_cell_validation="not_performed",reviewer_columns_required=False)
        decision["has_unresolved_text"] = observed.get("has_unresolved_text",
            observed["outcome"] in {"residual_text_errors", "partial_text_repaired", "source_limited_transcription"})
        decision["unresolved_regions"] = observed.get("unresolved_regions", [])
        if selected and choice!="original":
            decision["recognition_settings"]={k:selected[k] for k in
                ["dpi","psm","languages","model_sha256","coordinate_frame"] if k in selected}
        archived=row["file_hash"] not in active
        ledger.append(dict(excel_row=row["excel_row"],ticker=row["ticker"],fiscal_year=row["fiscal_year"],
            document_type=row["document_type"],file_hash=row["file_hash"],page=row["page"],
            original_text_sha256=row["original_text_sha256"],selected_text_sha256=sha(text),
            source_pdf_present=True,text_present=True,submitted_basis=row["submitted_basis"],
            selected_candidate=choice,agent_review_outcome="quarantined_wrong_company" if archived else observed["outcome"],
            review_scope=observed["visual_scope"],financial_cell_validation="not_performed",
            text_changed=sha(text)!=row["original_text_sha256"],active_document=not archived,
            has_unresolved_text=decision["has_unresolved_text"],
            unresolved_regions=json.dumps(decision["unresolved_regions"], ensure_ascii=False),
            note=observed["note"],
            comparison_html=f"pages/{identifier}.html"))
        if archived:continue
        data=dict(before)
        if before.get("followup_review") and before["followup_review"].get("revision")!=destination.name:
            data["followup_history"]=[*before.get("followup_history",[]),before["followup_review"]]
        data["followup_before"]={k:before.get(k) for k in ["text","text_sha256","ocr_text","status", "mean_confidence",
            "low_confidence_word_fraction","word_count","tsv_file","tsv_sha256","rotation_correction_clockwise"]}
        if secondary:
            # Line-model scores are not Tesseract word confidence. Preserve the
            # original OCR stream, TSV and quality flags; publish a separate record.
            data["auxiliary_recognition"]=secondary
        elif selected and choice!="original":
            data.update({k:selected[k] for k in ["word_count","mean_confidence","low_confidence_word_fraction"]})
            data.update(ocr_text=text,status=classify_ocr(text,selected),
                        rotation_correction_clockwise=selected.get("rotation_clockwise",0))
            data["tsv_file"]=""
            data["review_tsv_files"]=[]
            streams=selected.get("halves",[selected])
            for index,stream in enumerate(streams):
                original_tsv=destination/"candidates"/stream["tsv_file"]
                raw=gzip.decompress(original_tsv.read_bytes())
                if hashlib.sha256(raw).hexdigest()!=stream["tsv_sha256"]:raise ValueError("Corrupt retry TSV")
                quality=parse_tsv(raw.decode("utf-8"))
                if any(quality[k]!=stream[k] for k in quality):raise ValueError("Retry confidence differs from TSV")
                name=f"page_{row['page']:04}.{destination.name}.{index}.tsv.gz"
                data["review_tsv_files"].append(dict(file=name,sha256=stream["tsv_sha256"],
                    coordinate_frame=selected.get("coordinate_frame","rotated_page"),
                    crop_box=stream.get("crop_box"),rotation_clockwise=stream.get("rotation_clockwise",0)))
                operations.append(("tsv",path.parent/name,original_tsv))
            if len(streams)==1:
                data.update(tsv_file=data["review_tsv_files"][0]["file"],tsv_sha256=streams[0]["tsv_sha256"],
                            render_width=selected.get("width"),render_height=selected.get("height"))
        data.update(text=text,text_sha256=sha(text),selected_text_source="followup_"+choice,
                    followup_review=decision,review_status="not_reviewed")
        # Formal financial/ESG inputs remain separate from agent OCR comparison.
        operations.append(("json",path,data))
    for kind,path,payload in operations:
        if kind=="tsv":shutil.copyfile(payload,path)
        else:write_json(path,payload)
    _write_csv(destination/"review_results.csv",ledger,list(ledger[0]))
    write_json(destination/"applied_review.json",dict(applied_at=utc_now(),pages=len(ledger),
        active_pages=sum(r["active_document"] for r in ledger),
        quarantined_pages=sum(not r["active_document"] for r in ledger),
        changed_active_pages=sum(r["active_document"] and r["text_changed"] for r in ledger),
        outcomes=dict(Counter(r["agent_review_outcome"] for r in ledger)),
        pages_with_unresolved_text=sum(r["has_unresolved_text"] for r in ledger),
        financial_cell_validation="not_performed",human_approval_inferred=False))
    return ledger


def build_browser(root,destination):
    """Portable, escaped, offline comparisons. No service uploads or tracking."""
    root,destination=Path(root).resolve(),Path(destination).resolve()
    manifest=read_json(destination/"review_manifest.json")
    ledger={int(r["excel_row"]):r for r in read_csv(destination/"review_results.csv")}
    observations=read_json(destination/"visual_observations.json")
    quarantined=sum(r["active_document"]=="False" for r in ledger.values())
    count=len(manifest["pages"])
    quarantine_notice=(f"{quarantined} trang thuộc PDF gắn nhầm doanh nghiệp đã được cách ly. "
                       if quarantined else "Đợt này xử lý tiếp các trang còn lỗi/sửa một phần của đợt trước. ")
    labels={"residual_text_errors":"Còn lỗi chữ/số cần xử lý tiếp",
            "partial_text_repaired":"Đã sửa phần chữ chính; còn chi tiết chưa xác minh",
            "text_layout_compared_numeric_unverified":"Đã đối chiếu hướng/bố cục; chưa duyệt từng số",
            "sparse_text_transcribed":"Đã sửa chữ chính của trang ít chữ",
            "blank_confirmed":"Đã xác nhận trang không có nội dung chính",
            "seal_only":"Chỉ có dấu, không có nội dung chính",
            "decorative_fragment":"Chữ trang trí, không suy ra công bố ESG",
            "contents_transcribed":"Đã chép và kiểm tra mục lục",
            "native_text_selected":"Dùng text gốc, loại nhiễu OCR",
            "signature_text_transcribed":"Đã sửa phần chữ của trang ký",
            "quarantined_wrong_company":"Cách ly PDF gắn nhầm doanh nghiệp",
            "text_repaired_numeric_unverified":"Đã sửa phần chữ; số liệu chưa được duyệt từng ô",
            "sparse_text_completed":"Đã bổ sung chữ đọc được, tách phần trang trí",
            "source_limited_transcription":"Đã sửa chữ đọc rõ; còn vùng nguồn không đọc chắc"}
    css="body{font:16px Arial,sans-serif;margin:24px;color:#182b37;background:#f4f6f8}a{color:#075798}table{border-collapse:collapse;background:white;width:100%}td,th{padding:9px;text-align:left;border-bottom:1px solid #ddd}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:15px/1.5 Consolas,monospace;background:white;padding:16px}.compare{display:grid;grid-template-columns:1fr 1fr;gap:18px}.source{width:100%;height:auto}.notice{background:#fff2d7;padding:14px}h1{font-size:25px}"
    links=[]
    for row in manifest["pages"]:
        before=read_json(destination/"before/pages"/(row["id"]+".json"))
        candidates=read_json(destination/"candidates"/(row["id"]+".json"))
        outcome=ledger[row["excel_row"]];observed=observations[str(row["excel_row"])]
        choice=outcome["selected_candidate"]
        text=(observed["manual_text"] if choice=="manual" else before["native_text"] if choice=="native" else
              next(c["text"] for c in candidates["candidates"] if c["label"]==choice))
        title=f"{row['ticker']} {row['fiscal_year']} - {row['document_type']} - trang PDF {row['page']}"
        source="../../../../"+row["source_pdf"]+f"#page={row['page']}"
        selected_candidate=next((c for c in candidates["candidates"] if c["label"]==choice),{})
        support=selected_candidate.get("supporting_source")
        support_link=""
        if support:
            path="../../../../"+support["support"]["path"]+f"#page={support['support_page']}"
            support_link=f'<p><a href="{html.escape(path)}">PDF đối chiếu rõ hơn, trang {support["support_page"]}</a> · Đã đối chiếu pháp nhân/kỳ/phạm vi/nội dung trang; số trang khác bản gốc.</p>'
        body=f"""<!doctype html><html lang="vi"><meta charset="utf-8"><title>{html.escape(title)}</title><style>{css}</style>
<p><a href="../index.html">Danh sách {count} trang</a> · <a href="{html.escape(source)}">Mở PDF gốc đúng trang</a></p>
<h1>{html.escape(title)}</h1><p class="notice">{html.escape(outcome['agent_review_outcome'])}: {html.escape(outcome['note'])}<br>Phạm vi: hướng đọc, bố cục và nội dung chữ chính. Số liệu tài chính chưa được duyệt từng ô.</p>
{support_link}<div class="compare"><div><h2>Ảnh trang gốc</h2><img class="source" src="../images/{row['id']}.jpg"></div><div><h2>Text sau xử lý ({html.escape(choice)})</h2><pre>{html.escape(text)}</pre><details><summary>Text trước sửa</summary><pre>{html.escape(before['text'])}</pre></details><details><summary>Ghi chú nhóm gửi</summary><pre>{html.escape(row['submitted_note'])}</pre></details></div></div></html>"""
        _atomic_text(destination/"pages"/(row["id"]+".html"),body)
        label=labels.get(outcome['agent_review_outcome'],outcome['agent_review_outcome'])
        links.append(f"<tr><td>{row['excel_row']-1}</td><td>{html.escape(row['ticker'])}</td><td>{row['fiscal_year']}</td><td>{row['page']}</td><td>{html.escape(label)}</td><td><a href='pages/{row['id']}.html'>PDF / trước / sau</a></td></tr>")
    index=f"""<!doctype html><html lang="vi"><meta charset="utf-8"><title>Đối chiếu OCR {count} trang</title><style>{css}</style>
<h1>Đối chiếu OCR {count} trang</h1><p>Đã bổ sung PDF và text. Cột người/ngày kiểm tra không bắt buộc. Mỗi dòng giữ đúng hash tài liệu và số trang vật lý.</p>
<p class="notice">{quarantine_notice}Các trạng thái ở đây là đối chiếu OCR theo phạm vi ghi nhận, chưa xác nhận mọi ô số tài chính hoặc chấm ESG.</p>
<p><a href="../documents.md">Danh mục PDF/text hiện tại</a> · <a href="review_results.csv">Kết quả chi tiết CSV</a> · <a href="review_report.md">Báo cáo xử lý</a></p>
<table><thead><tr><th>STT gốc</th><th>Mã</th><th>Năm</th><th>Trang</th><th>Kết quả xử lý</th><th>Đối chiếu</th></tr></thead><tbody>{''.join(links)}</tbody></table></html>"""
    _atomic_text(destination/"index.html",index)


def package_team(root,destination):
    root,destination=Path(root).resolve(),Path(destination).resolve()
    docs=read_csv(root/"outputs/ocr/document_index.csv")
    original=read_json(destination/"review_manifest.json")
    files={inside(root,d["source_pdf"]) for d in docs}
    # Keep the rejected PDF for reproducible original-page comparisons, clearly quarantined in the ledger.
    files.update(inside(root,r["source_pdf"]) for r in original["pages"])
    files.update(inside(root,d["text_path"]) for d in docs)
    for name in ["documents.md","document_index.csv","page_index.csv","manual_review_pages.csv","ocr_report.md","ocr_status.json","integrity_audit.json","run_manifest.json","corpus.jsonl"]:
        files.add(root/"outputs/ocr"/name)
    if (root/"outputs/ocr/visual_spot_checks.md").is_file():
        files.add(root/"outputs/ocr/visual_spot_checks.md")
    revisions=[destination]
    if original.get("parent_revision"):
        parent=inside(root,"outputs/ocr/"+original["parent_revision"])
        parent_manifest=read_json(parent/"review_manifest.json")
        files.update(inside(root,r["source_pdf"]) for r in parent_manifest["pages"])
        revisions.append(parent)
    for revision in revisions:
        for path in revision.rglob("*"):
            if not path.is_file() or path.suffix in {".zip",".tmp"} or path.name=="team_package.json" or any(part.startswith(("review_","best_")) for part in path.relative_to(revision).parts[:-1]):
                continue
            if path.parent==revision/"before" and path.name!="submitted_review.xlsx":continue
            if path.name.startswith(("contact_", "sab_mapping_")) or path.name.endswith(".bin"):continue
            files.add(path)
    files.add(root/"outputs/collection/document_adjudications.json")
    guide="""BỘ PDF/TEXT ĐỐI CHIẾU OCR\n\nGiải nén vào một thư mục trống, giữ nguyên thư mục pilot30.\nMở pilot30/outputs/ocr/review_20261107/index.html bằng trình duyệt để đối chiếu ảnh trang gốc, text trước/sau và trạng thái.\nMở pilot30/outputs/ocr/documents.md để xem toàn bộ danh mục hiện tại.\nSố trang là số thứ tự vật lý trong PDF. Không cần cài Python/Tesseract để đọc.\nHai PDF gắn nhầm VLA/PLX được giữ để đối chiếu lịch sử, không dùng làm số liệu VLA/PLX. Xem pilot30/outputs/collection/document_adjudications.json.\nĐây là gói dùng cục bộ; chưa tự tải lên GitHub/Drive hoặc gửi cho thành viên nào.\n"""
    guide=guide.replace("outputs/ocr/review_20261107/index.html",
                        "outputs/ocr/"+destination.name+"/index.html")
    archive=destination/("ocr_review_team_20261107.zip" if destination.name=="review_20261107"
                         else "ocr_team_"+destination.name+".zip")
    temp=archive.with_suffix(".zip.tmp")
    checks=[]
    with zipfile.ZipFile(temp,"w",compression=zipfile.ZIP_STORED,allowZip64=True) as bundle:
        bundle.writestr("HUONG_DAN_MO.txt",guide.encode("utf-8-sig"))
        for path in sorted(files):
            if not path.is_file():raise ValueError(f"Missing team file: {path}")
            name="pilot30/"+path.relative_to(root).as_posix()
            bundle.write(path,name)
            checks.append(dict(path=name,bytes=path.stat().st_size,sha256=file_hash(path)))
        bundle.writestr("FILE_CHECKSUMS.json",json.dumps(checks,ensure_ascii=False,indent=2).encode("utf-8"))
    with zipfile.ZipFile(temp) as bundle:
        bad=bundle.testzip()
        if bad:raise ValueError("Archive CRC failure: "+bad)
    os.replace(temp,archive)
    write_json(destination/"team_package.json",dict(archive=archive.name,bytes=archive.stat().st_size,
        sha256=file_hash(archive),files=len(checks)+2,pdf_files=sum(p.suffix.lower()==".pdf" for p in files),
        active_pdf_files=len({d["file_hash"] for d in docs}),crc_verified=True,uploaded=False))
    return archive


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=["prepare","recognize","apply","browse","package"])
    parser.add_argument("--project",default="pilot30")
    parser.add_argument("--revision",default="review_20261107")
    parser.add_argument("--workbook")
    parser.add_argument("--workers",type=int,default=4)
    args=parser.parse_args()
    root=Path(args.project).resolve()
    destination=inside(root,"outputs/ocr/"+args.revision)
    if args.action=="prepare":
        if not args.workbook:parser.error("--workbook required")
        result=prepare(root,args.workbook,destination)
        print(json.dumps(dict(pages=result["page_count"],revision=str(destination))))
    elif args.action=="recognize":
        if args.workers<1:parser.error("workers must be positive")
        recognize(root,destination,args.workers)
    elif args.action=="apply":apply_review(root,destination)
    elif args.action=="browse":build_browser(root,destination)
    else:print(package_team(root,destination))


if __name__=="__main__":
    main()
