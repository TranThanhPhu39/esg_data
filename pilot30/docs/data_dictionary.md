# Data dictionary

Khóa doanh nghiệp–năm: ticker + fiscal_year; ticker được chuẩn hóa uppercase ở frame. Ngày nhập ISO; timestamp hệ thống UTC. Giá trị trống/NaN được giữ thiếu, khác số 0. Các cờ dùng true/false (hoặc 1/0) trong CSV. Năm là định danh kỳ tài chính, không phải năm tải tài liệu.

## Các bảng và khóa

| Bảng | Khóa | Nội dung/đơn vị |
| --- | --- | --- |
| external/sample_frame | ticker, fiscal_year | company_name, exchange, industry_code, listing_date, delisting_date, listing_status, total_assets VND, financial_risk_proxy ICR lịch sử, report_availability, data_source; ngày available cho tài sản/proxy/record; data_kind |
| external/frame_provenance | ticker, fiscal_year, field | source_url, source_page, verification_status, available_date; phủ mọi trường frame ngoài size_group suy dẫn |
| external/industry_mapping | industry_code | industry, industry_system, is_financial, source_url, verification_status |
| processed/sample_frame | ticker, fiscal_year | Dữ liệu nhập và industry ánh xạ; eligibility_status, eligibility_reason |
| processed/selected_companies | ticker | Các trường frame; size_group Small/Medium/Large; risk_group risk/healthy; sample_selection_date, stratum, stratum_candidates, stratum_selected, selection_probability có điều kiện, selection_reason |
| external/report_manifest | document_id | ticker, document_type, fiscal_year, publication_date, source_url, local_path, source_verified, access_terms_reviewed, report_scope, audited, version, selected_for_analysis, standalone_fallback_approved, data_kind, publication_date_source_url, publication_date_verified, expected_file_hash tùy chọn |
| interim/document_metadata | document_id | Manifest + retrieval_date UTC, file_hash SHA-256, page_count, download_status, download_reason, download_seconds |
| interim/document_cache | source_url, file_hash | Index phiên bản thành công được giữ qua các lần chạy; URL+version dùng lookup cache |
| interim/pdf_status | document_id | direct_text (mọi trang text trực tiếp), ocr_required (có trang cần OCR), ocr_complete, fully_readable, số trang theo phương thức, processing_seconds, cache_hit, error |
| interim/financial_candidates | candidate_id | ticker, fiscal_year, variable, document_id/hash, source_page, raw_line, numeric_cells chưa được diễn giải, unit_hint, extraction_method, status, review_required |
| external/financial_reviews | ticker, fiscal_year, variable | Giá trị gốc, đơn vị, locale, document_id/hash, trang, column_fiscal_year, status, reviewer, reviewed_at, notes |
| processed/financial_values | ticker, fiscal_year, variable | value đã quy đổi VND hoặc thiếu, unit=VND, document_id/hash, source_page, extraction_method, confidence, status, review_required, formula, dependencies, missing_reason |
| interim/esg_evidence | evidence_id | ticker, fiscal_year, criterion_id, pillar E/S/G, document_id/hash, source_page, evidence_text, extraction_method, status=candidate |
| external/esg_reviews | ticker, fiscal_year, criterion_id | score, evidence_ids, disclosure_status, status, reviewer, reviewed_at, full_scope_reviewed, rationale, rubric_version, scope_hash toàn bộ tài liệu và rubric |
| processed/esg_scores | ticker, fiscal_year, criterion_id | score hoặc thiếu, max_score, weight, bằng chứng, disclosure_status, status, rubric_version/status, review_required/reason |
| processed/esg_totals | ticker, fiscal_year | esgdq tổng chuẩn hóa 0–1 chỉ khi hoàn tất review, criteria_reviewed, rubric_version/status |
| processed/distress_labels | ticker, label_fiscal_year | ebit VND, interest_expense VND, icr không đơn vị, fd_label 0/1/thiếu, fd_label_status, fd_missing_reason, document_id/hash, công thức và trang nguồn |
| external/predictions | ticker, feature_fiscal_year | prediction_date, target_period_start/end tùy chọn; mặc định năm dương lịch |
| processed/temporal_validation | ticker, feature_fiscal_year | target_fiscal_year, prediction_date, financial_report_publication_date, esg_report_publication_date, target_information_available_date, feature_available_at_prediction, leakage_flag/reason, forecast_design, temporal_status, feature_document_ids, sample_selection_date |

`document_type`: audited_financial, annual, sustainability, governance. Dữ liệu thị trường chưa thuộc schema khi chưa có yêu cầu đề cương. `report_scope`: consolidated hoặc standalone cho BCTC. source_verified và publication_date_verified là xác nhận của người nghiên cứu, không phải chứng nhận tự động của phần mềm.

## Các biến tài chính

total_assets (tổng tài sản), total_liabilities (nợ phải trả), equity (vốn chủ sở hữu), current_assets (tài sản ngắn hạn), current_liabilities (nợ ngắn hạn), net_revenue (doanh thu thuần), pbt (lợi nhuận trước thuế), profit_after_tax (lợi nhuận sau thuế), ebit, interest_expense (chi phí lãi vay). Tất cả lưu VND sau review; không trộn USD hoặc loại tiền tệ không có quy tắc tỷ giá.

## Trạng thái

- Frame: eligible hoặc excluded_or_review; nhiều nguyên nhân phân cách `;`. Không tự loại theo listing_status hoặc điểm ESG.
- Download: downloaded, cached, manual_required. Robots không truy cập được, URL chưa xác minh, redirect, thiếu local/offline, lỗi mạng hoặc PDF không hợp lệ nằm ở download_reason.
- Trang PDF: text, ocr_required, ocr_success, ocr_failed, ocr_unavailable_or_failed. Tài liệu trộn text/ảnh không được đánh dấu fully_readable khi trang ảnh chưa xử lý được.
- Financial: approved, derived, pending_review, conflicting_candidates, missing_indicator, missing_report, invalid_review, ocr_or_extraction_failed. Chỉ approved/derived không còn review_required mới được dùng.
- ESG: missing_document, extraction_error, no_evidence_found, pending_review, invalid_review, reviewed; không quy missing/OCR thành 0.
- FD: valid, missing, undefined, review_required. fd_missing_reason tách thiếu lãi vay, EBIT, lãi 0/âm, báo cáo chưa chọn/thiếu, nhiều phiên bản hoặc trộn nguồn.
- Temporal: valid, unknown, invalid; leakage_flag true/false/unknown; feature_available_at_prediction true/false/unknown. forecast_design: within_year_forecast, full_future_period, invalid hoặc unknown.

## Mẫu số thống kê

FD rate = số FD=1 / số nhãn hợp lệ; báo riêng số chưa xác định. Missingness tài chính chia trên toàn bộ doanh nghiệp × các năm cần thiết của mỗi biến, kể cả chưa có báo cáo. OCR success rate chia trên số tài liệu cần OCR; không có tài liệu thì null. Download success rate chia trên số manifest được tìm thấy, không phải toàn bộ tài liệu có thể tồn tại; expected_required_reports và manual_report_queue cho phần chưa tìm thấy. Chỉ số ESG đếm tiêu chí–firm-year, không phải số doanh nghiệp. analysis_ready_observations yêu cầu đủ tất cả biến tài chính feature, đủ review ESG, nhãn hợp lệ và temporal valid.

Thời gian PDF là lần xử lý thực đo khi cache được tạo; lần dùng lại cache không cộng chi phí này vào elapsed của CLI nhưng dùng như baseline cho ước lượng. current_download_seconds phản ánh thao tác tải/cache của lần chạy hiện tại. Không có số đo human review/discovery nên không suy ra tổng thời gian lao động. Thời gian theo từng tài liệu trong metadata/pdf_status; elapsed từng stage trong checkpoints.json.

## Bảng discovery tự động

Định nghĩa đầy đủ và lệnh chạy ở discovery_guide.md. Các bảng này tách khỏi dữ liệu đã duyệt.

| Bảng | Khóa/nội dung |
| --- | --- |
| external/discovery_seeds | ticker, seed_url; host attachment bổ sung, nguồn xác nhận danh tính, notes |
| external/discovery_reviews | candidate_type + candidate_id; confirmed_fields, overrides_json, reviewer, reviewed_at, status |
| discovery/company_candidates | candidate_id; ticker/tên/sàn, ngành thô, website/profile; listing_date khác first_trading_date, delisting_date khác last_trading_date; source_url/hash snapshot; field_evidence; verification_status=candidate |
| discovery/company_sources | source_id; trang đã fetch, candidate_rows, reported_total, pagination_complete; historical_frame_complete luôn false trong discovery |
| discovery/report_candidates | candidate_id theo ticker + URL + bằng chứng; loại/năm/scope gợi ý, trang tìm thấy, hash snapshot, date evidence, pdf_status; conflicts và alternate_evidence khi cùng URL có ngữ cảnh mâu thuẫn |
| discovery/report_crawls | ticker; seed URL, số trang đã thử, số URL duy nhất tìm thấy, status/reason bao gồm budget hoặc lỗi |
| discovery/*_requests | URL gốc/cuối, status, lý do robots/TLS/HTTP/budget, hash response, cache, byte và thời gian |

pdf_header_confirmed chỉ xác nhận đoạn đầu trả về magic header PDF, không xác minh issuer/năm/kiểm toán và không phải full-PDF hash. publication_date vẫn unverified đến khi được reviewer xác nhận. HTTP snapshots giữ retrieved_at gốc khi dùng lại offline. Cùng URL được gộp một ứng viên; các metadata mâu thuẫn được giữ để review.
