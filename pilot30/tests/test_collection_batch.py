import hashlib
import io
import zipfile
from types import SimpleNamespace

import pandas as pd
import pytest

from pilot30.collection_batch import MaterialCollection, RemoteZip
from pilot30.discovery_http import Page


class Response:
    def __init__(self, body, start, total, status=206):
        self.body, self.status_code = body, status
        self.headers={'Content-Range':f'bytes {start}-{start+len(body)-1}/{total}'}
    def __enter__(self): return self
    def __exit__(self,*args): pass
    def iter_content(self,size):
        for i in range(0,len(self.body),size): yield self.body[i:i+size]


def range_client(body,status=206,cache=None):
    requests=[]
    def get(url,**kwargs):
        spec=kwargs['headers']['Range'].removeprefix('bytes=')
        if spec.startswith('-'): start,end=max(0,len(body)-int(spec[1:])),len(body)-1
        else: start,end=map(int,spec.split('-'))
        requests.append((start,end))
        return Response(body[start:end+1],start,len(body),status)
    return SimpleNamespace(_robots=lambda url:None,requests_used=0,config={'max_requests':100},cache=cache,
        source_config={'timeout_seconds':3},ledger=[],session=SimpleNamespace(get=get,pilot30_tls_backend='system')), requests


def test_selective_zip_reads_exact_member_without_extracting_paths(tmp_path):
    stream=io.BytesIO()
    with zipfile.ZipFile(stream,'w',compression=zipfile.ZIP_STORED) as z:
        z.writestr('full_data/AAA/AAA_23N_BCTN.pdf',b'%PDF-1.7\n'+b'a'*180000)
        z.writestr('full_data/BBB/BBB_24N_BCTN.pdf',b'%PDF-1.7\n'+b'b'*180000)
    body=stream.getvalue();client,calls=range_client(body,cache=tmp_path)
    remote=RemoteZip(client,'https://example.org/corpus.zip')
    with zipfile.ZipFile(remote) as z:
        pdf=z.read('full_data/AAA/AAA_23N_BCTN.pdf')
    assert pdf==b'%PDF-1.7\n'+b'a'*180000
    assert sum(end-start+1 for start,end in calls)<len(body)
    assert all(row['http_status']==206 for row in client.ledger)


def test_ignored_range_rejected_before_reading_large_response():
    client,_=range_client(b'x'*100000,status=200)
    with pytest.raises(ValueError,match='range_not_supported_http_200'):
        RemoteZip(client,'https://example.org/huge.zip')


def test_candidate_download_never_becomes_temporally_verified(tmp_path):
    # No network / project bootstrap: exercise classification and provenance boundary.
    m=MaterialCollection.__new__(MaterialCollection);m.candidates=[]
    p=Page('https://issuer.example/ir',b'','text/html','sourcehash','2026-10-21')
    m.add({'ticker':'AAA'},'https://issuer.example/BCTC-2024-kiem-toan.pdf',
          'Báo cáo tài chính kiểm toán 2024',p,date_raw='2025-03-31',pub_candidate='2025-03-31')
    row=m.candidates[0]
    assert row['publication_date']==''
    assert row['publication_date_verified'] is False
    assert row['selected_for_analysis'] is False
    assert row['audited'] is False
    assert row['classification_status']=='candidate_content_review_required'


def test_different_archive_members_keep_different_ids():
    m=MaterialCollection.__new__(MaterialCollection);m.candidates=[]
    p=Page('https://example.org/index.csv',b'','text/csv','indexhash','')
    for year in [2023,2024]:
        m.add({'ticker':'AAA'},'https://example.org/vn_bctn_2021_2025.zip',f'Annual report {year}',p,
              year=year,member=f'AAA/{year}.pdf',sha=str(year)*16)
    assert len(m.candidates)==2
    assert len({r['document_id'] for r in m.candidates})==2
    assert all(r['classification_status']=='candidate_content_review_required' for r in m.candidates)


def test_large_zip_member_uses_small_resumable_ranges(tmp_path):
    stream=io.BytesIO();expected=b'%PDF-1.7\n'+b'a'*(3*1024*1024)
    with zipfile.ZipFile(stream,'w',compression=zipfile.ZIP_STORED) as z:
        z.writestr('AAA.pdf',expected)
    body=stream.getvalue();client,calls=range_client(body,cache=tmp_path)
    with zipfile.ZipFile(RemoteZip(client,'https://example.org/big.zip')) as z:
        assert z.read('AAA.pdf')==expected
    assert max(end-start+1 for start,end in calls)<=1024*1024
    client2,calls2=range_client(body,cache=tmp_path)
    with zipfile.ZipFile(RemoteZip(client2,'https://example.org/big.zip')) as z:
        assert z.read('AAA.pdf')==expected
    assert len(calls2)<len(calls)


def test_conflicting_source_year_is_not_silently_accepted():
    m=MaterialCollection.__new__(MaterialCollection);m.candidates=[]
    p=Page('https://example.org/api',b'','application/json','sourcehash','')
    m.add({'ticker':'AAA'},'https://example.org/BCTC_2024.pdf','BCTC năm 2024',p,year=2023)
    assert m.candidates[0]['classification_status']=='year_conflict_content_review_required'


def test_partial_download_preserves_complete_candidate_checkpoint(tmp_path):
    m=MaterialCollection.__new__(MaterialCollection)
    m.root=tmp_path;m.candidates=[];m.metadata=[];m.blocked_origins={}
    p=Page('https://example.org/ir',b'','text/html','synthetic_hash','')
    for year in [2023,2024]:
        m.add({'ticker':'AAA'},f'https://example.org/annual-{year}.pdf',f'Annual report {year}',p)
    calls=[]
    def collect(frame,previous):
        calls.extend(frame.document_id)
        return frame.assign(download_status='downloaded',download_reason='',file_hash='synthetic_hash',page_count=10)
    checkpoints=[]
    m.collector=SimpleNamespace(collect=collect)
    m.save=lambda:checkpoints.append({r['document_id'] for r in m.candidates})
    wanted=m.candidates[0]['document_id']
    m.download('AAA',document_ids=[wanted])
    assert calls==[wanted]
    assert len(m.metadata)==1
    assert checkpoints and all(len(ids)==2 for ids in checkpoints)


def test_transient_windows_reader_lock_does_not_lose_checkpoint(tmp_path,monkeypatch):
    from pilot30 import common
    real_replace=common.os.replace
    calls=[]
    def temporarily_locked(source,destination):
        calls.append(destination)
        if len(calls)==1:raise PermissionError('temporary sharing violation')
        real_replace(source,destination)
    monkeypatch.setattr(common.os,'replace',temporarily_locked)
    monkeypatch.setattr(common.time,'sleep',lambda duration:None)
    destination=tmp_path/'checkpoint.csv'
    destination.write_text('old data',encoding='utf-8')
    common.atomic_csv(pd.DataFrame([{'ticker':'AAA'}]),destination)
    assert pd.read_csv(destination).ticker.tolist()==['AAA']
    assert len(calls)==2

@pytest.mark.parametrize(("contents", "status"), [
    (None, "missing_source"),
    ("", "empty_source"),
    ("ticker,year,exchange,item_code,value\n", "empty_source"),
    ("ticker,year\nAAM,2024\n", "invalid_source_missing_columns:exchange,item_code,value"),
])
def test_secondary_panel_reports_unavailable_inputs(tmp_path, contents, status):
    if contents is not None:
        (tmp_path / "secondary_financial_observations.csv").write_text(contents)
    state, panel = MaterialCollection.secondary_panel(SimpleNamespace(out=tmp_path), ["AAM"])
    assert state == status
    assert panel.empty
    assert {"ticker", "icr_candidate", "fd_candidate"} <= set(panel.columns)


def test_secondary_panel_leaves_missing_values_undefined(tmp_path):
    pd.DataFrame([
        dict(ticker="AAM", year=2024, exchange="HOSE", item_code="is_lai_lo_rong_truoc_thue", value=25),
        dict(ticker="OTHER", year=2024, exchange="HNX", item_code="bs_tong_tai_san", value=100),
    ]).to_csv(tmp_path / "secondary_financial_observations.csv", index=False)
    status, panel = MaterialCollection.secondary_panel(SimpleNamespace(out=tmp_path), ["AAM"])
    assert status == "partial_source"
    assert panel["ticker"].tolist() == ["AAM"]
    assert panel["pbt_source_value"].tolist() == [25]
    assert panel[["icr_candidate", "fd_candidate"]].isna().all().all()


def test_extract_scanned_pdf_reuses_only_intact_ocr_candidates(tmp_path, monkeypatch):
    import json

    import pymupdf

    from pilot30.ocr_batch import settings_id

    pdf_path = tmp_path / "scan.pdf"
    with pymupdf.open() as pdf:
        pdf.new_page().draw_rect(pymupdf.Rect(20, 20, 100, 100))
        pdf.new_page().draw_rect(pymupdf.Rect(20, 20, 100, 100))
        pdf.save(pdf_path)
    digest = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
    cfg = {
        "financial_variables": {"variables": {"assets": ["Total assets"]}},
        "esgdq_rubric": {},
        "project": {"minimum_page_chars": 10, "ocr_languages": "eng"},
    }
    monkeypatch.setattr("pilot30.collection_batch.load_config", lambda root, name: cfg[name])
    collection = MaterialCollection.__new__(MaterialCollection)
    collection.root, collection.out = tmp_path, tmp_path / "outputs/collection"
    collection.metadata = [
        dict(document_id=ticker, ticker=ticker, document_type="audited_financial",
             fiscal_year=2024, local_path=pdf_path.name, file_hash=digest, download_status="downloaded")
        for ticker in ["AAM", "OTHER"]
    ]

    ocr = tmp_path / "outputs/ocr"
    ocr.mkdir(parents=True)
    settings = {"minimum_page_chars": 10}
    signature = settings_id(settings)
    text = "Total assets 12345"
    rows = [
        dict(file_hash=digest, page=page, text=text, ocr_text=text, selected_text_source="ocr",
             method="tesseract", status=status, settings_id=signature,
             text_sha256=hashlib.sha256(text.encode()).hexdigest())
        for page, status in [(1, "ocr_text_candidate"), (2, "ocr_low_confidence_review")]
    ]

    def publish():
        body = "".join(json.dumps(row) + "\n" for row in rows).encode()
        (ocr / "corpus.jsonl").write_bytes(body)
        (ocr / "ocr_status.json").write_text(json.dumps(dict(
            status="completed", settings_id=signature, source_pdf_hashes_unchanged=True,
            corpus_sha256=hashlib.sha256(body).hexdigest(), corpus_pages=len(rows))))
        (ocr / "run_manifest.json").write_text(json.dumps(dict(settings=settings, settings_id=signature)))

    publish()
    summary = collection.extract(["AAM"], use_ocr=True)
    assert summary["secondary_financial_status"] == "missing_source"
    assert summary["ocr_used_pages"] == 1
    assert summary["ocr_required_pages"] == summary["ocr_flagged_pages"] == 1
    assert summary["approved_financial_values"] == 0
    assert summary["approved_esgdq_scores"] == 0
    status_path = collection.out / "by_tickers/AAM/pdf_extraction_status.csv"
    assert not pd.read_csv(status_path).loc[0, "fully_readable"]
    candidates = pd.read_csv(collection.out / "by_tickers/AAM/financial_candidates.csv")
    assert candidates["ticker"].tolist() == ["AAM"]
    assert candidates["source_page"].tolist() == [1]
    assert candidates["document_hash"].tolist() == [digest]
    assert candidates["extraction_method"].tolist() == ["tesseract_batch"]
    assert candidates["review_required"].all()

    rows[0]["selected_text_source"] = "ocr_orientation_retry"
    publish()
    rotated = collection.extract(["AAM"], use_ocr=True)
    assert rotated["ocr_corpus_status"] == "completed"
    assert rotated["ocr_used_pages"] == 1
    assert not pd.read_csv(status_path).loc[0, "fully_readable"]

    rows[1]["status"] = "ocr_text_candidate"
    publish()
    fully_covered = collection.extract(["AAM"], use_ocr=True)
    assert fully_covered["ocr_required_pages"] == 0
    assert pd.read_csv(status_path).loc[0, "fully_readable"]

    rows[0]["settings_id"] = "stale"
    publish()
    assert collection.extract(["AAM"], use_ocr=True)["ocr_corpus_status"] == "invalid_corpus_page"
    rows[0]["settings_id"] = signature
    rows[0]["text_sha256"] = "corrupt"
    publish()
    result = collection.extract(["AAM"], use_ocr=True)
    assert result["ocr_corpus_status"] == "invalid_corpus_page"
    assert result["ocr_used_pages"] == result["financial_candidates"] == 0
