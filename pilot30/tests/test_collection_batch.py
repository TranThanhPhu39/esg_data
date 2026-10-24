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
