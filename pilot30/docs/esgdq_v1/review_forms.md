# Biểu mẫu quyết định và tình huống chuẩn v1.0

Đây là đặc tả biểu mẫu bằng Markdown, không phải dữ liệu đã chấm và chưa được nhập vào schema CSV của chương trình. Phiên bản: **ESGDQ-VN-PILOT-1.0**.

## Phiếu phạm vi tài liệu

| Trường | Cách điền |
| --- | --- |
| ticker; fiscal_period_start/end | Danh tính và kỳ thực tế được đối chiếu |
| feature_year; prediction_date | Không tự đặt ngày đầu năm; đánh dấu chưa biết khi thiếu |
| scope_document_ids; document_hashes | Các báo cáo được xét, URL và SHA-256 |
| annual_present; sustainability_search; governance_report_search | Có/không/chưa rõ; nhật ký tìm và tài liệu được dẫn |
| version_and_publication_evidence | Bản gốc/điều chỉnh, ngày công bố có nguồn |
| extraction_readability | Trang text/OCR, lỗi còn lại, đối chiếu bản gốc |
| scope_complete; reviewer; date | Chỉ xác nhận sau đọc đủ phạm vi quy định |

## Phiếu quyết định áp dụng

| Trường | Cách điền |
| --- | --- |
| ticker; fiscal_period; criterion_id | Chỉ 5 tiêu chí bổ sung có thể được phê duyệt NA |
| activity_profile; operating_boundary | Hoạt động và phạm vi được xác minh theo kỳ |
| operating_evidence | Tài liệu, hash, trang, ngày thông tin sẵn có |
| applicability | applicable / not_applicable_verified / applicability_unknown |
| rationale | Vì sao tác động/phạm vi phù hợp hoặc không phù hợp |
| reviewer; second_check; date | Không chốt từ riêng nhãn ICB, tên công ty hay thiếu công bố |

## Phiếu điểm tiêu chí

| Trường | Cách điền |
| --- | --- |
| rubric_version; criterion_id | Đúng bản v1.0 và ID E01–G10 |
| applicability_status | Khớp phiếu quyết định |
| evidence_ids; document_id/hash; physical_pages | Có thể liên kết nhiều đoạn/bảng, kể cả thông tin bất lợi |
| original_text_or_table_reference | Giữ tiếng gốc, số, đơn vị, dấu, kỳ và phạm vi |
| evidence_type | policy / action / result / target; một bằng chứng có thể nhiều nhãn |
| proposed_score; final_score; score_status | 0–4 hoặc Unknown; không dùng NA như số |
| threshold_met; threshold_not_met | Đạt điều kiện nào của mức 2/3/4; lý do không nâng thêm |
| Q01–Q09 | Có/không/chưa rõ; ghi not_required khi hợp lý; không cộng điểm lần hai |
| zero_review_log | Nếu 0: nhật ký tìm/đọc và lý do không công bố trong phạm vi |
| temporal_eligibility | valid / unknown / after_prediction; gắn ngày và bằng chứng |
| reviewer; second_check; reviewed_at | Người đọc/gán nhãn thật; không tự điền tên người chưa kiểm tra |

## Tình huống giả định giải thích quy tắc, không phải chấm doanh nghiệp thật

| Tình huống | Quyết định phương pháp |
| --- | --- |
| Có chữ “phát triển bền vững” trong thư Chủ tịch | Chỉ là ứng viên truy xuất; chưa có nội dung tiêu chí thì không được gán 1 |
| Nêu cam kết tiết kiệm điện, không kỳ/phạm vi/kết quả | E01 tối đa 1 nếu thực sự nói về doanh nghiệp; không suy ra tiết kiệm đã thực hiện |
| Có số kWh năm 2024 nhưng không rõ thuộc công ty mẹ hay tập đoàn | E01 có thông tin cụ thể, chưa đủ 3; rà soát phần phạm vi trước chốt, chưa coi một bảng là đã đọc đủ scope |
| Có số điện, phạm vi, nguồn, so sánh và giải thích quy đổi | Có thể đáp ứng E01 mức 4 sau kiểm tra đầy đủ điều kiện và scope |
| “Không có tai nạn” nhưng thiếu cách theo dõi/nhóm lao động | Không là 0; mức 1/2 tùy kỳ và phạm vi; chưa đủ S04 mức 3 |
| Có tai nạn nghiêm trọng, nêu đầy đủ số liệu, phạm vi, cách ghi nhận, so sánh và khắc phục | Có thể đạt S04 mức cao về **công bố**; không kết luận thành tích an toàn tốt |
| Không có nhà cung cấp mới nhưng có các nhà cung cấp hiện hữu | Không tự gán E12 là NA; kiểm tra phạm vi quan hệ kinh doanh |
| Báo cáo từ chối công bố một chỉ tiêu vì bảo mật | Ghi lý do và phần thông tin có; không tự cho 0, NA hoặc điểm tối đa; Unknown nếu chưa đủ cơ sở chấm cả tiêu chí |
| Mục lục GRI dẫn tới trang PDF ảnh chưa OCR | extraction_error/ocr_unreadable; không gán not_disclosed |
| Ngày công bố bản sửa muộn hơn ngày dự báo | Nội dung được lưu để đối chiếu nhưng không bổ sung feature của thời điểm cũ |
| Hai bản Việt–Anh cùng một sự kiện | Một bằng chứng nội dung, không cộng hai lần |
| Có nhãn ISO 14001 nhưng không rõ phạm vi và hiệu lực | Chưa đủ E10 mức 3/4; không suy có assurance cho toàn báo cáo ESG |

Các tình huống trên chỉ minh họa suy luận; chưa đo được tỷ lệ đúng hoặc độ thống nhất người chấm. Không dùng chúng làm bộ gold standard đã được kiểm định.
