# Quyết định phương pháp cần người nghiên cứu xác nhận

## Đặc tả ESGDQ v1.0 ngày 22/10/2026

Theo yêu cầu thực hiện bước 1–3, đã ghi [quy trình ESGDQ-VN-PILOT-1.0](esgdq_v1/README.md): 32 tiêu chí tổng hợp (12 E, 10 S, 10 G), bộ lõi cố định 27 và 5 tiêu chí bổ sung theo hoạt động; neo điểm 0–4 cho từng hàng; E/S/G mỗi trụ cột 1/3. [Bảng nguồn](esgdq_v1/source_crosswalk.md) ghi phần gốc đã đọc, phần tham chiếu và phần tự thiết kế; không nhận đã tái lập nguyên bộ 77/86 chỉ tiêu hoặc công thức của nguồn chưa đọc được toàn văn. [Quy tắc áp dụng](esgdq_v1/applicability.md) phân biệt NA đã xác minh với thiếu tài liệu/OCR lỗi/không công bố; các phán đoán cho doanh nghiệp thật còn chờ đọc và kiểm tra.

Đây là phiên bản thiết kế để thử nghiệm, chưa kiểm định, chưa có phê duyệt khoa học và chưa nhập vào dữ liệu nghiên cứu. Không thay cấu hình hoạt động `provisional-illustration-v1`; bảng “Triển khai hiện tại” bên dưới vẫn mô tả code ba tiêu chí 0–2. Không dùng review hoặc bằng chứng phiên bản cũ để công nhận điểm v1.0. Bước 4 về gán nhãn độc lập, đánh giá precision/recall và độ thống nhất chưa thực hiện; OOS và eligibility vẫn cần xử lý riêng.

## Lượt thu thập dữ liệu thật 2026-10-21

Đã bổ sung lô thu thập 30 doanh nghiệp có nguồn thật tại `outputs/collection/`, với biến nền 2023 từ bộ Parquet phiên bản cố định và PDF từ sàn/doanh nghiệp/cổng công bố/kho BCTN. Lô này **không tự thay thế mẫu nghiên cứu hợp lệ**. Chưa bật `historical_frame_complete`, chưa tự đặt `selection_date` hoặc ngày dự báo. Chi tiết nguồn, seed, phân bổ và các snapshot ở `real_collection_guide.md` và `outputs/collection/cohort_design.json`.

Các điểm cần giải quyết trước khi suy luận nghiên cứu:

- Bổ sung đầy đủ lịch sử niêm yết/hủy niêm yết và ngày thông tin nền sẵn có. Danh mục hiện tại cộng bốn mã hủy niêm yết quan sát được chưa loại trừ survivorship bias.
- Kiểm tra lại ngành ICB và hoạt động tài chính ngoài ngân hàng/bảo hiểm/chứng khoán. Có bất đồng ngành giữa các cổng dữ liệu, không ghép các hệ phân ngành thành một chuẩn mà không ánh xạ.
- Đối chiếu đơn vị, scope và số gốc trong bộ tài chính thứ cấp với PDF. Nhà cung cấp ghi chi phí dưới dạng âm; công thức ứng viên đổi dấu chi phí lãi vay âm, không dùng `abs()` vô điều kiện. Chỉ tiêu EBIT sẵn có của nhà cung cấp có thể khác công thức PBT + lãi vay.
- Tài liệu thực tế có niên độ khác năm dương lịch, ví dụ CMG, SFC, TIX. Metadata năm ở sàn có mâu thuẫn trong một số bản ghi SFC/TIX. Chốt ngày bắt đầu/kết thúc kỳ và năm nhãn sau đối chiếu bìa/BCTC, không ép vào lịch 01/01–31/12.
- Tách công văn chứa đường dẫn khỏi toàn văn BCTN/BCTC. Bảng thu thập không tính PDF ngắn dưới 5 trang hoặc mâu thuẫn năm chưa giải quyết là đã có báo cáo đầy đủ; đây chỉ là bước kiểm tra bảo thủ, chưa phải duyệt nội dung.
- Ma trận thu thập có 150 ô: BCTN 2023/2024 và BCTC 2023–2025. Nhu cầu báo cáo của audit nghiên cứu chính hiện vẫn theo cấu hình riêng. Cần thống nhất quy tắc tài liệu theo năm đặc trưng/năm nhãn trước khi nhập mẫu chính thức.
- Xác minh ngày công bố theo đúng phiên bản. Timestamp đầu năm trên API BCTC, ngày ký kiểm toán, ngày tải hoặc ngày của một bản thiết kế cập nhật không tự trở thành ngày thông tin sẵn có.
- Nhiều PDF có phần scan, kể cả bảng tài chính trong BCTN. Cần OCR rồi kiểm tra trang/cột/năm/đơn vị, không chấp nhận số do OCR chỉ vì tạo được text. Thang ESGDQ hiện vẫn provisional; từ khóa chỉ tạo bằng chứng, không phải điểm.

Từ các giới hạn này, các cột `icr_candidate`/`fd_candidate` của panel thứ cấp chỉ phục vụ kiểm tra dữ liệu; chưa phải nhãn FD được duyệt hoặc kết quả dự báo ngoài mẫu.

## Danh sách quyết định nghiên cứu

Repository ban đầu trống, không có đề cương/Excel hay định nghĩa biến khác để ưu tiên. Các mặc định lấy từ yêu cầu của người dùng; các lựa chọn bên dưới là **provisional**, không phải phương pháp đã được phê duyệt.

| Vấn đề | Triển khai hiện tại | Cần xác nhận |
| --- | --- | --- |
| Khung mẫu | CSV/Excel, nguồn từng trường; HOSE/HNX, gồm lịch sử hủy niêm yết | Phạm vi lịch sử, chuyển sàn/ticker, nguồn đầy đủ và đối chiếu khung mẫu; chỉ bật historical_frame_complete sau xác minh |
| Năm dữ liệu | Đặc trưng 2023/2024; nhãn 2024/2025 | Giai đoạn chính thức và độ trễ dự báo |
| Lịch tài chính | Mặc định năm dương lịch; nhập target_period_start/end để thay | Năm tài chính của từng doanh nghiệp, có cần loại hoặc xử lý riêng khác niên độ |
| Ngày chọn mẫu | Để null; dữ liệu phải sẵn có trước ngày chọn | Ngày quyết định, nguồn ICR lịch sử và tính hợp lệ so với từng ngày dự báo |
| Phân ngành | Mapping do researcher cung cấp, có nguồn, industry_system thống nhất | Chuẩn ngành chính thức; xác minh định chế tài chính khác, không chỉ ba nhóm phổ biến |
| Quy mô | Tổng tài sản VND năm gốc 2023, terciles từ toàn bộ ứng viên hợp lệ; có ngưỡng cố định tùy chọn | Năm gốc, phân bố tài sản và tie handling; không dùng tài sản tương lai |
| Proxy tài chính | ICR lịch sử; risk nếu <1, healthy nếu >=1 | Ngưỡng chính thức; nếu thay bằng leverage/profit phải thay định nghĩa phân nhóm và nhãn mô tả |
| Thiếu thông tin chọn mẫu | Đưa ra review khi thiếu nguồn, tài sản, proxy hoặc ngày sẵn có | Có cho phép tầng Unknown hay thiết kế thay thế? Quy tắc nghiêm ngặt hiện tại có thể gây selection bias; không suy luận đại diện khi unresolved bị bỏ khỏi nhóm hợp lệ |
| Phân bổ | Bao phủ nhóm biên → tối thiểu tầng → tỷ lệ phần còn lại; seed 42 | Phân bổ/kích thước tầng, mức oversampling doanh nghiệp khó khăn; xác suất có điều kiện không là trọng số suy luận vô điều kiện |
| Report availability | Ghi nhận có nguồn, không dùng để ưu tiên/loại vì ESG thấp | Mức hoàn chỉnh cần có trước/ngoài chọn mẫu; thiếu nguồn phải được ghi nhận thay vì ngầm ưu tiên báo cáo tốt |
| BCTC | Một bản kiểm toán hợp nhất được chọn rõ cho mỗi firm-year; riêng lẻ cần phê duyệt fallback | Trường hợp không có hợp nhất, khác scope giữa năm, so sánh tính nhất quán |
| Báo cáo điều chỉnh | Nhập version, hash, selected_for_analysis; không tự chọn bản mới nhất | Chọn bản gốc hay bản điều chỉnh theo mục tiêu ex ante/ex post; không dùng bản sửa công bố sau ngày dự báo làm feature cũ |
| EBIT | Ưu tiên công bố trực tiếp đã duyệt; fallback PBT + lãi vay trong cùng BCTC | Khác biệt cách đo EBIT và cách xử lý doanh thu/chi phí tài chính; direct_only nếu cần |
| Chi phí lãi vay | Đúng dòng/thuyết minh lãi vay, reviewer kiểm tra dấu/đơn vị; không thay bằng toàn bộ chi phí tài chính | Chi phí vốn hóa, lãi vay ròng/gộp, cách trình bày âm, ngưỡng bất thường cần review |
| ICR/FD | ICR=EBIT/lãi vay; FD=1 khi <1, chỉ với dữ liệu hợp lệ và lãi vay dương | Giữ ngưỡng 1, có yêu cầu khó khăn nhiều năm liên tục hoặc chỉ một năm |
| Lãi vay bằng 0 | missing hoặc review; không sinh FD 0/1 | Có loại khỏi denominator không, báo cáo phân tích độ nhạy thế nào |
| ESGDQ | Ba tiêu chí minh họa E/S/G, 0–2, trọng số bằng nhau; tổng trọng số chuẩn hóa 0–1 chỉ khi đủ review | Rubric chính thức, nội hàm, trọng số, chỉ tiêu không áp dụng, quy tắc partial score và kiểm định giữa reviewers |
| ESG không có bằng chứng | no_evidence_found, không tự suy ra không công bố; lỗi scan/tài liệu thiếu là trạng thái riêng | Quy trình đọc toàn văn và phạm vi tài liệu bắt buộc trước xác nhận not_disclosed |
| Ngày công bố | Phải có xác minh và URL bằng chứng; ngày tải không thay ngày công bố | Timestamp vs date, thông tin công bố nhiều đợt, có yêu cầu giờ công bố và ngày giao dịch kế tiếp |
| Ngày dự báo | Nhập từng firm-feature-year, không mặc định 01/01 | Lịch cố định hay tại thời điểm công bố; within_year_forecast và full_future_period là thiết kế khác nhau |
| Dữ liệu thị trường | Chưa thu thập/tích hợp do chưa có biến/yêu cầu | Giá điều chỉnh, lợi suất, capitalization và nguồn nếu đề cương bổ sung |
| Mở rộng | Tuyến tính từ thời gian PDF quan sát; null nếu chưa đo; thời gian tải hiện tại báo riêng | Đo thêm thời gian discovery/reviewer, network cold cache, cơ cấu ngành và workload khác khi mở rộng |
| Mục tiêu pilot | Kiểm tra feasibility, missingness, event rate, truy vết và leakage | Không dùng 30 doanh nghiệp để kết luận hiệu quả LightGBM; xác định thiết kế đánh giá chính thức riêng |

Không có quyết định khoa học nào trong bảng được coi đã chấp thuận chỉ vì code chạy được. Ghi quyết định đã ký/ngày phê duyệt vào tài liệu nghiên cứu và cập nhật YAML tương ứng trước khi phân tích chính thức.

## Bổ sung sau khi có discovery tự động

Crawler danh mục và website/IR đã được triển khai. TLS HNX đã sửa bằng xác thực native Windows. Kết quả hiện gồm 406 mã HOSE, 299 danh tính HNX, 4 dòng bảng hủy niêm yết HNX và 6 URL thử trên ALTA. Đây chỉ chứng minh khả năng khám phá nguồn; chưa xác nhận đầy đủ lịch sử HOSE/HNX, ngành phi tài chính, thời điểm eligibility hoặc nội dung tài liệu. Danh tính từ dropdown chưa đủ để xác nhận trạng thái niêm yết hoặc đủ phân trang.

Không dùng thứ tự crawl, số URL tìm được, số trang cần truy cập hoặc chất lượng website để quyết định mẫu. Những doanh nghiệp chưa tìm được URL vẫn ở manual_discovery_queue hoặc report_crawls, không bị tự loại khỏi mẫu nghiên cứu. Ngày đầu/cuối giao dịch từ danh mục không được đồng nhất với ngày niêm yết/hủy niêm yết. Import chỉ thêm dữ liệu được reviewer xác nhận từng trường và không tự cấp ngày availability trong quá khứ.
