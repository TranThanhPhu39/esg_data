# Hồ sơ kiểm thử bản bàn giao

**Cập nhật 22/10/2026:** kiểm thử cuối **111 passed**; đã tải PDF thật cho 30 doanh nghiệp và phủ 150/150 ô tài liệu ứng viên. Thống kê cập nhật có thể kiểm tra tại `outputs/collection/collection_status.json`, `extraction_status.json` và `collection_report.md`. Toàn bộ đầu vào nghiên cứu chính vẫn được bảo vệ, chưa tự nhận lô thu thập thành mẫu hợp lệ. Kiểm thử mới bao phủ ZIP chọn lọc/từng đoạn có cache, từ chối server bỏ Range, ID thành viên ZIP, năm trong container không thành năm PDF, mâu thuẫn năm, ngày đăng/UUID không thành năm báo cáo, checkpoint giữ đủ inventory khi chỉ tải một phần, khóa tệp Windows tạm thời và HTML base href. Các mục 97 test/TLS/discovery cũ bên dưới là lịch sử kiểm chứng trước lượt thu thập thật.

## Nghiệm thu lượt thu thập thật ngày 22/10/2026

- `python -m pytest -q`: **111 passed in 12.87s**. `python -m compileall -q src`: thành công.
- Lô khóa trước tra cứu báo cáo: 30 doanh nghiệp, 20 HOSE và 10 HNX. Có ứng viên tải được ở đủ **60 ô BCTN 2023/2024 và 90 ô BCTC 2023/2024/2025**; `missing_reports.csv` không còn hàng thiếu.
- 227 bản metadata tải thành công, tương ứng **224 SHA-256 PDF khác nhau**, 12.713 trang theo metadata. Tất cả 224 tệp đã kiểm tra lại hash và số trang bằng PyMuPDF. Không cộng PDF công văn dưới 5 trang hoặc mâu thuẫn năm vào coverage.
- Inventory có 293 URL/thành viên nguồn; toàn bộ 260 dòng metadata, gồm cả lỗi, đều có ID nguồn trong inventory. Đã kiểm tra 150 link PDF trong bảng theo doanh nghiệp–năm đều trỏ đến tệp tồn tại. Xem `outputs/collection/integrity_audit.json` và `delivery_validation.json`.
- Kiểm tra trực quan bìa BCTN bổ sung của CHP 2023/2024, NAF 2023, PLX 2024, SAB 2023/2024 và trang BCTN TIX 2023 sau công văn đính kèm. Đây là kiểm tra nhận diện/bìa, không thay duyệt toàn bộ nội dung hoặc phạm vi báo cáo.
- Trích xuất lại đủ 227 bản metadata: 3.636 trang có text và 9.077 trang ít text/cần kiểm tra OCR; **638 dòng tài chính ứng viên**, **3.218 đoạn bằng chứng ESG ứng viên**, panel tài chính thứ cấp 90 dòng doanh nghiệp–năm. Số dòng xuất khớp `extraction_status.json`. Chưa chạy OCR, chưa tự duyệt giá trị hoặc điểm ESGDQ.
- Bốn bảng tài chính thứ cấp khớp checksum tác giả. Hash cả chín CSV đầu vào nghiên cứu chính không thay đổi sau thu thập và chạy lại toàn bộ chín stage offline.
- `pilot_report.md` đã cập nhật mục thu thập thật và phân biệt rõ lô 30 doanh nghiệp với mẫu nghiên cứu đã xác minh. `pilot_complete=false`, ICR/FD được duyệt bằng 0; chưa kết luận OOS hợp lệ.

Ngày: 2026-10-21. Đây là kiểm chứng **phần mềm**, không phải kết quả pilot 30 doanh nghiệp thật.

**Cập nhật TLS HNX:** tổng bộ kiểm thử hiện đạt **97 passed** (15.78 giây ở lần kiểm chứng cuối); TLS HNX đã sửa và chạy mạng thật thành công, vẫn kiểm tra chứng chỉ/hostname. Kết quả discovery hiện có 709 mã ứng viên: 406 HOSE, 299 danh tính HNX và 4 dòng trên trang hủy niêm yết HNX; đã dò 6 URL PDF ALTA. Đây chưa phải mẫu nghiên cứu đã duyệt. Xem mục bổ sung cuối tài liệu và tls_fix.md.

## Môi trường đã chạy

Python 3.12.14, pilot30 0.1.0; pandas 3.0.1, numpy 2.3.5, PyYAML 6.0.3, requests 2.34.2, PyMuPDF 1.28.2, pdfplumber 0.11.9, openpyxl 3.1.5, pytest 9.1.1. Môi trường cài trong `.venv` ở thư mục cha project, dùng bộ thư viện nền của runtime khi có sẵn. Không sửa thư mục dependency của runtime.

## Kết quả

Lệnh `python -m pytest -q`: **47 passed**. Lần chạy được ghi nhận: 8.62 giây. `python -m compileall -q src` hoàn tất không lỗi. Thời gian kiểm thử tùy máy, không dùng làm baseline processing doanh nghiệp.

| Phạm vi nghiệm thu | Bằng chứng kiểm thử |
| --- | --- |
| Chọn mẫu tái lập | Cùng seed giữ nguyên danh sách kể cả đổi thứ tự đầu vào; đủ 30 từ 90 ứng viên synthetic |
| Không trùng và loại ngành tài chính | Khóa trùng bị chặn; mapping tài chính bị loại; doanh nghiệp hủy niêm yết còn đủ điều kiện được giữ |
| Tầng và thiếu mẫu | Bao phủ quy mô/rủi ro, đúng số chỗ, ghi thiếu ứng viên và thiếu chỗ cho minimum |
| Đơn vị và số | VND/nghìn/triệu/tỷ; VI/EN; ngoặc âm; thiếu không thành 0; số hoặc đơn vị mơ hồ bị chặn |
| Chi phí lãi vay | Dòng chi phí tài chính không bị dùng làm lãi vay; cột so sánh chỉ là candidate cần duyệt |
| ICR/FD | ICR trên/dưới/đúng 1; EBIT âm; lãi 0, âm, thiếu; EBIT NaN; EBIT suy từ PBT+lãi vay |
| Truy vết review | ID/hash/năm cột/trang và reviewer; hash cũ làm review mất hiệu lực |
| Publication timing | Feature công bố sau ngày dự báo bị chặn; ngày thiếu unknown; nhãn đã biết/kỳ kết quả đã hết; dự báo giữa năm vs kỳ tương lai; ngày chọn mẫu sau dự báo bị đánh dấu |
| Giữ nguồn khi chạy lại | Hash PDF nguồn và raw cache không đổi; review nhập không bị ghi đè; bản PDF sửa tại cùng URL được lưu thêm bản raw |
| ESG thiếu dữ liệu | Tài liệu thiếu, scan không đọc được và không thấy bằng chứng không tạo điểm 0; điểm duyệt có bằng chứng đi qua tích hợp |
| Mạng và truy cập | Mock robots disallow/unavailable, redirect, timeout; không theo redirect và không tải qua robots chặn |
| Cache/OCR | PDF trộn text/trang ảnh được đánh dấu chưa fully_readable; cache đọc lại không trích xuất lặp |
| CLI và audit | Chạy đầy đủ stage ở project tạm; xlsx nhập được; dry-run không sửa bất kỳ file nào; thống kê khớp dữ liệu; chặn báo cáo cũ khi review đổi |
| Excel an toàn dữ liệu | Chuỗi bắt đầu bằng `=` trong nguồn được giữ text, không biến thành công thức |

Kiểm thử tích hợp tạo **2 doanh nghiệp synthetic trong thư mục tạm pytest**, 3 năm và 2 loại báo cáo/năm; áp dụng review tài chính/ESG có hash, nhận 60 giá trị tài chính chấp nhận, 4 nhãn (2 FD=1, 2 FD=0), tỷ lệ 0.5 và 4 quan sát đạt điều kiện kỹ thuật. Những số này **chỉ là kỳ vọng kiểm thử**, không được đưa vào data/external, data/raw hoặc output nghiên cứu của project bàn giao.

## Chạy project bàn giao với dữ liệu thực trống

`python -m pilot30 run --offline` hoàn tất cả 9 stage. Kết quả: selected_companies=0, reports_downloaded=0, valid_icr=0, fd_unknown=0, pilot_complete=false. FD unknown=0 do chưa có doanh nghiệp–năm nào, không có nghĩa là đã đầy đủ nhãn. Các tỷ lệ không có mẫu số là null. `python -m pilot30 run --dry-run` in kế hoạch và trạng thái khung mẫu chưa đầy đủ, rubric provisional.

## Kiểm tra Excel

Đã mở lại cả 4 XLSX bằng openpyxl, kiểm tra toàn bộ ô: không có ô lỗi Excel hay công thức bất ngờ. Đây là snapshot tính sẵn bằng Python, không yêu cầu Excel recalculation. Có freeze panes, filter và text nguồn giữ nguyên kiểu.

Đã import bằng Artifact Tool và render mọi sheet (20 sheet trong 4 workbook) ra PNG để kiểm tra trực quan: màu/độ tương phản, độ rộng header, dòng dữ liệu, bảng trạng thái và giả định mở rộng. Sau thay đổi định dạng số và bổ sung coverage, đã render lại các vùng thay đổi. Các bảng dữ liệu thực chưa có hàng; chỉ có thông tin trạng thái mẫu và workload cấu hình, không điền số liệu doanh nghiệp minh họa vào workbook.

## Giới hạn kiểm chứng

- Lượt kiểm chứng ban đầu chỉ tải header PDF; lượt collection mới đã tải và trích xuất PDF thật. Chưa kiểm chứng mọi cấu trúc website HOSE/HNX/IR, chưa có đánh giá sai số tài chính/ESGDQ trên bộ gold standard đã duyệt.
- Chưa chạy Tesseract tiếng Việt/Anh thực tế; đã kiểm thử đường đánh dấu trang ảnh và trạng thái cần OCR. OCR có cấu hình nhưng cần executable/language data bên ngoài.
- Đã có PDF BCTC Việt Nam thật và đã chạy phát hiện dòng, nhưng chưa có bộ đối chiếu đã duyệt để đo độ chính xác dòng/bảng. Bắt buộc reviewer kiểm tra năm cột, đơn vị và thuyết minh trước dùng số liệu.
- Chưa đánh giá độ tin cậy giữa reviewers hoặc kiểm định rubric ESGDQ. Rubric mặc định chỉ minh họa.
- Chưa có baseline thời gian thực của pilot, thời gian discovery hoặc human review. Các ước lượng thời gian mở rộng để thiếu; 600/720/900 báo cáo bắt buộc ở 100/120/150 doanh nghiệp chỉ là workload từ cấu hình 3 năm × 2 loại báo cáo.

Để chạy lại: xem README và manual_review_guide. Để xác nhận phương pháp: xem methodology_decisions. Không diễn giải kiểm thử synthetic hoặc một lần chạy rỗng thành hoàn thành nghiên cứu pilot.

## Kiểm chứng bổ sung crawler danh mục và URL

- Giai đoạn bổ sung discovery ban đầu đạt **82 passed**, gồm kiểm tra HTTP cache/offline/snapshot, giới hạn byte/request, robots, redirect, TLS failure, chuẩn hóa URL, parsing bảng HNX/dropdown, JSON pagination/epoch sentinel, nguồn partial không thành khung lịch sử complete, năm báo cáo không lấy từ upload, loại quý/bán niên không thành BCTC năm, PDF embed/viewer, sitemap và ranh giới website. Sau sửa TLS/parser, tổng mới là 97.
- Review/import: không sửa đầu vào trong discovery; không import candidate chưa approved; stale ID bị chặn trước khi ghi; import lặp không nhân bản/ghi đè; không xác nhận tài sản từ nguồn danh mục; run --discover --dry-run không sửa bất kỳ file nào.
- Kiểm thử thực tế HOSE: GET API công khai quan sát từ JavaScript chính thức, không dùng xác thực; thu **406 mã**, khớp tổng nguồn qua **14 trang**. Có snapshot/hash từng response. Tải đủ directory không làm historical_frame_complete=true.
- Kiểm thử thực tế ALTA: budget 12 trang, **6 URL duy nhất** có header PDF, gồm annual 2023/2024/2025 và tài liệu tài chính cần review. Cùng một URL xuất hiện dưới ngữ cảnh năm/quý và scope khác nhau được gộp một hàng ambiguous, lưu conflicts và toàn bộ alternate_evidence; không đếm thành hai PDF hoặc tự chọn loại.
- Chạy lại dò ALTA với --offline: giữ 6 URL, 0 giao dịch mạng. Candidate ID gắn bằng chứng/hash; historical_frame_complete=false, research_inputs_modified=false.
- HNX listed/delisted: lỗi TLS ban đầu đã được chẩn đoán do server không gửi intermediate; đã khắc phục bằng native certificate-chain verification Windows, truy cập --refresh thật thành công. Chưa chứng minh đủ lịch sử/phân trang chi tiết HNX.
- Đầu vào sample_frame và report_manifest của project bàn giao vẫn 0 hàng. 709 mã ứng viên và 6 link là dữ liệu discovery có nguồn, không phải mẫu 30/nhãn FD thật.

Phụ thuộc thêm: beautifulsoup4 4.15.0. Chưa chạy tải/phân tích đủ PDF trên các URL mới, chưa đo độ chính xác tài chính/ESG của tài liệu này hoặc crawling đủ website của toàn bộ danh mục. Hướng dẫn, giới hạn và cách xác nhận dữ liệu ở docs/discovery_guide.md.

## Hồi quy bản sửa TLS

- Thêm truststore 0.10.5 và transport dùng chung discovery/collector; không monkey-patch SSL toàn cục. Đã kiểm tra context không bị Requests ghi đè, verify_mode=CERT_REQUIRED, hostname bật, không cho tắt verification; custom CA và REQUESTS_CA_BUNDLE được giữ đúng.
- Chẩn đoán thật: OpenSSL strict verify chỉ nhận chứng chỉ leaf của HNX và thất bại unable to get local issuer; native Windows xác minh được cùng leaf. Xem outputs/discovery/tls_diagnosis.json.
- Đối chứng âm thật: chứng chỉ sai hostname và hết hạn trên BadSSL vẫn bị từ chối. Xem outputs/discovery/tls_negative_checks.json.
- Crawler --refresh: đọc được HNX listed, HNX delisted và 14 trang HOSE bằng HTTPS backend system; 18 giao dịch mạng logic. Không có lỗi TLS trong ledger mới.
- Parser không coi dropdown trang delisted là doanh nghiệp hủy niêm yết; dropdown listed không chứng minh đủ phân trang. Các diễn giải trạng thái cũ từ dropdown đã được tách sang rejected_history, giữ nguyên snapshot gốc và đầu vào nghiên cứu.
- Toàn bộ 97 test đạt; compileall hoàn tất; chạy lại 9 stage offline thành công, pilot_complete=false và selected_companies=0 như đúng dữ liệu đầu vào.
