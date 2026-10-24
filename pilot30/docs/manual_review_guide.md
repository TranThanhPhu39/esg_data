# Hướng dẫn kiểm tra thủ công

## Bổ sung nguồn

Chỉ đặt `source_verified=true` sau khi đã đối chiếu tên doanh nghiệp, năm, loại tài liệu và URL gốc. Lưu bằng chứng ngày công bố vào `publication_date_source_url`; ngày trên trang đăng tải khác ngày ký báo cáo. Không suy ra ngày công bố từ tên file. Không tải qua CAPTCHA/paywall hoặc URL chuyển hướng chưa xác minh; bổ sung URL cuối hoặc PDF tải thủ công hợp lệ vào manifest.

Mỗi bản điều chỉnh có `version` khác nhau, ID ổn định và hash riêng. Chọn `selected_for_analysis` rõ ràng; hơn một BCTC được chọn cho cùng năm sẽ bị chặn. Thay bản nguồn bằng `download --refresh` hoặc đổi version/hash, không sửa `data/raw/*.pdf`.

## Tài chính

1. Mở `data/interim/financial_candidates.csv` và PDF theo `document_metadata.csv`.
2. Đọc **tiêu đề cột năm**, loại báo cáo (hợp nhất/riêng lẻ), đơn vị tiền tệ và dòng chỉ tiêu. Mã số BCTC/thuyết minh không phải giá trị. So sánh số hiện tại với số so sánh và các trang khác khi bộ dò tạo nhiều ứng viên.
3. Với lãi vay, xác nhận dòng chi phí lãi vay hoặc thuyết minh; không chọn toàn bộ chi phí tài chính. Dấu âm trình bày theo chi phí phải được người nghiên cứu quy định, không tự đổi dấu trong pipeline.
4. Điền `financial_reviews.csv` đúng schema: `ticker`, `fiscal_year`, `variable`, `value`, `unit`, `number_locale`, `document_id`, `document_hash`, `source_page`, `column_fiscal_year`, `status=approved`, `reviewer`, `reviewed_at`, `notes`.
5. Một dòng cho một ticker–năm–biến. `value` là giá trị theo đơn vị gốc, chưa nhân hệ số. `number_locale=vi`: `1.234,5`; `en`: `1,234.5`. Dùng CSV có dấu ngoặc kép hoặc Excel để tránh dấu phẩy phân cột. Trong Excel nhập số dạng numeric hoặc text rõ locale. Đơn vị chấp nhận: VND/đồng, nghìn đồng/ngàn đồng/thousand VND, triệu đồng/million VND, tỷ đồng/billion VND.
6. `source_page` là số trang vật lý PDF bắt đầu từ 1, không phải số trang in trên giấy. `document_hash` lấy từ metadata, `column_fiscal_year` phải trùng fiscal_year. Có thể nhập giá trị đọc trực tiếp từ trang dù bộ dò không tìm được dòng; vẫn bắt buộc đầy đủ truy vết.
7. Không điền 0 thay chỗ trống, dấu gạch hoặc chỉ tiêu chưa đọc được. Không đánh dấu approved khi chưa kiểm tra. Điền notes mô tả mâu thuẫn/chọn phiên bản; sửa lại đúng một dòng review có thẩm quyền, lưu lịch sử nghiên cứu riêng nếu cần nhiều vòng review.
8. Chạy lại `extract-financial`, `compute-fd`, `validate-time`, `audit`, `report`. Review cũ không khớp hash hoặc năm cột sẽ bị chặn. EBIT suy ra lưu công thức và trang của PBT/lãi vay.

Các hàng `missing_report`, `missing_indicator`, `pending_review`, `conflicting_candidates`, `ocr_or_extraction_failed`, `invalid_review` là nguyên nhân khác nhau. Xem cả status và missing_reason trong audit.

## ESGDQ

**Phân biệt phiên bản:** [đặc tả v1.0](esgdq_v1/README.md) đã có 32 tiêu chí, thang 0–4, lõi/mở rộng và quy tắc NA/Unknown, nhưng chương trình chưa hỗ trợ đặc tả này. [Biểu mẫu v1.0](esgdq_v1/review_forms.md) chỉ là tài liệu thiết kế, chưa được nhập vào CSV đang chạy. Các bước bên dưới mô tả schema/rubric minh họa hiện hành; không dùng chúng để duyệt điểm nghiên cứu v1.0 hoặc tự đổi nhãn E1/S1/G1 thành E01/S01/G01.

1. Đọc rubric YAML, phiên bản và tình trạng `provisional` trước khi chấm. Các điểm minh họa 0–2 **chưa có mô tả mức đạt chuẩn nghiên cứu**; cần rubric chính thức trước áp dụng khoa học. Bộ dò chỉ tìm văn bản liên quan, không phân biệt tự động disclosure quality.
2. Xem `data/interim/esg_evidence.csv`, chọn evidence_id đúng tiêu chí, năm, trang và phiên bản tài liệu. Có thể nối nhiều ID bằng `;`. Evidence ID chứa hash PDF; đổi file làm ID thay đổi.
3. Điền `esg_reviews.csv`: score, evidence_ids, disclosure_status (`disclosed`, `low_disclosure`, `not_disclosed`), status=approved, reviewer, reviewed_at, full_scope_reviewed=true, rationale, rubric_version; sao chép `scope_hash` hiện tại từ `processed/esg_scores.csv`. Hash này cố định toàn bộ tài liệu được chọn và rubric. Điểm dương bắt buộc có bằng chứng. Điểm 0 chỉ chấp nhận khi toàn bộ scope đọc được, có annual report, đã đọc đủ scope và rationale xác nhận không công bố tiêu chí.
4. Nếu có nội dung bị OCR lỗi hoặc chưa có annual report, giữ điểm thiếu. Không thấy từ khóa không đủ để gán `not_disclosed`. Nếu bằng chứng thủ công không khớp từ khóa, bổ sung keyword phù hợp trong rubric rồi chạy lại trích xuất; thay đổi rubric cần review lại theo phiên bản đã cập nhật.
5. Chạy lại `extract-esg`, `validate-time`, `audit`, `report`. Thay đổi scope tài liệu có thể yêu cầu chấm lại toàn phạm vi, kể cả khi từng đoạn bằng chứng cũ còn tồn tại.

## Thời gian và báo cáo

Nhập ngày dự báo vào `predictions.csv` theo thiết kế đã duyệt. Không sửa ngày để làm cho leakage biến mất. Khi dùng dữ liệu công bố giữa 2025 để dự báo FD năm 2025, mô tả là dự báo giữa năm. Kiểm tra `temporal_validation.csv`; unknown không phải pass. Sửa dữ liệu nguồn và chạy lại các bước, không sửa bảng output.

Excel output là snapshot phục vụ kiểm tra. File CSV/Excel trong external mới là đầu vào của lần chạy tiếp theo. Checkpoint sẽ yêu cầu chạy lại bước cũ khi nguồn hoặc cấu hình đã đổi.
