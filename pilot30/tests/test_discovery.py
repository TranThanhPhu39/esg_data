"""Synthetic HTML/JSON/network fixtures only; never read research observations."""
import hashlib
import json
import shutil
from pathlib import Path

import pandas as pd
import pytest
import requests

from pilot30.cli import Pipeline, main
from pilot30.common import atomic_csv, file_hash, load_config
from pilot30.company_discovery import COMPANY_FIELDS, discover_companies, parse_company_html, parse_company_json
from pilot30.discovery import Discovery, DISCOVERY_REVIEW_FIELDS, promote_reviewed, report_draft
from pilot30.discovery_http import DiscoveryClient, Page, normalize_url
from pilot30.report_discovery import REPORT_FIELDS, classify_report, crawl_reports, extract_report_links, consolidate_reports


def page(body, url="https://exchange.invalid/list", content_type="text/html"):
    body = body.encode() if isinstance(body, str) else body
    return Page(url, body, content_type, hashlib.sha256(body).hexdigest(), "2026-10-21T00:00:00+00:00")


def source():
    return dict(id="synthetic_exchange", exchange="HNX", listing_status="delisted", allowed_hosts=["exchange.invalid"],
                url="https://exchange.invalid/list", adapter="html_table")


def configs():
    config = load_config(Path(__file__).parents[1], "discovery")
    network = dict(user_agent="Synthetic-Test", retries=0, backoff_seconds=0, min_interval_seconds=0, timeout_seconds=2)
    return network, config


class Response:
    def __init__(self, body=b"", status=200, headers=None):
        self.body = body.encode() if isinstance(body, str) else body
        self.status_code, self.headers = status, headers or {"Content-Type": "text/html"}
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    def iter_content(self, chunk_size):
        for i in range(0, len(self.body), chunk_size):
            yield self.body[i:i+chunk_size]


class Session:
    def __init__(self, routes):
        self.routes, self.calls, self.headers = routes, [], {}
    def mount(self, *args):
        pass
    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        result = self.routes[url]
        if isinstance(result, Exception):
            raise result
        return result


def client(tmp_path, routes, **kwargs):
    network, config = configs()
    return DiscoveryClient(tmp_path, network, config, session=Session(routes), **kwargs)


def test_hnx_table_dates_are_not_silently_listing_or_delisting_dates():
    html = """<table><tr><th>STT</th><th>Mã CK</th><th>Tên tổ chức phát hành</th><th>Ngày GD đầu tiên</th><th>Ngày GD cuối cùng</th></tr>
      <tr><td>1</td><td><a href='/profile/SYN'>SYN</a></td><td>Synthetic Corporation</td><td>02/03/2010</td><td>04/05/2024</td></tr></table>
      <a rel='next' href='?page=2'>Next</a><p>Tổng số 20 bản ghi</p>"""
    rows, links, total = parse_company_html(page(html), source())
    assert rows[0]["first_trading_date"] == "2010-03-02"
    assert rows[0]["last_trading_date"] == "2024-05-04"
    assert rows[0]["listing_date"] == rows[0]["delisting_date"] == ""
    assert rows[0]["profile_url"] == "https://exchange.invalid/profile/SYN"
    assert total == 20 and links == ["https://exchange.invalid/list?page=2"]


def test_identity_dropdown_preserves_missing_metadata_and_financial_hint():
    html = "<select><option>SYN - Synthetic Bank</option><option>1234567 - Not a stock</option></select>"
    rows, _, _ = parse_company_html(page(html), dict(source(), listing_status="listed_current"))
    assert len(rows) == 1 and rows[0]["parser"] == "identity_dropdown"
    assert rows[0]["industry_raw"] == ""
    assert rows[0]["financial_sector_hint"] == "financial"


def test_json_records_pagination_and_sentinel_dates():
    config = dict(source(), adapter="json_records", records_path="data.list", total_path="data.total", columns={
        "ticker":"code", "company_name":"name", "website_url":"web", "listing_date":"listed"},
        pagination=dict(page_param="pageIndex", size_param="pageSize"), date_formats=dict(listing_date="unix_seconds"))
    body = dict(data=dict(list=[dict(code="SYN",name="Synthetic",web="www.issuer.invalid",listed=-62135596800)], total=3))
    rows, links, total = parse_company_json(page(json.dumps(body), "https://exchange.invalid/api?pageIndex=1&pageSize=1"), config)
    assert rows[0]["listing_date"] == ""
    assert rows[0]["website_url"] == "https://www.issuer.invalid/"
    assert total == 3 and "pageIndex=2" in links[0]
    body["data"]["list"][0]["listed"] = 1704067200
    rows, _, _ = parse_company_json(page(json.dumps(body)), config)
    assert rows[0]["listing_date"] == "2024-01-01"


def test_directory_partial_is_never_complete_historical_frame(tmp_path):
    fake = client(tmp_path, {"https://exchange.invalid/robots.txt": Response(status=404),
                            "https://exchange.invalid/list": Response("<select><option>SYN - Synthetic Corporation</option></select>")})
    _, config = configs()
    config["company_sources"] = [dict(source(), listing_status="listed_current")]
    rows, statuses = discover_companies(fake, config)
    assert len(rows) == 1
    assert statuses.iloc[0].status == "partial"
    assert not statuses.iloc[0].pagination_complete
    assert not statuses.iloc[0].historical_frame_complete


@pytest.mark.parametrize("url", ["http://issuer.invalid/a", "javascript:alert(1)", "file:///test.pdf", "https://localhost/test", "https://127.0.0.1/test", "https://user:password@issuer.invalid/"])
def test_only_public_https_urls(url):
    with pytest.raises(ValueError):
        normalize_url(url)


def test_fetch_cache_offline_and_immutable_snapshot(tmp_path):
    url = "https://issuer.invalid/ir"
    network = {"https://issuer.invalid/robots.txt": Response(status=404), url: Response("Synthetic issuer HTML")}
    first = client(tmp_path, network)
    fetched = first.fetch(url, ["issuer.invalid"])
    assert fetched and len(first.session.calls) == 2
    second = client(tmp_path, {}, offline=True)
    cached = second.fetch(url, ["issuer.invalid"])
    assert cached.body == fetched.body and cached.cache_hit and not second.session.calls
    assert list(first.cache.glob("*.body"))
    assert all(kwargs["allow_redirects"] is False for _,kwargs in first.session.calls)
    assert all("verify" not in kwargs or kwargs["verify"] is not False for _,kwargs in first.session.calls)


@pytest.mark.parametrize("robot,expected", [(Response("User-agent: *\nDisallow: /"),"robots_disallowed"),
    (Response(status=503),"robots_unavailable_http_503"), (requests.exceptions.SSLError("synthetic TLS failure"),"TLS failure")])
def test_robots_and_tls_fail_closed(tmp_path, robot, expected):
    fake = client(tmp_path, {"https://issuer.invalid/robots.txt":robot})
    assert fake.fetch("https://issuer.invalid/ir", ["issuer.invalid"]) is None
    assert expected in fake.ledger[-1]["reason"]
    assert len(fake.session.calls) == 1


def test_redirect_does_not_escape_allowed_hosts(tmp_path):
    fake = client(tmp_path, {"https://issuer.invalid/robots.txt":Response(status=404),
        "https://issuer.invalid/ir":Response(status=302,headers={"Location":"https://other.invalid/"})})
    assert fake.fetch("https://issuer.invalid/ir", ["issuer.invalid"]) is None
    assert fake.ledger[-1]["reason"] == "redirect_outside_crawl_boundary"
    assert len(fake.session.calls) == 2


def test_size_and_request_limits(tmp_path):
    fake = client(tmp_path, {"https://issuer.invalid/robots.txt":Response(status=404), "https://issuer.invalid/ir":Response("12345")})
    fake.config["max_html_bytes"] = 3
    assert fake.fetch("https://issuer.invalid/ir", ["issuer.invalid"]) is None
    assert fake.ledger[-1]["reason"] == "response_too_large"
    fake.config["max_requests"] = 0
    assert fake.fetch("https://issuer.invalid/other", ["issuer.invalid"]) is None
    assert fake.ledger[-1]["reason"] == "request_budget_exhausted"


@pytest.mark.parametrize("title,url,kind,year", [
    ("Báo cáo thường niên năm 2024", "https://issuer.invalid/uploads/2025/annual-2024.pdf", "annual", "2024"),
    ("BCTC kiểm toán hợp nhất năm 2024", "https://issuer.invalid/a.pdf", "audited_financial", "2024"),
    ("BCTC quý IV 2024", "https://issuer.invalid/a.pdf", "interim_financial", "2024"),
    ("BCTC bán niên 2024 đã kiểm toán", "https://issuer.invalid/a.pdf", "interim_financial", "2024"),
    ("Báo cáo tài chính riêng quý năm 2025", "https://issuer.invalid/a.pdf", "interim_financial", "2025"),
    ("Báo cáo tài chính năm 2024", "https://issuer.invalid/a.pdf", "financial_unconfirmed", "2024"),
    ("Báo cáo phát triển bền vững 2024", "https://issuer.invalid/a.pdf", "sustainability", "2024"),
    ("Annual report", "https://issuer.invalid/uploads/2025/20250324_random.pdf", "annual", ""),
    ("Annual report 2023-2024", "https://issuer.invalid/a.pdf", "annual", ""),
    ("Annual report 2024", "https://issuer.invalid/annual-2023.pdf", "annual", ""),
    ("Báo cáo thường niên 2024 (16/4/2025)", "https://issuer.invalid/2025-04-16-Annual.pdf", "annual", "2024"),
    ("2023 Annual Report 20/04/2024 Xem", "https://issuer.invalid/annual-2023.pdf", "annual", "2023"),
    ("Annual report (16/4/2025)", "https://issuer.invalid/2025-04-16-Annual.pdf", "annual", ""),
    ("Annual report 2024", "https://issuer.invalid/cc4c2045-041e-4abb-8304-1383d2ef0c9c.pdf", "annual", "2024"),
    ("Annual report", "https://issuer.invalid/cc4c2045041e4abb83041383d2ef0c9c.pdf", "annual", "")])
def test_classification_and_no_publication_year_as_fiscal_year(title,url,kind,year):
    classified = classify_report(title,url)
    assert classified["document_type"] == kind and classified["fiscal_year"] == year


def test_article_context_embedded_pdf_and_real_date_evidence():
    html = """<article><h1>Annual report 2024</h1><time datetime='2025-03-20T10:00:00+07:00'>20/3/2025</time>
      <iframe src='https://viewer.invalid/view?url=https%3A%2F%2Fissuer.invalid%2Freport-2024.pdf'></iframe></article>"""
    records, _ = extract_report_links(page(html, "https://issuer.invalid/news"), "SYN", desired_years={2024})
    assert len(records) == 1 and records[0]["source_url"] == "https://issuer.invalid/report-2024.pdf"
    assert records[0]["publication_date"] == "2025-03-20"
    assert records[0]["fiscal_year"] == "2024"
    assert records[0]["verification_status"] == "candidate"
    draft = report_draft(pd.DataFrame(records,columns=REPORT_FIELDS))
    assert not draft.iloc[0].publication_date_verified and not draft.iloc[0].source_verified
    assert not draft.iloc[0].selected_for_analysis


def test_html_base_href_resolves_issuer_pdf_at_the_correct_root():
    html = '<base href="https://issuer.invalid/"><a href="upload/BCTN_2023.pdf">Báo cáo thường niên 2023</a>'
    records, _ = extract_report_links(page(html,"https://issuer.invalid/vi/quan-he-co-dong"),"SYN")
    assert records[0]['source_url']=='https://issuer.invalid/upload/BCTN_2023.pdf'


def test_ambiguous_anchor_does_not_inherit_another_archive_article():
    html = "<article><h2>Annual report 2023</h2></article><article><h2>Annual report 2024</h2><a href='/annual-2024.pdf'>Download</a></article>"
    records, _ = extract_report_links(page(html), "SYN")
    assert records[0]["fiscal_year"] == "2024"
    assert records[0]["publication_date"] == ""


def test_crawler_discovers_detail_and_deduplicates_without_leaving_issuer(tmp_path):
    routes = {"https://issuer.invalid/robots.txt":Response(status=404),
        "https://issuer.invalid/ir":Response("<a href='/annual-report-2024'>Annual report</a><a href='https://other.invalid/annual-report-2024'>Other</a>"),
        "https://issuer.invalid/annual-report-2024":Response("<h1>Annual report 2024</h1><a href='/annual-2024.pdf'>Download</a><a href='/annual-2024.pdf'>Download</a>")}
    fake = client(tmp_path, routes)
    _, config = configs()
    companies = pd.DataFrame([dict(ticker="SYN",company_name="Synthetic",website_url="https://issuer.invalid/ir",profile_url="")])
    reports,crawls = crawl_reports(fake,companies,pd.DataFrame(),config,[2024])
    assert len(reports) == 1 and crawls.iloc[0].pages_visited == 2
    assert not any("other.invalid" in url for url,_ in fake.session.calls)


def isolated_pipeline(tmp_path):
    root=tmp_path/"synthetic_project"
    shutil.copytree(Path(__file__).parents[1]/"configs",root/"configs")
    pipeline=Pipeline(root,offline=True)
    pipeline.initialize()
    return pipeline


def test_discovery_never_modifies_research_inputs_and_promotes_only_reviewed(tmp_path):
    pipeline=isolated_pipeline(tmp_path)
    before={name:file_hash(pipeline.external(name)) for name in ["sample_frame","frame_provenance","report_manifest"]}
    workflow=Discovery(pipeline)
    workflow.companies(source_ids=["hose_directory"],max_pages=1)
    assert before == {name:file_hash(pipeline.external(name)) for name in before}
    html="<h1>Annual report 2024</h1><a href='/annual-2024.pdf'>Download</a>"
    records,_=extract_report_links(page(html,"https://issuer.invalid/article"),"SYN")
    workflow.save("report_candidates",pd.DataFrame(records,columns=REPORT_FIELDS))
    assert promote_reviewed(pipeline)["report_manifest"] == 0
    review=dict.fromkeys(DISCOVERY_REVIEW_FIELDS,"")
    review.update(candidate_type="report",candidate_id=records[0]["candidate_id"],status="approved",reviewer="Synthetic Reviewer",reviewed_at="2026-10-21",
        confirmed_fields="ticker;document_type;fiscal_year;source_url;access_terms_reviewed")
    atomic_csv(pd.DataFrame([review]),pipeline.external("discovery_reviews"))
    result=promote_reviewed(pipeline)
    assert result["report_manifest"] == 1
    manifest=pipeline.inputs("report_manifest")
    assert manifest.iloc[0].source_verified == "True"
    assert manifest.iloc[0].selected_for_analysis == "False"
    digest=file_hash(pipeline.external("report_manifest"))
    assert promote_reviewed(pipeline)["report_manifest"] == 0
    assert file_hash(pipeline.external("report_manifest")) == digest


def test_stale_review_fails_without_partial_input_changes(tmp_path):
    pipeline=isolated_pipeline(tmp_path)
    workflow=Discovery(pipeline)
    workflow.save("report_candidates",pd.DataFrame(columns=REPORT_FIELDS))
    review=dict.fromkeys(DISCOVERY_REVIEW_FIELDS,"")
    review.update(candidate_type="report",candidate_id="stale",status="approved",reviewer="Synthetic",reviewed_at="2026-10-21")
    atomic_csv(pd.DataFrame([review]),pipeline.external("discovery_reviews"))
    before=file_hash(pipeline.external("report_manifest"))
    with pytest.raises(ValueError,match="Stale"):
        promote_reviewed(pipeline)
    assert file_hash(pipeline.external("report_manifest")) == before


def test_sitemap_leads_to_report_article(tmp_path):
    routes={"https://issuer.invalid/robots.txt":Response("User-agent: *\nAllow: /\nSitemap: https://issuer.invalid/sitemap.xml"),
        "https://issuer.invalid/":Response("<h1>Synthetic issuer</h1>"),
        "https://issuer.invalid/sitemap.xml":Response("<?xml version='1.0'?><urlset><url><loc>https://issuer.invalid/annual-report-2024</loc></url></urlset>",headers={"Content-Type":"application/xml"}),
        "https://issuer.invalid/annual-report-2024":Response("<h1>Annual report 2024</h1><a href='/annual-2024.pdf'>Download</a>")}
    fake=client(tmp_path,routes)
    _,config=configs()
    companies=pd.DataFrame([dict(ticker="SYN",company_name="Synthetic",website_url="https://issuer.invalid/",profile_url="")])
    reports,crawls=crawl_reports(fake,companies,pd.DataFrame(),config,[2024])
    assert len(reports)==1 and reports.iloc[0].fiscal_year=="2024"
    assert crawls.iloc[0].pages_visited==3


def test_company_promotion_cannot_attest_financial_values_from_directory(tmp_path):
    pipeline=isolated_pipeline(tmp_path)
    workflow=Discovery(pipeline)
    rows,_,_=parse_company_html(page("<select><option>SYN - Synthetic Corporation</option></select>"),dict(source(),listing_status="listed_current"))
    workflow.save("company_candidates",pd.DataFrame(rows,columns=COMPANY_FIELDS))
    review=dict.fromkeys(DISCOVERY_REVIEW_FIELDS,"")
    review.update(candidate_type="company",candidate_id=rows[0]["candidate_id"],status="approved",reviewer="Synthetic",reviewed_at="2026-10-21",
        confirmed_fields="ticker;company_name;exchange;total_assets",overrides_json=json.dumps(dict(total_assets=1000)))
    atomic_csv(pd.DataFrame([review]),pipeline.external("discovery_reviews"))
    before=file_hash(pipeline.external("sample_frame"))
    with pytest.raises(ValueError,match="financial sources"):
        promote_reviewed(pipeline)
    assert file_hash(pipeline.external("sample_frame"))==before


def test_discover_cli_invalid_budget_and_dry_run_no_mutations(tmp_path):
    pipeline=isolated_pipeline(tmp_path)
    before={str(p):file_hash(p) for p in pipeline.root.rglob('*') if p.is_file()}
    assert main(["--project",str(pipeline.root),"run","--discover","--dry-run"])==0
    assert before=={str(p):file_hash(p) for p in pipeline.root.rglob('*') if p.is_file()}
    assert main(["--project",str(pipeline.root),"discover-companies","--max-pages","0"])==1


def test_same_pdf_conflicting_contexts_is_one_flagged_candidate():
    first,_=extract_report_links(page("<h1>BCTC hợp nhất năm 2024</h1><a href='/BCTC-2024.pdf'>Download</a>","https://issuer.invalid/annual-2024"),"SYN")
    second,_=extract_report_links(page("<h1>BCTC riêng quý năm 2024</h1><a href='/BCTC-2024.pdf'>Download</a>","https://issuer.invalid/quarterly-2024"),"SYN")
    result=consolidate_reports(first+second)
    assert len(result)==1
    assert result[0]["document_type"]=="ambiguous"
    assert result[0]["report_scope"]=="unknown"
    assert "document_type" in result[0]["conflicts"]
    assert len(json.loads(result[0]["alternate_evidence"]))==2


def test_delisting_page_search_dropdown_is_not_delisting_evidence():
    html="""<select><option>CUR - Synthetic current issuer</option></select>
      <table><tr><th>Mã CK</th><th>Tên tổ chức phát hành</th><th>Ngày GD cuối cùng</th></tr>
      <tr><td>DEL</td><td>Synthetic delisted issuer</td><td>02/03/2024</td></tr></table>"""
    rows,_,_=parse_company_html(page(html),source())
    assert [r["ticker"] for r in rows]==["DEL"]
    assert rows[0]["listing_status"]=="delisted"


def test_dropdown_total_match_is_not_complete_table_pagination(tmp_path):
    html="""<select><option>CUR - Synthetic current issuer</option><option>OTH - Synthetic other issuer</option></select>
      <table><tr><th>Mã CK</th><th>Tên tổ chức phát hành</th></tr>
      <tr><td>CUR</td><td>Synthetic current issuer</td></tr></table><p>Tổng số 2 bản ghi</p>"""
    fake=client(tmp_path,{"https://exchange.invalid/robots.txt":Response(status=404),"https://exchange.invalid/list":Response(html)})
    _,config=configs()
    config["company_sources"]=[dict(source(),listing_status="listed_current")]
    rows,status=discover_companies(fake,config)
    assert len(rows)==2
    assert status.iloc[0].pagination_complete==False
    assert rows[rows.ticker=="OTH"].iloc[0].listing_status=="directory_identity_unconfirmed"


def test_old_dropdown_status_claims_are_quarantined_not_imported(tmp_path):
    pipeline=isolated_pipeline(tmp_path)
    workflow=Discovery(pipeline)
    rows,_,_=parse_company_html(page("<select><option>SYN - Synthetic current issuer</option></select>"),dict(source(),listing_status="listed_current"))
    legacy=rows[0].copy()
    legacy.update(candidate_id="synthetic_legacy_wrong_status",listing_status="delisted")
    workflow.folder.mkdir(parents=True,exist_ok=True)
    atomic_csv(pd.DataFrame([legacy],columns=COMPANY_FIELDS),workflow.folder/"company_candidates_history.csv")
    workflow.save("company_candidates",pd.DataFrame(rows,columns=COMPANY_FIELDS))
    history=pd.read_csv(workflow.folder/"company_candidates_history.csv")
    rejected=pd.read_csv(workflow.folder/"company_candidates_rejected_history.csv")
    assert "synthetic_legacy_wrong_status" not in set(history.candidate_id)
    assert rejected.iloc[0].rejection_reason=="search_dropdown_does_not_establish_listing_status"
