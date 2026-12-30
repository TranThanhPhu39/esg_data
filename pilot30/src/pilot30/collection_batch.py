"""Real, resumable material collection, separate from the validated research sample.

Never promotes records into external inputs, assigns publication dates from retrieval
dates, or treats a downloaded candidate as an audited/analysis-ready observation.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import time
import zipfile
from pathlib import Path
from urllib.parse import urlencode, urljoin, urlsplit, unquote

import pandas as pd
from bs4 import BeautifulSoup

from .common import atomic_csv, atomic_json, file_hash, load_config, read_table, stable_id, utc_now
from .discovery_http import DiscoveryClient, Page, normalize_url
from .financial_extractor import fold
from .report_collector import Collector, MANIFEST_FIELDS, METADATA_FIELDS
from .report_discovery import classify_report

VCI_LIST = 'https://trading.vietcap.com.vn/api/price/symbols/getAll'
HF_BASE = 'https://huggingface.co/datasets/thanhnp-uel/vietnam-listed-companies-financial-statements/resolve/v1.0.0/'
ZENODO_INDEX = 'https://zenodo.org/records/20949551/files/file_index_full.csv?download=1'
ZENODO_ZIP = 'https://zenodo.org/records/20949551/files/vn_bctn_2021_2025.zip?download=1'
HF_HOSTS = ['huggingface.co','cdn-lfs.huggingface.co','cdn-lfs.hf.co','cas-bridge.xethub.hf.co','us.aws.cdn.hf.co','us.gcp.cdn.hf.co']
EXTRA_FIELDS = ['title','discovered_on_url','source_snapshot_hash','classification_status',
                'source_date_raw','publication_date_candidate','archive_member','dataset_sha256']


class RemoteZip(io.RawIOBase):
    """Read only requested public ZIP byte ranges; refuse an ignored Range header.

    zipfile handles ZIP64, decompression and CRC. Extracted PDFs additionally have
    to match the publisher's per-file SHA256. No archive extraction onto paths.
    """
    def __init__(self, client, url, max_member_bytes=104857600):
        self.client, self.url, self.pos = client, normalize_url(url), 0
        self.limit, self.blocks = max_member_bytes, []
        tail, start, total = self._get('bytes=-65557')
        self.size = total
        self.blocks.append((start, tail))

    def _get(self, header):
        started=time.monotonic()
        self.client._robots(self.url)
        if self.client.requests_used >= self.client.config['max_requests']:
            raise ValueError('request_budget_exhausted')
        self.client.requests_used += 1
        with self.client.session.get(self.url, headers={'Range':header,'Accept-Encoding':'identity'},
                stream=True, timeout=self.client.source_config['timeout_seconds'], allow_redirects=False) as r:
            if r.status_code != 206:
                raise ValueError(f'range_not_supported_http_{r.status_code}')
            match = re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)', r.headers.get('Content-Range',''))
            if not match:
                raise ValueError('invalid_content_range')
            start,end,total = map(int,match.groups())
            if end-start+1 > self.limit or end>=total or end<start:
                raise ValueError('range_too_large_or_invalid')
            body=bytearray()
            for chunk in r.iter_content(16384):
                body.extend(chunk)
                if time.monotonic()-started>90:
                    raise ValueError('archive_range_transfer_time_budget_exceeded')
                if len(body)>end-start+1:
                    raise ValueError('range_response_exceeded_declared_length')
            if len(body)!=end-start+1:
                raise ValueError('truncated_range')
            self.client.ledger.append(dict(url=self.url,method='GET',range=header,http_status=206,
                retrieved_at=utc_now(),bytes=len(body),file_hash=hashlib.sha256(body).hexdigest(),
                status='ok',tls_backend=self.client.session.pilot30_tls_backend))
            return bytes(body), start,total

    def seekable(self): return True
    def readable(self): return True
    def tell(self): return self.pos
    def seek(self, offset, whence=0):
        target=offset if whence==0 else self.pos+offset if whence==1 else self.size+offset
        if target<0: raise ValueError('negative_seek')
        self.pos=target
        return target
    def read(self,n=-1):
        n=self.size-self.pos if n<0 else min(n,self.size-self.pos)
        if n<=0:return b''
        if n>self.limit:raise ValueError('zip_read_budget_exceeded')
        for start,body in self.blocks:
            if start<=self.pos and self.pos+n<=start+len(body):
                out=body[self.pos-start:self.pos-start+n];self.pos+=n;return out
        start=self.pos;chunks=[];offset=start
        # Multi-megabyte archive responses can be truncated by intermediaries.
        # Persist independently checked small ranges so retry does not start over.
        while offset<start+n:
            length=min(1024*1024,start+n-offset)
            header=f'bytes={offset}-{offset+length-1}'
            cache=self.client.cache/f'{stable_id(self.url,header,self.size)}.range'
            info_path=cache.with_suffix('.range.json')
            if cache.exists() and info_path.exists():
                info=json.loads(info_path.read_text(encoding='utf-8'))
                if cache.stat().st_size==length and file_hash(cache)==info['file_hash']:
                    chunks.append(cache.read_bytes());offset+=length;continue
            body,actual,total=self._get(header)
            if actual!=offset or total!=self.size or len(body)!=length:
                raise ValueError('range_offset_or_archive_size_changed')
            self.client.cache.mkdir(parents=True,exist_ok=True)
            cache.write_bytes(body)
            atomic_json(dict(file_hash=hashlib.sha256(body).hexdigest(),retrieved_at=utc_now(),range=header),info_path)
            chunks.append(body);offset+=length
        body=b''.join(chunks)
        if n<2*1024*1024:self.blocks.append((start,body))
        self.pos+=len(body)
        return body


class MaterialCollection:
    def __init__(self,root,offline=False):
        self.root=Path(root)
        self.out=self.root/'outputs/collection';self.out.mkdir(parents=True,exist_ok=True)
        self.raw=self.root/'data/raw';self.raw.mkdir(parents=True,exist_ok=True)
        self.supp=self.raw/'supplemental';self.supp.mkdir(exist_ok=True)
        self.sources=load_config(root,'data_sources')
        self.sources.update(timeout_seconds=25,retries=0,max_download_seconds=150)
        cfg=load_config(root,'discovery');cfg.update(max_requests=1200,max_html_bytes=20*1024*1024)
        self.client=DiscoveryClient(root,self.sources,cfg,offline=offline)
        self.collector=Collector(root,self.sources,offline=offline)
        self.candidates=read_table(self.out/'report_candidates.csv',MANIFEST_FIELDS+EXTRA_FIELDS).to_dict('records')
        self.metadata=read_table(self.out/'document_metadata.csv',METADATA_FIELDS+EXTRA_FIELDS).to_dict('records')
        event_path=self.out/'source_attempts.csv'
        try:self.events=read_table(event_path,['ticker','stage','status','reason','recorded_at']).to_dict('records')
        except pd.errors.EmptyDataError:self.events=[]
        self.remote_zip=None;self.zip_handle=None
        self.blocked_origins={}
        for row in self.metadata:
            reason=row.get('download_reason','')
            if reason.startswith('robots_') and row.get('retrieval_date','')[:10]==utc_now()[:10]:
                self.blocked_origins[urlsplit(row['source_url']).netloc]=reason

    def verify_secondary_checksums(self):
        checks=read_table(self.supp/'financial_checksums.csv')
        for ex in ['HSX','HNX']:
            for st in ['balance_sheet','income_statement']:
                suffix=f'{st}/{ex}.parquet'
                rows=checks[checks['file'].str.replace('\\','/',regex=False).str.endswith(suffix)]
                path=self.supp/f'{ex}_{st}_v1.0.0.parquet'
                if len(rows)!=1 or file_hash(path)!=rows.iloc[0].sha256:
                    raise ValueError(f'secondary_dataset_checksum_mismatch:{path.name}')

    def fetch(self,url):
        p=self.client.fetch(url,HF_HOSTS if url.startswith(HF_BASE) else [urlsplit(url).hostname])
        if p is None:raise ValueError(self.client.ledger[-1]['reason'])
        return p

    def bootstrap(self):
        files={'vci_symbols.json':VCI_LIST,'zenodo_file_index.csv':ZENODO_INDEX,
               'financial_dataset_card.md':HF_BASE.replace('/resolve/','/raw/')+'README.md',
               'financial_checksums.csv':HF_BASE+'metadata/parquet_checksums.csv',
               'financial_manifest.json':HF_BASE+'metadata/dataset_manifest.json',
               'annual_corpus_LICENSE.txt':'https://raw.githubusercontent.com/thanhnp-uel/vietnam-listed-companies-annual-reports/main/LICENSE.txt'}
        for st in ['balance_sheet','income_statement']:
            for ex in ['HSX','HNX']:
                files[f'{ex}_{st}_v1.0.0.parquet']=HF_BASE+f'data/{st}/{ex}.parquet'
        source_index=read_table(self.out/'supplemental_sources.csv',['file','source_url','file_hash','retrieved_at']).to_dict('records')
        for name,url in files.items():
            path=self.supp/name
            existing=next((r for r in source_index if r['file']==name and path.exists() and r['file_hash']==file_hash(path)),None)
            if existing:continue
            try:
                p=self.fetch(url)
                if path.exists() and file_hash(path)!=p.file_hash:
                    snapshot=self.supp/'snapshots'/p.file_hash
                    snapshot.parent.mkdir(exist_ok=True)
                    if not snapshot.exists():snapshot.write_bytes(p.body)
                    self.event('',f'bootstrap:{name}','source_changed_review_required',p.file_hash)
                    continue
                if not path.exists():path.write_bytes(p.body)
                source_index=[r for r in source_index if r['file']!=name]
                source_index.append(dict(file=name,source_url=url,file_hash=p.file_hash,retrieved_at=p.retrieved_at))
                atomic_csv(pd.DataFrame(source_index),self.out/'supplemental_sources.csv')
                print('source',name,len(p.body),flush=True)
            except Exception as exc:self.event('',f'bootstrap:{name}','failed',str(exc))
        self.save()
        self.prepare_secondary_observations()

    def prepare_secondary_observations(self):
        self.verify_secondary_checksums()
        values = pd.concat([
            pd.read_parquet(self.supp / f'{exchange}_{statement}_v1.0.0.parquet')
            for exchange in ['HSX', 'HNX']
            for statement in ['balance_sheet', 'income_statement']
        ], ignore_index=True)
        atomic_csv(values[values.year.isin([2023, 2024, 2025])],
                   self.out / 'secondary_financial_observations.csv')
        atomic_csv(values[['statement', 'item_code', 'item_name']].drop_duplicates(),
                   self.out / 'secondary_item_dictionary.csv')
        return values

    def cohort(self,n=30,seed=42):
        path=self.out/'collection_cohort.csv'
        if path.exists():return read_table(path)
        values = self.prepare_secondary_observations()
        base=values[values.year.eq(2023)].copy()
        # Match exact item codes; ambiguous or absent values stay unknown.
        items={'assets':'bs_tong_tai_san','pbt':'is_lai_lo_rong_truoc_thue',
               'interest':'is_trong_do_chi_phi_lai_vay'}
        if not set(items.values()).issubset(set(base.item_code)):
            raise ValueError('baseline_item_mapping_missing')
        panel=base[base.item_code.isin(items.values())].pivot(index=['ticker','exchange'],columns='item_code',values='value').reset_index()
        panel=panel.rename(columns={code:var+'_source_value' for var,code in items.items()})
        # This provider signs expenses negative. Preserve raw values and only invert
        # negative interest; zero/positive/absent raw expenses remain unresolved.
        interest=-panel.interest_source_value.where(panel.interest_source_value<0)
        panel['interest_magnitude_candidate']=interest
        panel['historical_icr_candidate']=(panel.pbt_source_value+interest)/interest
        panel['risk_group']=panel.historical_icr_candidate.map(lambda x:'Unknown' if pd.isna(x) else 'Risk' if x<1 else 'Healthy')
        vci=pd.DataFrame(json.loads((self.supp/'vci_symbols.json').read_text(encoding='utf-8')))
        official=read_table(self.root/'outputs/discovery/company_candidates.csv')
        pool=official.merge(vci[['symbol','icbCode2','board']],left_on='ticker',right_on='symbol',how='inner',validate='one_to_one')
        pool=pool[~pool.icbCode2.isin(['8300','8500','8700','8900']) & pool.icbCode2.notna() & pool.icbCode2.ne('')].copy()
        panel['exchange']=panel.exchange.replace({'HSX':'HOSE'})
        pool=pool.merge(panel,on=['ticker','exchange'],how='left',validate='one_to_one')
        # A current IPO without a same-exchange 2023 financial observation cannot
        # supply this pilot's baseline. Do this before any report-availability query.
        pool=pool[pd.to_numeric(pool.assets_source_value,errors='coerce').gt(0)].copy()
        # A provider can label all historical rows with the CURRENT exchange (e.g.
        # BSR). Explicit first-trading/listing dates after 2023 override that hint.
        cutoff='2023-12-31'
        late=pool.first_trading_date.gt(cutoff) | pool.listing_date.gt(cutoff)
        pool=pool[~late].copy()
        pool['risk_group']=pool.risk_group.fillna('Unknown')
        a=pd.to_numeric(pool.assets_source_value,errors='coerce')
        q=a[a>0].quantile([1/3,2/3]).tolist()
        pool['size_group']=a.map(lambda x:'Unknown' if pd.isna(x) or x<=0 else 'Small' if x<=q[0] else 'Medium' if x<=q[1] else 'Large')
        pool['stratum']=pool.icbCode2+'|'+pool.size_group+'|'+pool.risk_group
        pool['draw_key']=pool.ticker.map(lambda t:stable_id(seed,t))
        # Predeclared collection allocation preserves both exchanges and a delisted issuer.
        # It does not claim historical-frame completeness or design-valid probabilities.
        selected=[]
        for ex,status,count in [('HNX','delisted',1),('HNX','other',9),('HOSE','other',20)]:
            bucket=pool[(pool.exchange==ex) & ((pool.listing_status=='delisted') if status=='delisted' else (pool.listing_status!='delisted'))].copy()
            for _ in range(count):
                remaining=bucket[~bucket.ticker.isin(selected)]
                if remaining.empty:raise ValueError('collection_bucket_has_insufficient_candidates')
                chosen=pool[pool.ticker.isin(selected)]
                # Greedy marginal coverage, then stratum coverage and deterministic tie break.
                def priority(r):
                    fresh=sum(r[f] not in set(chosen[f]) for f in ['icbCode2','size_group','risk_group'])
                    return (-fresh,int(r.stratum in set(chosen.stratum)),r.draw_key)
                row=min((r for _,r in remaining.iterrows()),key=priority)
                selected.append(row.ticker)
        if n!=30:raise ValueError('collection_design_currently_requires_n_30')
        cohort=pool[pool.ticker.isin(selected)].sort_values(['exchange','ticker']).copy()
        cohort['sample_status']='provisional_collection_cohort_not_validated_sample'
        cohort['selection_reason']='seed42_marginal_industry_size_historical_icr_coverage;no_future_FD_or_report_availability'
        cohort['baseline_status']='secondary_dataset_unit_scope_publication_dates_unverified'
        atomic_csv(pool.sort_values('ticker'),self.out/'collection_candidate_pool.csv')
        atomic_csv(cohort,path)
        atomic_json(dict(created_at=utc_now(),seed=seed,n=30,base_year=2023,baseline_items=items,
            size_thresholds_source_units=q,historical_frame_complete=False,validated_sample=False,
            allocation={'HOSE':20,'HNX_current':9,'HNX_delisted':1},
            input_hashes={p.name:file_hash(p) for p in self.supp.iterdir() if p.is_file()},
            limitation='Current directory plus four observed delistings; secondary baseline values have no verified historical publication dates. No inference of population representativeness.'),self.out/'cohort_design.json')
        return cohort

    def event(self,ticker,stage,status,reason=''):
        self.events.append(dict(ticker=ticker,stage=stage,status=status,reason=reason,recorded_at=utc_now()))

    def form(self,path,payload):
        allowed={'/ModuleIssuer/List/BaoCaoDinhKy','/ModuleArticles/ArticlesCPEtfs/PopupTinCongBoDetail'}
        if path not in allowed:raise ValueError('unsupported_read_only_form')
        url='https://www.hnx.vn'+path
        key=stable_id('POST',url,json.dumps(payload,sort_keys=True))
        blob=self.client.cache/f'{key}.form';info_path=self.client.cache/f'{key}.form.json'
        if blob.exists() and info_path.exists():
            info=json.loads(info_path.read_text(encoding='utf-8'))
            if file_hash(blob)==info['file_hash']:
                return Page(url,blob.read_bytes(),'text/html',info['file_hash'],info['retrieved_at'],True)
        if self.client.offline:raise ValueError('offline_form_cache_miss')
        if self.client.requests_used>=self.client.config['max_requests']:raise ValueError('request_budget_exhausted')
        self.client._robots(url);self.client.requests_used+=1
        with self.client.session.post(url,data=payload,stream=True,allow_redirects=False,timeout=self.sources['timeout_seconds']) as response:
            if response.status_code!=200:raise ValueError(f'form_http_{response.status_code}')
            chunks=[];size=0
            for chunk in response.iter_content(65536):
                size+=len(chunk)
                if size>self.client.config['max_html_bytes']:raise ValueError('form_response_too_large')
                chunks.append(chunk)
        body=b''.join(chunks);digest=hashlib.sha256(body).hexdigest();stamp=utc_now()
        self.client.cache.mkdir(parents=True,exist_ok=True)
        blob.write_bytes(body)
        immutable=self.client.cache/f'{digest}.body'
        if not immutable.exists():immutable.write_bytes(body)
        atomic_json(dict(file_hash=digest,retrieved_at=stamp,url=url,method='POST',payload=payload),info_path)
        self.client.ledger.append(dict(url=url,method='POST',payload=json.dumps(payload),status='ok',http_status=200,bytes=size,file_hash=digest,retrieved_at=stamp))
        return Page(url,body,'text/html',digest,stamp)

    def add(self,company,url,title,page,year=None,date_raw='',pub_candidate='',member='',sha=''):
        url=normalize_url(url)
        classified=classify_report(title,'https://archive-member.invalid/'+member if member else url)
        y=str(year or classified['fiscal_year'])
        if y not in {'2023','2024','2025'}:return
        kind=classified['document_type']
        if kind not in {'annual','audited_financial','financial_unconfirmed','sustainability'}:return
        if kind=='annual' and y=='2025':return # features only 2023/24
        key=stable_id(company['ticker'],url,member)
        row=dict.fromkeys(MANIFEST_FIELDS+EXTRA_FIELDS,'')
        row.update(document_id=key,ticker=company['ticker'],document_type=kind,fiscal_year=y,source_url=url,
            source_verified=True,access_terms_reviewed=True,report_scope=classified['report_scope'],audited=False,
            selected_for_analysis=False,standalone_fallback_approved=False,data_kind='real',version='collection_candidate',
            publication_date_verified=False,title=title,discovered_on_url=page.url,source_snapshot_hash=page.file_hash,
            classification_status='candidate_content_review_required',source_date_raw=str(date_raw),
            publication_date_candidate=pub_candidate,archive_member=member,dataset_sha256=sha,expected_file_hash=sha)
        if (classified['fiscal_year'] and classified['fiscal_year']!=y) or 'year_conflict' in classified['classification_reason']:
            row['classification_status']='year_conflict_content_review_required'
        if not any(r['document_id']==key for r in self.candidates):self.candidates.append(row)

    def hose(self,company):
        sid=json.loads(company['field_evidence'])['raw']['id']
        for media in [5,6]:
            for num in range(1,11):
                url=f'https://api.hsx.vn/m/api/v1/1/mediafiles/{media}/{sid}?'+urlencode(dict(pageIndex=num,pageSize=1000,year=0))
                page=self.fetch(url);data=json.loads(page.body)['data']
                for f in data['list']:
                    if fold(f.get('type','')) in {'quy','ban nien'}:continue
                    if not f.get('filePath','').lower().endswith('.pdf'):continue
                    self.add(company,f['filePath'].replace('~','https://staticfile.hsx.vn'),f['fileName'],page,
                             year=f.get('time') if re.fullmatch(r'20\d\d',str(f.get('time',''))) else None,
                             date_raw=json.dumps({k:f.get(k) for k in ['publishDate','publishFrom','createdDate']}))
                if num>=data['paging']['totalPages']:break
        # The general securities list omits some report categories. Read relatedType too.
        for num in range(1,11):
            url=f'https://api.hsx.vn/n/api/v1/1/news/relatedType/{sid}/1?'+urlencode(dict(pageIndex=num,pageSize=1000,startDate='2024-01-01',endDate=utc_now()[:10]))
            page=self.fetch(url);data=json.loads(page.body)['data']
            for news in data['list']:
                kind=classify_report(news['title'],'https://placeholder.invalid/file.pdf')
                if kind['document_type'] not in {'annual','sustainability'} or kind['fiscal_year'] not in {'2023','2024'}:continue
                attachments=self.fetch(f"https://api.hsx.vn/m/api/v1/1/mediafiles/1/{news['id']}?pageIndex=1&pageSize=100")
                for f in json.loads(attachments.body)['data']['list']:
                    if f.get('filePath','').lower().endswith('.pdf'):
                        self.add(company,f['filePath'].replace('~','https://staticfile.hsx.vn'),news['title']+' '+f['fileName'],attachments,
                                 date_raw=str(news.get('postedDate','')))
            if num>=data['paging']['totalPages']:break

    def hnx(self,company):
        for num in range(1,11):
            payload=dict(pMarketCode='NY',pNumPage=num,pAction=1,pNhomTin='',pTieuDeTin='',pStockCode=company['ticker'],
                         pFromDate='01/01/2024',pToDate=pd.Timestamp(utc_now()).strftime('%d/%m/%Y'),pOrderBy='',pNumRecord=50)
            page=self.form('/ModuleIssuer/List/BaoCaoDinhKy',payload)
            soup=BeautifulSoup(page.body,'html.parser');rows=soup.select('tbody tr')
            for tr in rows:
                anchor=tr.find('a',onclick=re.compile('XemChiTietDetailArticlesByID'))
                if not anchor:continue
                title=anchor.get_text(' ',strip=True);s=fold(title)
                if any(t in s for t in ['quy ','ban nien','giai trinh','quan tri']):continue
                if not any(t in s for t in ['bao cao tai chinh','bao cao thuong nien','ben vung']):continue
                ys=re.findall(r'(?<!\d)(202[345])(?!\d)',title)
                if len(set(ys))!=1:continue
                if 'thuong nien' in s and ys[0]=='2025':continue
                ident=re.search(r'\((\d+)',anchor['onclick']).group(1)
                popup=self.form('/ModuleArticles/ArticlesCPEtfs/PopupTinCongBoDetail',dict(pArticlesID=int(ident),pFileAttach=1))
                tds=tr.find_all('td');date=tds[1].get_text(' ',strip=True)
                for a in BeautifulSoup(popup.body,'html.parser').select('a[href]'):
                    if '.pdf' in a['href'].lower():
                        # Match year on bound article title; uploaded filename also retained for review.
                        self.add(company,urljoin(popup.url,a['href']),title+' '+a.get_text(' ',strip=True),popup,year=ys[0],date_raw=date,
                                 pub_candidate=pd.to_datetime(date,dayfirst=True).isoformat())
            total=re.search(r'Tổng\s+số\s+([\d.,]+)',soup.get_text(' ',strip=True))
            if len(rows)<50 or (total and num*50>=int(re.sub(r'\D','',total.group(1)))):break

    def zenodo(self,company):
        index=read_table(self.supp/'zenodo_file_index.csv')
        matched=index[(index.ticker_folder==company['ticker']) & index.year_full.isin(['2023','2024']) & index.status.eq('ok')]
        page=Page(ZENODO_INDEX,b'','text/csv',file_hash(self.supp/'zenodo_file_index.csv'),'')
        for _,r in matched.iterrows():
            self.add(company,ZENODO_ZIP,f"Báo cáo thường niên {r.year_full} {r.file_name}",page,
                     year=r.year_full,member=r.relative_path,sha=r.sha256)

    def mirror24h(self,company):
        """Public, server-rendered document links; mirror labels need PDF review."""
        page=self.fetch(f"https://24hmoney.vn/stock/{company['ticker'].lower()}/financial-report")
        soup=BeautifulSoup(page.body,'html.parser')
        for anchor in soup.select('a[href]'):
            title=anchor.get_text(' ',strip=True)
            if '.pdf' not in anchor['href'].lower():continue
            text=fold(title)
            # The mirror also calls annual reports 'financial annual reports'.
            # Keep those out of audited-financial coverage until manually inspected.
            if 'thuong nien' in text:
                self.add(company,urljoin(page.url,anchor['href']),title,page)
                continue
            if 'kiem toan' not in text:continue
            if any(word in text for word in ['quy ','6 thang','ban nien']):continue
            self.add(company,urljoin(page.url,anchor['href']),title,page)

    def cafef(self,company,years=(2023,2024,2025)):
        """Document inventory endpoint observed in the public downloader source.

        No CDN hostname guessing, token collection or challenge workarounds.
        """
        for year in years:
            page=self.fetch('https://cafef.vn/du-lieu/Ajax/PageNew/FileBCTC.ashx?'+
                urlencode(dict(Symbol=company['ticker'],Type=1,Year=year)))
            data=json.loads(page.body)
            if not data.get('Success'):raise ValueError('cafef_inventory_unsuccessful')
            for record in data.get('Data') or []:
                if int(record.get('Year',0))!=year or int(record.get('Quarter',0))!=5:continue
                title=record.get('Name','');text=fold(title)
                if 'kiem toan' not in text or 'tai chinh' not in text:continue
                self.add(company,record['Link'],title,page,year=year)

    def download(self,ticker,document_ids=None):
        old={r['document_id']:r for r in self.metadata}
        allowed=set(document_ids) if document_ids is not None else None
        candidates=[r for r in self.candidates if r['ticker']==ticker
                    and (allowed is None or r['document_id'] in allowed)
                    and not r.get('classification_status','').startswith('rejected_')]
        # Full version inventory is retained; fetch each distinct source, do not silently
        # pick restatements or replace failed companies with more convenient firms.
        for row in candidates:
            prior=old.get(row['document_id'])
            if prior and prior.get('file_hash') and (self.root/prior['local_path']).is_file() and file_hash(self.root/prior['local_path'])==prior['file_hash']:continue
            origin=urlsplit(row['source_url']).netloc
            if origin in self.blocked_origins:
                if prior:continue
                result={**row,'download_status':'manual_required','download_reason':self.blocked_origins[origin],
                        'retrieval_date':utc_now(),'file_hash':'','page_count':''}
                self.metadata.append(result)
                continue
            try:
                if row['archive_member']:
                    # Prefer issuer/exchange copies; corpus only fills uncovered annual cells.
                    covered=any(r['ticker']==ticker and str(r['fiscal_year'])==str(row['fiscal_year']) and r['document_type']=='annual'
                        and r.get('download_status') in {'cached','downloaded'} and int(r.get('page_count') or 0)>=5
                        and 'year_conflict' not in r.get('classification_status','') for r in self.metadata)
                    if covered:continue
                    if self.client.offline:raise ValueError('offline_archive_member_missing')
                    if self.remote_zip is None:
                        self.remote_zip=RemoteZip(self.client,ZENODO_ZIP);self.zip_handle=zipfile.ZipFile(self.remote_zip)
                    member=row['archive_member']
                    names=self.zip_handle.namelist()
                    matches=[name for name in names if name==member or name.endswith('/'+member)]
                    if len(matches)!=1:raise ValueError('archive_member_missing_or_ambiguous')
                    info=self.zip_handle.getinfo(matches[0])
                    if info.file_size>self.sources['max_file_bytes'] or info.compress_size>self.sources['max_file_bytes']:raise ValueError('archive_member_too_large')
                    body=self.zip_handle.read(info)
                    if hashlib.sha256(body).hexdigest()!=row['dataset_sha256']:raise ValueError('dataset_pdf_sha256_mismatch')
                    dest=self.raw/f"{row['dataset_sha256']}.pdf"
                    if not dest.exists():dest.write_bytes(body)
                    source={**row,'local_path':dest.relative_to(self.root).as_posix()}
                else:source=row
                result=self.collector.collect(pd.DataFrame([source]),pd.DataFrame(self.metadata)).iloc[0].to_dict()
                result.update({k:row[k] for k in EXTRA_FIELDS})
                if result.get('download_reason','').startswith('robots_'):
                    self.blocked_origins[origin]=result['download_reason']
            except Exception as exc:
                result={**row,'download_status':'manual_required','download_reason':str(exc),'retrieval_date':utc_now(),'file_hash':'','page_count':''}
            self.metadata=[r for r in self.metadata if r['document_id']!=row['document_id']]+[result]
            self.save()
            print(ticker,row['fiscal_year'],row['document_type'],result['download_status'],result.get('download_reason',''),flush=True)

    def run(self,tickers=None):
        cohort=read_table(self.out/'collection_cohort.csv')
        if tickers:cohort=cohort[cohort.ticker.isin(tickers)]
        for company in cohort.to_dict('records'):
            t=company['ticker'];print('discover',t,company['exchange'],flush=True)
            try:
                (self.hose if company['exchange']=='HOSE' else self.hnx)(company)
                self.event(t,'exchange_discovery','completed')
            except Exception as exc:self.event(t,'exchange_discovery','failed',str(exc))
            try:self.mirror24h(company);self.event(t,'mirror24h','completed')
            except Exception as exc:self.event(t,'mirror24h','failed',str(exc))
            try:self.zenodo(company)
            except Exception as exc:self.event(t,'zenodo_index','failed',str(exc))
            self.save();self.download(t)
            missing=[]
            for year in [2023,2024,2025]:
                if not any(r['ticker']==t and str(r['fiscal_year'])==str(year)
                    and r['document_type'] in {'audited_financial','financial_unconfirmed'}
                    and r.get('download_status') in {'downloaded','cached'} and int(r.get('page_count') or 0)>=5
                    and 'year_conflict' not in r.get('classification_status','') for r in self.metadata):missing.append(year)
            if missing:
                try:
                    self.cafef(company,missing);self.event(t,'cafef_gap_fill','completed',str(missing));self.save();self.download(t)
                except Exception as exc:self.event(t,'cafef_gap_fill','failed',str(exc))
        return self.summary()

    def save(self):
        # Re-evaluate older candidate metadata too, so a resumed run cannot retain
        # a previously silent conflict between an API year and the file's year.
        for row in self.candidates+self.metadata:
            # Content adjudications must survive later discovery/title classification.
            if row.get('classification_status','').startswith('rejected_'):
                continue
            member=row.get('archive_member','')
            classified=classify_report(row.get('title',''),'https://archive-member.invalid/'+member if member else row['source_url'])
            if ((classified['fiscal_year'] and classified['fiscal_year']!=str(row['fiscal_year']))
                    or 'year_conflict' in classified['classification_reason']):
                row['classification_status']='year_conflict_content_review_required'
            elif (classified['fiscal_year']==str(row['fiscal_year'])
                    and row.get('classification_status')=='year_conflict_content_review_required'):
                row['classification_status']='candidate_content_review_required'
        atomic_csv(pd.DataFrame(self.candidates,columns=MANIFEST_FIELDS+EXTRA_FIELDS),self.out/'report_candidates.csv')
        atomic_csv(pd.DataFrame(self.metadata,columns=METADATA_FIELDS+EXTRA_FIELDS),self.out/'document_metadata.csv')
        atomic_csv(pd.DataFrame(self.events,columns=['ticker','stage','status','reason','recorded_at']),self.out/'source_attempts.csv')
        if self.client.ledger:
            path=self.out/'request_ledger.json'
            previous=json.loads(path.read_text(encoding='utf-8')) if path.exists() else []
            atomic_json(previous+self.client.ledger,path);self.client.ledger.clear()

    def summary(self):
        self.save()
        cohort=read_table(self.out/'collection_cohort.csv');md=read_table(self.out/'document_metadata.csv')
        ok=md[md.download_status.isin(['downloaded','cached'])]
        countable=ok[~ok.classification_status.str.contains('year_conflict',na=False)]
        countable=countable[pd.to_numeric(countable.page_count,errors='coerce').ge(5)]
        cells=[]
        for t in cohort.ticker:
            for kind,years in [('annual',[2023,2024]),('financial',[2023,2024,2025])]:
                for year in years:
                    rows=countable[(countable.ticker==t)&countable.fiscal_year.eq(str(year))]
                    rows=rows[rows.document_type.eq('annual') if kind=='annual' else rows.document_type.isin(['audited_financial','financial_unconfirmed'])]
                    cells.append(dict(ticker=t,document_family=kind,fiscal_year=year,downloaded_versions=len(rows),
                        status='downloaded_content_review_required' if len(rows) else 'missing',
                        document_ids=';'.join(rows.document_id),content_verified=False))
        coverage=pd.DataFrame(cells);atomic_csv(coverage,self.out/'coverage_matrix.csv')
        atomic_csv(coverage[coverage.status.eq('missing')],self.out/'missing_reports.csv')
        status=dict(generated_at=utc_now(),cohort_companies=len(cohort),companies_with_pdfs=ok.ticker.nunique(),
            pdf_versions=len(ok),unique_pdf_files=ok.file_hash.nunique(),pages=int(pd.to_numeric(ok.page_count).sum()),
            requested_core_cells=len(coverage),downloaded_core_cells=int((coverage.downloaded_versions>0).sum()),
            missing_core_cells=int((coverage.downloaded_versions==0).sum()),content_review_complete=False,
            validated_research_sample=False,pilot_complete=False)
        atomic_json(status,self.out/'collection_status.json');self.save();return status

    def write_collection_report(self):
        status=self.summary()
        cohort=read_table(self.out/'collection_cohort.csv')
        metadata=read_table(self.out/'document_metadata.csv')
        docs=metadata[metadata.download_status.isin(['downloaded','cached']) &
            ~metadata.classification_status.str.contains('year_conflict',na=False) &
            pd.to_numeric(metadata.page_count,errors='coerce').ge(5)]
        rows=[]
        for company in cohort.to_dict('records'):
            cells=[company['ticker'],company['exchange']]
            for family,year in [('annual',2023),('annual',2024),('financial',2023),('financial',2024),('financial',2025)]:
                subset=docs[(docs.ticker==company['ticker'])&docs.fiscal_year.eq(str(year))]
                subset=subset[subset.document_type.eq('annual') if family=='annual' else subset.document_type.isin(['audited_financial','financial_unconfirmed'])]
                if subset.empty:cells.append('Thiếu')
                else:
                    records=subset.to_dict('records')
                    record=min(records,key=lambda r:({'consolidated':0,'unknown':1,'standalone':2}.get(r['report_scope'],3),r['document_id']))
                    cells.append(f"[PDF ({record['page_count']} tr.)](../../{record['local_path']})")
            rows.append('| '+' | '.join(cells)+' |')
        lines=['# Kết quả thu thập tài liệu thật',f"Cập nhật: {status['generated_at']}.",
            f"Đã có PDF cho **{status['companies_with_pdfs']}/{status['cohort_companies']} doanh nghiệp**. "
            f"Có {status['unique_pdf_files']} tệp khác nhau ({status['pdf_versions']} bản metadata), tổng {status['pages']} trang theo metadata. "
            f"Tài liệu ứng viên từ 5 trang, không có mâu thuẫn năm đã phát hiện, phủ **{status['downloaded_core_cells']}/{status['requested_core_cells']} ô** cần thu thập.",
            'Lô thu thập gồm 20 HOSE và 10 HNX, có DDG hủy niêm yết. Danh sách được khóa trước khi dò báo cáo; không chọn lại theo FD tương lai hoặc chất lượng ESG. '
            'Đây là lô thu thập tạm thời, chưa phải mẫu nghiên cứu đã xác minh hoặc đã hợp lệ OOS.',
            'Mỗi ô dưới đây mở trực tiếp một PDF thật trong workspace. Nếu có nhiều phiên bản, bảng ưu tiên nhãn hợp nhất rồi unknown, sau đó riêng lẻ; '
            'đây là cách hiển thị, chưa quyết định phiên bản dùng phân tích. Toàn bộ URL, phiên bản, scope ứng viên, lỗi và SHA-256 được giữ trong '
            '[metadata](document_metadata.csv). Công văn ngắn chỉ chứa link được giữ trong inventory nhưng không tính là báo cáo đầy đủ.',
            '| Mã | Sàn | BCTN 2023 | BCTN 2024 | BCTC 2023 | BCTC 2024 | BCTC 2025 |',
            '| --- | --- | --- | --- | --- | --- | --- |',*rows,
            '[Ma trận 150 ô](coverage_matrix.csv) · [Ô còn thiếu](missing_reports.csv) · [Danh sách và biến nền](collection_cohort.csv) · '
            '[Nguồn và hướng dẫn chạy lại](../../docs/real_collection_guide.md).',
            'Các nhãn BCTC/BCTN và năm trong bảng là kết quả dò nguồn, chưa phải xác nhận toàn bộ nội dung. '
            'Chưa tự duyệt số liệu tài chính, chấm ESGDQ hoặc chốt nhãn FD. Cần đối chiếu đúng doanh nghiệp, kỳ tài chính, phạm vi hợp nhất và kiểm toán; '
            'chốt ngày công bố/ngày dự báo, nguồn lịch sử và thang ESGDQ. Đặc biệt kiểm tra niên độ khác năm dương lịch của CMG, SFC và TIX.']
        extraction=self.out/'extraction_status.json'
        if extraction.exists():
            data=json.loads(extraction.read_text(encoding='utf-8'))
            lines += [f"Trích xuất gần nhất: {data['pdf_versions_processed']} bản metadata; {data['text_pages']} trang có text, "
                f"{data['ocr_required_pages']} trang ít text/cần kiểm tra OCR; {data['financial_candidates']} dòng tài chính ứng viên và "
                f"{data['esg_evidence_candidates']} đoạn bằng chứng ESG. Đã xuất {data['secondary_firm_years']} dòng doanh nghiệp–năm "
                'từ dữ liệu tài chính thứ cấp, kèm ICR/FD ứng viên chưa được duyệt. Xem [trạng thái PDF](pdf_extraction_status.csv), '
                '[ứng viên tài chính](financial_candidates.csv), [bằng chứng ESG](esg_evidence.csv) và [panel thứ cấp](secondary_financial_panel.csv).']
        (self.out/'collection_report.md').write_text('\n\n'.join(lines[:5])+'\n\n'+'\n'.join(lines[5:37])+'\n\n'+'\n\n'.join(lines[37:])+'\n',encoding='utf-8')
        return status

    def extract(self, tickers=None, use_ocr=False):
        """Run real PDF extraction into staging; no values/scores are auto-approved."""
        from .pdf_processor import process_pdf
        from .financial_extractor import extract_candidates,CANDIDATE_FIELDS
        from .esg_extractor import extract_evidence,EVIDENCE_FIELDS
        variables=load_config(self.root,'financial_variables')['variables']
        rubric=load_config(self.root,'esgdq_rubric')
        cfg=load_config(self.root,'project').copy();cfg.update(extract_tables=False,ocr_enabled=False)
        md = pd.DataFrame(self.metadata, columns=METADATA_FIELDS + EXTRA_FIELDS, dtype=object).fillna('')
        ok = md[md.download_status.isin(['downloaded', 'cached'])]
        selected = sorted(set(tickers or []))
        if any(not re.fullmatch(r'[A-Z0-9]+', ticker) for ticker in selected):
            raise ValueError('invalid_collection_ticker')
        if selected:
            ok = ok[ok.ticker.isin(selected)]
        output = self.out / 'by_tickers' / '-'.join(selected) if selected else self.out

        corpus_status, corpus = 'disabled', {}
        if use_ocr:
            from .ocr_batch import load_candidate_corpus
            corpus_status, corpus = load_candidate_corpus(self.root, set(ok.file_hash))
        facts=[];financial=[];esg=[]
        cache=self.root/'data/interim/collection_pdf_text'
        for doc in ok.to_dict('records'):
            path=self.root/doc['local_path']
            if file_hash(path)!=doc['file_hash']:raise ValueError('collection_pdf_integrity_error')
            data=process_pdf(path,cache,cfg)
            pages = data['pages']
            text_pages = sum(page['status'] == 'text' for page in pages)
            ocr_pages = corpus.get(doc['file_hash'], {})
            flagged_pages = sum(page['status'] not in {'native_text_unreviewed', 'ocr_text_candidate'}
                                for number, page in ocr_pages.items() if 1 <= number <= len(pages))
            pages = [
                dict(page, text=ocr_pages[page['page']]['text'], method='tesseract_batch',
                     status='ocr_success', tables=[])
                if page['status'] != 'text'
                and ocr_pages.get(page['page'], {}).get('status') == 'ocr_text_candidate'
                else page
                for page in pages
            ]
            ocr_used = sum(page['method'] == 'tesseract_batch' for page in pages)
            head = '\n'.join(page['text'] for page in pages[:15])
            normal = fold(head)
            facts.append(dict(document_id=doc['document_id'],ticker=doc['ticker'],fiscal_year=doc['fiscal_year'],
                document_type=doc['document_type'],file_hash=doc['file_hash'],page_count=len(pages),text_pages=text_pages,
                ocr_used_pages=ocr_used, ocr_flagged_pages=flagged_pages,
                ocr_required_pages=len(pages)-text_pages-ocr_used,
                fully_readable=all(page['status'] in {'text', 'ocr_success'} for page in pages),
                audit_text_found=any(t in normal for t in ['bao cao kiem toan doc lap','independent auditor']),
                consolidated_text_found=any(t in normal for t in ['bao cao tai chinh hop nhat','consolidated financial']),
                year_text_found=str(doc['fiscal_year']) in head,
                cache_hit=data['cache_hit'],processing_seconds=data['processing_seconds'],
                status='content_review_required',local_path=doc['local_path']))
            year_unresolved='year_conflict' in doc.get('classification_status','')
            if not year_unresolved and doc['document_type'] in ['audited_financial','financial_unconfirmed','annual']:
                financial.append(extract_candidates(doc,pages,variables))
            if not year_unresolved and doc['document_type'] in ['annual','sustainability']:
                esg.append(extract_evidence(doc,pages,rubric))
            print('extract',doc['ticker'],doc['fiscal_year'],doc['document_type'],f'{text_pages} native + {ocr_used} OCR / {len(pages)} pages',flush=True)
        fact_fields = ['document_id', 'ticker', 'fiscal_year', 'document_type', 'file_hash',
                       'page_count', 'text_pages', 'ocr_used_pages', 'ocr_flagged_pages',
                       'ocr_required_pages', 'fully_readable', 'audit_text_found',
                       'consolidated_text_found', 'year_text_found', 'cache_hit',
                       'processing_seconds', 'status', 'local_path']
        atomic_csv(pd.DataFrame(facts, columns=fact_fields), output / 'pdf_extraction_status.csv')
        atomic_csv(pd.concat(financial,ignore_index=True).drop_duplicates('candidate_id') if financial else pd.DataFrame(columns=CANDIDATE_FIELDS),output/'financial_candidates.csv')
        atomic_csv(pd.concat(esg,ignore_index=True).drop_duplicates('evidence_id') if esg else pd.DataFrame(columns=EVIDENCE_FIELDS),output/'esg_evidence.csv')
        secondary_status, panel = self.secondary_panel(selected)
        atomic_csv(panel, output / 'secondary_financial_panel.csv')
        summary=dict(generated_at=utc_now(), tickers=selected, output_dir=str(output),
            pdf_versions_processed=len(facts), ocr_corpus_status=corpus_status,
            ocr_used_pages=sum(r['ocr_used_pages'] for r in facts),
            ocr_flagged_pages=sum(r['ocr_flagged_pages'] for r in facts),
            secondary_financial_status=secondary_status,
            unique_pdf_files=ok.file_hash.nunique(),pages=sum(r['page_count'] for r in facts),
            text_pages=sum(r['text_pages'] for r in facts),ocr_required_pages=sum(r['ocr_required_pages'] for r in facts),
            financial_candidates=sum(len(f) for f in financial),esg_evidence_candidates=sum(len(f) for f in esg),
            secondary_firm_years=len(panel),approved_financial_values=0,approved_esgdq_scores=0)
        atomic_json(summary,output/'extraction_status.json')
        return summary

    def secondary_panel(self, tickers):
        # Keep source signs and leave missing inputs undefined.
        fields = ['ticker', 'year', 'exchange', 'assets_source_value', 'pbt_source_value',
                  'interest_signed_source_value', 'interest_magnitude_candidate',
                  'ebit_candidate', 'icr_candidate', 'fd_candidate', 'status', 'dataset_revision']
        empty = pd.DataFrame(columns=fields)
        path = self.out / 'secondary_financial_observations.csv'
        if not path.is_file():
            return 'missing_source', empty
        try:
            source = read_table(path)
        except pd.errors.EmptyDataError:
            return 'empty_source', empty
        required = ['ticker', 'year', 'exchange', 'item_code', 'value']
        missing = sorted(set(required) - set(source.columns))
        if missing:
            return 'invalid_source_missing_columns:' + ','.join(missing), empty
        if source.empty:
            return 'empty_source', empty
        if not tickers:
            cohort = read_table(self.out / 'collection_cohort.csv', ['ticker'])
            if 'ticker' not in cohort or cohort.empty:
                return 'missing_or_invalid_cohort', empty
            tickers = cohort['ticker']
        codes = ['bs_tong_tai_san', 'is_lai_lo_rong_truoc_thue', 'is_trong_do_chi_phi_lai_vay']
        data = source[source['ticker'].isin(tickers) & source['item_code'].isin(codes)].copy()
        if data.empty:
            return 'no_matching_observations', empty
        keys = ['ticker', 'year', 'exchange', 'item_code']
        if data.duplicated(keys).any():
            return 'ambiguous_source_duplicate_keys', empty
        try:
            data['value'] = pd.to_numeric(data['value'], errors='raise')
        except ValueError:
            return 'invalid_source_value', empty
        panel=data.pivot(index=['ticker','year','exchange'],columns='item_code',values='value').reset_index()
        panel=panel.rename(columns={codes[0]:'assets_source_value',codes[1]:'pbt_source_value',codes[2]:'interest_signed_source_value'})
        panel = panel.reindex(columns=fields[:6])
        interest=-panel.interest_signed_source_value.where(panel.interest_signed_source_value<0)
        panel['interest_magnitude_candidate']=interest
        panel['ebit_candidate']=panel.pbt_source_value+interest
        panel['icr_candidate']=panel.ebit_candidate/interest
        panel['fd_candidate']=panel.icr_candidate.map(lambda x:pd.NA if pd.isna(x) else int(x<1))
        panel['status']='secondary_only_unit_scope_dates_and_PDF_reconciliation_pending'
        panel['dataset_revision']='v1.0.0'
        status = 'partial_source' if panel[fields[3:6]].isna().any().any() else 'candidate_only'
        panel['status'] = panel['status'].where(panel[fields[3:6]].notna().all(axis=1),
                                                'missing_secondary_inputs')
        return status, panel
