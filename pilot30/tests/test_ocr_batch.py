import csv
import gzip
import hashlib
import io
import json
from pathlib import Path
from types import SimpleNamespace

import pymupdf as fitz
import pytest
from PIL import Image

from pilot30.ocr_batch import (build_plan, classify_ocr, load_page, ocr_reason, refresh_quality,
                               page_path, parse_tsv, process_page, run_batch, settings_id, summarize, supplement_native)
from pilot30.common import file_hash
from pilot30.ocr_repair import osd_rotation, prefer_retry, repair_page


def test_ocr_selection_keeps_headers_on_scans_and_damaged_encoding():
    assert ocr_reason("", 0) == "short_native_text"
    assert ocr_reason("Header "*12, .9) == "image_page_with_short_text_layer"
    assert ocr_reason("\ufffd"*10 + "x"*100, 0) == "damaged_native_encoding"
    assert not ocr_reason("Normal searchable text "*20, .9)


def test_confidence_is_a_review_signal_not_approval():
    tsv = ("level\tconf\ttext\n1\t-1\t\n5\t90\tRevenue\n5\t30\t1000\n5\t-1\tignored\n")
    quality = parse_tsv(tsv)
    assert quality["word_count"] == 2
    assert quality["mean_confidence"] == 60
    assert classify_ocr("Word "*20, quality) == "ocr_low_confidence_review"
    assert classify_ocr("", quality) == "ocr_sparse_or_blank_review"
    assert classify_ocr("Word "*20, quality, "timeout") == "ocr_error"
    quoted = parse_tsv('level\tconf\ttext\n5\t90\t"quoted\n5\t20\tnext\n')
    assert quoted["word_count"] == 2 and quoted["mean_confidence"] == 55


def fixture_collection(tmp_path):
    raw = tmp_path / "data/raw"
    raw.mkdir(parents=True)
    pdf = fitz.open()
    pdf.new_page().insert_text((50, 60), "SYNTHETIC ONLY. Normal native text for a complete line of text.")
    pdf.new_page()
    source = raw / "fixture.pdf"
    pdf.save(source)
    pdf.close()
    digest = file_hash(source)
    out = tmp_path / "outputs/collection"
    out.mkdir(parents=True)
    fields = ["document_id", "ticker", "fiscal_year", "document_type", "file_hash", "local_path", "download_status", "page_count", "source_url"]
    with (out / "document_metadata.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for docid in ["a", "b"]:
            writer.writerow(dict(document_id=docid,ticker="SYN",fiscal_year=2024,document_type="annual",file_hash=digest,
                                 local_path="data/raw/fixture.pdf", download_status="downloaded",page_count=2,source_url="https://example.invalid"))
    settings = dict(engine="synthetic_test_engine", minimum_page_chars=40, dpi=300, executable="fake", languages="vie+eng",psm=3,timeout_seconds=1)
    return source, digest, settings


def test_resume_dedup_provenance_and_ocr_failure_preserve_unknown(tmp_path, monkeypatch):
    source, digest, settings = fixture_collection(tmp_path)
    plan = build_plan(tmp_path, settings)
    assert len(plan["documents"]) == 1 and len(plan["pages"]) == 2
    signature = settings_id(settings)
    cache = tmp_path / "data/interim/ocr" / signature
    def fake_engine(command, **kwargs):
        base = Path(command[2])
        base.with_suffix(".txt").write_text("SYNTHETIC ONLY. OCR text with enough characters to test a page.",encoding="utf-8")
        base.with_suffix(".tsv").write_text("level\tconf\ttext\n5\t95\tSYNTHETIC\n",encoding="utf-8")
        return SimpleNamespace(returncode=0, stderr=b"")
    monkeypatch.setattr("pilot30.ocr_batch.subprocess.run", fake_engine)
    for page in plan["pages"]:
        process_page((page,settings,str(tmp_path),str(cache),signature))
    path = page_path(cache,digest,2)
    data = load_page(path,signature,digest,2)
    assert data["review_status"] == "not_reviewed"
    assert data["native_text"] == ""
    assert "SYNTHETIC" in data["ocr_text"]
    assert gzip.decompress(path.with_suffix(".tsv.gz").read_bytes()).startswith(b"level")
    assert load_page(path,"changed-settings",digest,2) is None
    assert process_page((plan["pages"][1],settings,str(tmp_path),str(cache),signature))["cached"]
    out = tmp_path / "outputs/ocr"
    out.mkdir()
    summary = summarize(tmp_path,plan,cache,out)
    assert summary["pages_processed"] == 2 and summary["metadata_records"] == 2
    assert summary["approved_ocr_pages"] == 0 and summary["approved_esgdq_scores"] == 0
    corpus = [json.loads(line) for line in (out/"corpus.jsonl").read_text(encoding="utf-8").splitlines()]
    assert corpus[1]["document_ids"] == ["a","b"]
    assert corpus[1]["text_sha256"] == hashlib.sha256(corpus[1]["text"].encode()).hexdigest()
    monkeypatch.setattr("pilot30.ocr_batch.engine_settings", lambda *a,**kw: settings)
    resumed = run_batch(tmp_path,"fake",workers=1)
    assert resumed["status"] == "completed"
    manifest = json.loads((out/"run_manifest.json").read_text(encoding="utf-8"))
    assert manifest["ocr_jobs_this_run"] == 0
    run_batch(tmp_path,"fake",workers=1,action="summarize")
    summarized = json.loads((out/"run_manifest.json").read_text(encoding="utf-8"))
    assert summarized["started_at"] == manifest["started_at"]
    assert summarized["status"] == "completed"
    refreshed=refresh_quality(tmp_path)
    assert refreshed["ocr_pages_recomputed"] == 1
    assert refreshed["pages_with_changed_status"] == 0
    corrupt = json.loads(path.read_text(encoding="utf-8"))
    corrupt["text"] = "corrupted cache"
    path.write_text(json.dumps(corrupt),encoding="utf-8")
    assert load_page(path,signature,digest,2) is None
    path.unlink()
    monkeypatch.setattr("pilot30.ocr_batch.subprocess.run", lambda *a,**kw: (_ for _ in ()).throw(TimeoutError("test timeout")))
    process_page((plan["pages"][1],settings,str(tmp_path),str(cache),signature))
    failed = load_page(path,signature,digest,2)
    assert failed["status"] == "ocr_error" and failed["text"] == ""
    assert failed["review_status"] == "not_reviewed"
    assert file_hash(source) == digest


def test_followup_text_can_be_read_without_becoming_an_automatic_candidate(tmp_path):
    from pilot30.ocr_batch import load_candidate_corpus

    _, digest, settings = fixture_collection(tmp_path)
    plan = build_plan(tmp_path, settings)
    signature = settings_id(settings)
    cache = tmp_path / "data/interim/ocr" / signature
    out = tmp_path / "outputs/ocr"
    out.mkdir()
    (out / "run_manifest.json").write_text(json.dumps(dict(settings=settings, settings_id=signature)))
    process_page((plan["pages"][0], settings, str(tmp_path), str(cache), signature))
    path = page_path(cache, digest, 1)
    page = json.loads(path.read_text(encoding="utf-8"))
    revised = "Text from two separately rotated halves of a scanned financial report."
    page.update(status="ocr_text_candidate", text=revised, ocr_text=revised,
                text_sha256=hashlib.sha256(revised.encode()).hexdigest(),
                selected_text_source="followup_split_facing_pages_400",
                followup_review={"revision": "test_split", "has_unresolved_text": True})
    path.write_text(json.dumps(page), encoding="utf-8")
    summary = summarize(tmp_path, plan, cache, out)
    assert summary["agent_compared_pages"] == 1
    status, pages = load_candidate_corpus(tmp_path, {digest})
    assert status == "partial"
    assert pages[digest][1]["text"] == revised
    assert pages[digest][1]["status"] == "ocr_followup_review"
    assert pages[digest][1]["followup_review"]["has_unresolved_text"]


def test_plan_rejects_changed_raw_pdf(tmp_path):
    source, _, settings = fixture_collection(tmp_path)
    source.write_bytes(source.read_bytes()+b"\n")
    with pytest.raises(ValueError,match="hash mismatch"):
        build_plan(tmp_path,settings)


def test_orientation_retry_requires_confidence_and_content():
    assert osd_rotation("Rotate: 90\nOrientation confidence: 8.42\n") == (90,8.42)
    assert osd_rotation("Too few characters") == (0,0.)
    original=dict(mean_confidence=50,word_count=10)
    assert prefer_retry(original,"long text "*10,dict(mean_confidence=85,word_count=10))
    assert not prefer_retry(original,"long text "*10,dict(mean_confidence=52,word_count=10))
    assert not prefer_retry(original,"only one",dict(mean_confidence=99,word_count=1))


def test_orientation_keeps_first_pass_and_tsv(tmp_path,monkeypatch):
    source,digest,settings=fixture_collection(tmp_path)
    plan=build_plan(tmp_path,settings)
    cache=tmp_path/"data/interim/ocr"/settings_id(settings)
    def engine(command,**kwargs):
        if command[-1]=="0":
            return SimpleNamespace(returncode=0,stdout=b"Rotate: 90\nOrientation confidence: 8.42\n",stderr=b"")
        base=Path(command[2])
        base.with_suffix(".txt").write_text("SYNTHETIC ONLY. A full line of OCR text for testing orientation.",encoding="utf-8")
        base.with_suffix(".tsv").write_text("level\tconf\ttext\n"+"5\t95\tTEST\n"*10,encoding="utf-8")
        return SimpleNamespace(returncode=0,stderr=b"")
    monkeypatch.setattr("pilot30.ocr_batch.subprocess.run",engine)
    page=plan["pages"][1]
    process_page((page,settings,str(tmp_path),str(cache),settings_id(settings)))
    path=page_path(cache,digest,2)
    data=json.loads(path.read_text(encoding="utf-8"))
    data.update(mean_confidence=45,status="ocr_low_confidence_review")
    path.write_text(json.dumps(data),encoding="utf-8")
    result=repair_page((str(tmp_path),str(path),settings,dict(version="test")))
    assert result["result"] == "rotation_selected"
    corrected=load_page(path,settings_id(settings),digest,2)
    assert corrected["first_pass"]["mean_confidence"] == 45
    assert corrected["rotation_correction_clockwise"] == 90
    assert corrected["review_status"] == "not_reviewed"
    assert corrected["tsv_file"].endswith(".rot90.tsv.gz")
    assert path.with_suffix(".tsv.gz").is_file()
    assert file_hash(source) == digest


def test_native_image_supplement_preserves_streams_and_later_changes(tmp_path,monkeypatch):
    source,_,settings=fixture_collection(tmp_path)
    stream=io.BytesIO()
    Image.new("RGB",(100,100),"white").save(stream,format="PNG")
    replacement=source.with_name("image.pdf")
    with fitz.open(source) as pdf:
        pdf[0].insert_image(pdf[0].rect,stream=stream.getvalue(),overlay=False)
        pdf[0].insert_textbox((50,100,400,280),"SYNTHETIC ONLY. Native text with image. "*6,fontsize=10)
        pdf.save(replacement)
    digest=file_hash(replacement)
    metadata=tmp_path/"outputs/collection/document_metadata.csv"
    with metadata.open(encoding="utf-8-sig",newline="") as f:rows=list(csv.DictReader(f))
    for row in rows:row.update(file_hash=digest,local_path="data/raw/image.pdf")
    with metadata.open("w",encoding="utf-8",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    plan=build_plan(tmp_path,settings)
    assert not plan["pages"][0]["ocr_reason"]
    out=tmp_path/"outputs/ocr";out.mkdir()
    (out/"page_plan.json").write_text(json.dumps(plan),encoding="utf-8")
    cache=tmp_path/"data/interim/ocr"/plan["settings_id"]
    process_page((plan["pages"][0],settings,str(tmp_path),str(cache),plan["settings_id"]))
    def fake_engine(command,**kwargs):
        base=Path(command[2])
        base.with_suffix(".txt").write_text("SYNTHETIC ONLY. Additional OCR stream from an image.",encoding="utf-8")
        base.with_suffix(".tsv").write_text("level\tconf\ttext\n5\t95\tTEST\n",encoding="utf-8")
        return SimpleNamespace(returncode=0,stderr=b"")
    class InlinePool:
        def __init__(self,**kwargs):pass
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def map(self,function,jobs,**kwargs):return map(function,jobs)
    monkeypatch.setattr("pilot30.ocr_batch.subprocess.run",fake_engine)
    monkeypatch.setattr("pilot30.ocr_batch.ProcessPoolExecutor",InlinePool)
    record=supplement_native(tmp_path,workers=1)
    assert record["pages_requested"] == record["pages_completed"] == 1
    path=page_path(cache,digest,1)
    data=load_page(path,plan["settings_id"],digest,1)
    assert data["native_text"] == plan["pages"][0]["native_text"]
    assert data["ocr_text"].startswith("SYNTHETIC ONLY")
    assert data["selection_extension_id"] and data["review_status"] == "not_reviewed"
    data["later_check"]="must survive extension resume"
    path.write_text(json.dumps(data),encoding="utf-8")
    supplement_native(tmp_path,workers=1)
    assert json.loads(path.read_text(encoding="utf-8"))["later_check"] == data["later_check"]
    assert file_hash(replacement) == digest
