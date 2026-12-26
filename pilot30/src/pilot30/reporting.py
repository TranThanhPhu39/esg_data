from __future__ import annotations

from .common import read_table, utc_now, write_workbook


def markdown_table(frame):
    if frame.empty:
        return "Chưa có dữ liệu."
    def escape(v):
        return str(v).replace("|", "\\|").replace("\n", " ")
    columns = frame.columns.tolist()
    return "\n".join(["| " + " | ".join(columns) + " |", "| " + " | ".join(["---"]*len(columns)) + " |"] +
                     ["| " + " | ".join(escape(v) for v in row) + " |" for row in frame.astype(object).where(frame.notna(), "unknown").itertuples(index=False, name=None)])


def make_report(root, metrics, tables, metadata, temporal, missing_reports, queue):
    import pandas as pd
    root = __import__("pathlib").Path(root)
    status = "Đủ điều kiện dữ liệu theo kiểm tra kỹ thuật" if metrics["pilot_complete"] else "CHƯA HOÀN THÀNH PILOT THỰC TẾ"
    if metrics["valid_icr"] == 0:
        event_recommendation = "Chưa có ICR/FD hợp lệ để đánh giá tỷ lệ sự kiện hay mất cân bằng lớp. Cần hoàn tất dữ liệu và review trước quyết định mở rộng."
    elif metrics["fd_1"] == 0 or metrics["fd_0"] == 0:
        event_recommendation = "Nhãn hợp lệ hiện chỉ có một lớp, chưa thể đánh giá bài toán phân loại FD. Cân nhắc mở rộng khung mẫu/giai đoạn theo quy tắc chọn mẫu định trước."
    else:
        event_recommendation = "Mẫu có cả hai lớp FD, nhưng số lượng sự kiện trong pilot chưa chứng minh khả năng đánh giá mô hình. Cần xác định cỡ mẫu và thiết kế kiểm định theo thời gian trước mở rộng."
    sections = [
        "# Báo cáo pilot ESGDQ / Financial Distress",
        f"Trạng thái: **{status}**. Sinh lúc {utc_now()}. Chế độ dữ liệu: {metrics['data_mode']}.",
        "Một lần chạy thành công chỉ xác nhận phần mềm chạy được. Kiểm thử synthetic không phải bằng chứng nghiên cứu thực tế.",
        "## A. Đặc điểm mẫu",
        f"Đã chọn {metrics['selected_companies']}/{metrics['requested_companies']} doanh nghiệp. Khung mẫu lịch sử đã được xác nhận đầy đủ: {metrics['historical_frame_complete']}.",
        markdown_table(tables["sample_distribution"]),
        "Đối chiếu với ứng viên hợp lệ trong khung mẫu nhập (không suy rộng khi khung chưa đầy đủ):", markdown_table(tables["sampling_coverage"]),
        "## B. Khả năng thu thập dữ liệu",
        f"Tìm thấy {metrics['reports_found']} tài liệu; tải hoặc xác nhận cache {metrics['reports_downloaded']}; thu thập được cho {metrics['collected_companies']} doanh nghiệp. Nhu cầu báo cáo bắt buộc trong mẫu đã chọn: {metrics['expected_required_reports']}.",
        "URL không tìm được, robots/access restrictions và tài liệu thiếu được ghi ở manual_report_queue.csv. Không suy ra không công bố ESG từ việc không tải được tài liệu.",
        markdown_table(missing_reports),
        "## C. Kết quả trích xuất",
        f"PDF đã xử lý: {metrics['pdfs_processed']}; tỷ lệ text trực tiếp: {metrics['direct_text_rate']}; tỷ lệ cần OCR: {metrics['ocr_required_rate']}; tỷ lệ OCR hoàn tất: {metrics['ocr_success_rate']}.",
        f"Giá trị tài chính được chấp nhận: {metrics['financial_values_accepted']}/{metrics['financial_values_expected']}. ESG thiếu tài liệu: {metrics['esg_missing_documents']}; lỗi trích xuất: {metrics['esg_extraction_errors']}; không tìm thấy bằng chứng: {metrics['esg_no_evidence']}.",
        "Các số đếm ESG là số tiêu chí–doanh nghiệp–năm. Điểm ESGDQ mặc định là provisional, chỉ dùng minh họa; từ khóa không phải điểm chất lượng.",
        markdown_table(tables["financial_missingness"]), markdown_table(tables["missing_reasons"]),
        "## D. Kết quả ICR / FD",
        f"ICR hợp lệ: {metrics['valid_icr']}; FD=1: {metrics['fd_1']}; FD=0: {metrics['fd_0']}; chưa xác định: {metrics['fd_unknown']}. Tỷ lệ FD trên nhãn hợp lệ: {metrics['fd_rate']}. Tỷ trọng lớp thiểu số: {metrics['minority_class_share']}.",
        "ICR = EBIT / chi phí lãi vay; FD=1 khi ICR<1. Lãi vay bằng 0 không được tự gán nhãn. EBIT suy dẫn mặc định = PBT + chi phí lãi vay, cần giảng viên xác nhận cách đo.",
        markdown_table(tables["fd_groups"]),
        "## E. Kiểm tra thời gian công bố",
        f"Hợp lệ về thời gian: {metrics['temporal_valid']}; chưa biết: {metrics['temporal_unknown']}; nguy cơ leakage: {metrics['leakage_cases']}; quan sát đủ dữ liệu để phân tích: {metrics['analysis_ready_observations']}.",
        "Ngày dự báo phải nhập rõ. Dùng báo cáo 2024 công bố giữa 2025 để dự báo FD 2025 được ghi là within_year_forecast. Ngày công bố thiếu không bao giờ được xem là hợp lệ. Mặc định năm tài chính theo năm dương lịch, cần thay target_period_start/end nếu khác.",
        markdown_table(temporal),
        "## F. Khả năng mở rộng",
        markdown_table(tables["scaling"]),
        "Ước lượng tuyến tính từ thời gian PDF đo được, giữ nguyên cơ cấu tài liệu. Chưa đo thì để unknown. Chưa có thời gian reviewer nên chưa thể ước lượng tổng thời gian lao động; không cam kết các thời gian này.",
        "## G. Khuyến nghị phương pháp",
        event_recommendation,
        "Chưa nên chốt mở rộng khi khung mẫu lịch sử, truy vết nguồn và các mục review còn chưa hoàn tất. Đối chiếu phân bố mẫu ở mục A với toàn khung mẫu để xác định nhóm ngành/quy mô chưa đại diện; không thể suy luận đại diện khi khung mẫu chưa đầy đủ.",
        "Nếu FD hợp lệ ít hoặc không có đủ hai lớp, cần cân nhắc tăng số doanh nghiệp hoặc kéo dài giai đoạn nghiên cứu; không chọn lại theo FD tương lai. Tỷ lệ thiếu từng biến và missing_reasons ở mục C chỉ ra các biến cần cải thiện độ tin cậy.",
        "Cần xác nhận: thời điểm chọn mẫu; phân ngành và ngưỡng proxy; phân bổ tầng; công thức EBIT; lãi vay bằng 0; báo cáo điều chỉnh; lịch dự báo; bộ tiêu chí ESGDQ chính thức. Xem docs/methodology_decisions.md.",
        "30 doanh nghiệp là mẫu kiểm thử khả thi; không đủ cơ sở khẳng định hiệu quả dự báo chính thức của LightGBM. Chưa triển khai mô hình trong hệ thống này.",
    ]
    out = root / "outputs"
    out.mkdir(parents=True, exist_ok=True)
    discovery_dir = out / "discovery"
    if discovery_dir.exists():
        import json
        company_status = discovery_dir / "companies_status.json"
        report_status = discovery_dir / "reports_status.json"
        companies = json.loads(company_status.read_text(encoding="utf-8")) if company_status.exists() else {}
        reports = json.loads(report_status.read_text(encoding="utf-8")) if report_status.exists() else {}
        sections += ["## H. Tự động khám phá doanh nghiệp và URL báo cáo",
                     f"Danh mục tìm được: {companies.get('unique_tickers', 0)} mã ứng viên; số doanh nghiệp đã dò website trong lượt gần nhất: {reports.get('companies_attempted', 0)}; URL báo cáo ứng viên: {reports.get('report_candidates', 0)}; header PDF được xác nhận: {reports.get('pdf_headers_confirmed', 0)}.",
                     "Kết quả discovery được lưu riêng trong discovery/. Đây chưa phải mẫu 30 doanh nghiệp phi tài chính đã duyệt. Lỗi TLS/robots/phân trang được ghi ở company_sources.csv và các request ledger; không suy ra không có dữ liệu từ lỗi truy cập.",
                     "Chưa tự nhập kết quả crawl vào sample_frame/report_manifest hoặc tự xác minh năm/ngày công bố. Xem docs/discovery_guide.md để review/import; thống kê nghiên cứu A–G vẫn dựa trên đầu vào chính thức."]
        source_table = read_table(discovery_dir / "company_sources.csv")
        if len(source_table):
            columns = [c for c in ["source_id", "status", "pages_fetched", "candidate_rows", "pagination_complete", "reason"] if c in source_table]
            sections += [markdown_table(source_table[columns]),
                         "partial thể hiện còn thiếu chi tiết/phân trang; danh tính từ dropdown không phải bằng chứng trạng thái niêm yết. Bằng chứng khắc phục TLS nằm ở discovery/tls_diagnosis.json và discovery/tls_negative_checks.json nếu đã chạy chẩn đoán."]
    collection_dir = out / "collection"
    collection_status = collection_dir / "collection_status.json"
    if collection_status.exists():
        import json
        actual = json.loads(collection_status.read_text(encoding="utf-8"))
        note = (f"**Đã thu thập PDF thật cho {actual.get('companies_with_pdfs', 0)}/{actual.get('cohort_companies', 30)} doanh nghiệp trong lô thu thập tạm thời**, "
                f"gồm {actual.get('unique_pdf_files', 0)} tệp PDF khác nhau. "
                "Số 0 ở mẫu nghiên cứu bên dưới là số doanh nghiệp đã vượt đầy đủ bước xác minh phương pháp, không phải chưa tải dữ liệu. "
                "Xem [kết quả thu thập thật](collection/collection_report.md).")
        sections.insert(2, note)
        sections += ["## I. Thu thập dữ liệu thật từ nhiều nguồn",
                     f"Lô thu thập: {actual.get('cohort_companies', 0)} doanh nghiệp. Đã có PDF cho {actual.get('companies_with_pdfs', 0)} doanh nghiệp; "
                     f"{actual.get('pdf_versions', 0)} bản metadata / {actual.get('unique_pdf_files', 0)} tệp khác nhau, tổng {actual.get('pages', 0)} trang theo metadata.",
                     f"Có tài liệu ứng viên tải được cho {actual.get('downloaded_core_cells', 0)}/{actual.get('requested_core_cells', 150)} ô doanh nghiệp–loại tài liệu–năm. "
                     "Chỉ số này loại công văn ngắn dưới 5 trang và mâu thuẫn năm chưa giải quyết; vẫn cần đối chiếu nội dung, scope và kiểm toán. "
                     "Các ô gồm BCTN 2023/2024 và BCTC 2023–2025; không phải số quan sát đã đủ điều kiện nghiên cứu.",
                     "Nguồn thực tế: HOSE/HNX, bản sao công bố 24HMoney/CafeF, website doanh nghiệp và kho BCTN Zenodo; dữ liệu tài chính thứ cấp từ Hugging Face để đối chiếu. "
                     "Xem [hướng dẫn, phương pháp và nguồn](../docs/real_collection_guide.md), [ma trận thu thập](collection/coverage_matrix.csv), "
                     "[các ô còn thiếu](collection/missing_reports.csv), [metadata PDF](collection/document_metadata.csv).",
                     "Ngày dự báo, ngày thông tin nền thực sự sẵn có, khung mẫu lịch sử, đối chiếu số liệu và rubric ESGDQ vẫn phải hoàn tất. "
                     "Không suy ra đã sửa xong OOS hoặc đã có điểm ESGDQ/FD được duyệt chỉ từ việc tải PDF."]
        extraction = collection_dir / "extraction_status.json"
        if extraction.exists():
            extracted = json.loads(extraction.read_text(encoding="utf-8"))
            sections += [f"Snapshot trích xuất collection trước OCR ({extracted.get('generated_at', 'unknown')}): "
                         f"{extracted.get('pdf_versions_processed', 0)} bản metadata; "
                         f"{extracted.get('text_pages', 0)} trang có text; {extracted.get('ocr_required_pages', 0)} trang ít text/cần kiểm tra OCR. "
                         f"Ứng viên tài chính: {extracted.get('financial_candidates', 0)}; đoạn bằng chứng ESG ứng viên: {extracted.get('esg_evidence_candidates', 0)}. "
                         "Đây là thống kê trước lượt OCR riêng ở mục J nếu đã chạy; ứng viên chưa được tạo lại từ corpus OCR mới. "
                         "Chưa tự động duyệt số liệu hoặc chấm ESGDQ."]
    ocr_status = out / "ocr" / "ocr_status.json"
    if ocr_status.exists():
        import json
        ocr = json.loads(ocr_status.read_text(encoding="utf-8"))
        counts = ocr.get("page_status_counts", {})
        sections += ["## J. Văn bản đầy đủ và OCR theo trang",
                     f"Trạng thái lượt OCR: `{ocr.get('status', 'unknown')}`. Đã xử lý "
                     f"{ocr.get('pages_processed', 0)}/{ocr.get('unique_pages', 0)} trang duy nhất từ "
                     f"{ocr.get('unique_pdf_files', 0)} PDF, liên kết {ocr.get('companies', 0)} doanh nghiệp. "
                     "Đếm theo hash PDF, khác số trang cộng theo metadata ở mục I.",
                     f"Text gốc: {counts.get('native_text_unreviewed', 0)} trang; OCR có văn bản ứng viên: "
                     f"{counts.get('ocr_text_candidate', 0)}; OCR có độ tin cậy thấp: {counts.get('ocr_low_confidence_review', 0)}; "
                     f"ít/không có chữ cần kiểm tra: {counts.get('ocr_sparse_or_blank_review', 0)}; "
                     f"lỗi OCR: {counts.get('ocr_error', 0)}; chưa xử lý: {counts.get('pending', 0)}.",
                     "Đây là kết quả máy, chưa được duyệt và chưa là điểm ESGDQ hoặc số liệu tài chính được chấp nhận. "
                     "Văn bản đầy đủ giữ riêng với bộ lọc; PDF gốc không bị thay đổi. "
                     "Xem [báo cáo OCR](ocr/ocr_report.md), [chỉ mục tài liệu và text](ocr/document_index.csv), "
                     "[trang cần kiểm tra](ocr/manual_review_pages.csv), [hướng dẫn chạy lại](../docs/ocr_guide.md)."]
    (out / "pilot_report.md").write_text("\n\n".join(sections) + "\n", encoding="utf-8")
    write_workbook(out / "pilot_summary.xlsx", {
        "Summary": pd.DataFrame([dict(metric=k, value=v) for k, v in metrics.items()]),
        **tables, "documents": metadata, "temporal": temporal, "manual_review": queue,
    })
