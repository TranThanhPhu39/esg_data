# Thu thập dữ liệu thật cho 30 doanh nghiệp

Lô thu thập được lưu tại `outputs/collection/`. Đây là dữ liệu thật có PDF gốc, nguồn và hash, nhưng **chưa phải mẫu nghiên cứu đã xác nhận**. Các đầu vào `data/external/` chỉ nhận dữ liệu sau đối chiếu theo các quy tắc nghiên cứu hiện có.

## Chạy và tiếp tục

Từ workspace cha của `pilot30`, dùng Python trong `.venv`:

```powershell
.\.venv\Scripts\python.exe -m pilot30 --project pilot30 collect-materials --prepare
.\.venv\Scripts\python.exe -m pilot30 --project pilot30 collect-materials
.\.venv\Scripts\python.exe -m pilot30 --project pilot30 collect-materials --summary-only
.\.venv\Scripts\python.exe -m pilot30 --project pilot30 collect-materials --extract
```

`--prepare` tải snapshot nguồn và khóa danh sách lần đầu. Những lần sau giữ nguyên danh sách, không chọn lại theo khả năng tải báo cáo. Có thể tiếp tục một phần bằng `--tickers DDG,IDJ,PGT`. `--offline` chỉ dùng cache/file đã có. Không chạy hai tiến trình ghi cùng thư mục collection. Lượt thực tế dùng các shard riêng, hợp nhất theo ID khi tiến trình đã kết thúc.

## Lô thu thập và giới hạn chọn mẫu

- Đối chiếu danh tính từ danh mục HOSE/HNX với phân ngành ICB cấp 2 trong danh mục công khai Vietcap. Loại ngân hàng 8300, bảo hiểm 8500, dịch vụ tài chính 8700 và quỹ 8900. Bất động sản 8600 được giữ theo phạm vi doanh nghiệp phi tài chính.
- Nền tài chính 2023 lấy từ bộ dữ liệu Hugging Face phiên bản `v1.0.0`; bốn bảng Parquet được đối chiếu checksum của tác giả. Tổng tài sản, PBT và chi phí lãi vay giữ nguyên giá trị nguồn.
- Chi phí của nhà cung cấp được trình bày dưới dạng âm. ICR ứng viên dùng PBT cộng **độ lớn chi phí lãi vay**, chia độ lớn đó. Chỉ đổi dấu chi phí nguồn âm. Số 0, số dương bất thường hoặc thiếu để Unknown. Không dùng chỉ tiêu EBIT có sẵn của nhà cung cấp vì định nghĩa có thể khác PBT + lãi vay.
- Chia tercile quy mô trên pool có tài sản 2023 dương. Lần lượt ưu tiên bổ sung nhóm ngành/quy mô/rủi ro chưa có, sau đó tầng chưa có, phá hòa bằng hash seed 42 + ticker. Phân bổ lô: 20 HOSE, 9 HNX và 1 mã hủy niêm yết HNX quan sát được. Lưu đầy đủ pool, tầng, input hashes và quy tắc tại `cohort_design.json`.
- Không dùng FD 2024/2025, điểm ESG hoặc khả năng có báo cáo để chọn lại. Nhóm Unknown ICR được giữ, không bị coi là lành mạnh.
- Dữ liệu nhà cung cấp có thể gán sàn hiện tại cho các năm trước: đã loại các trường hợp có ngày niêm yết/giao dịch đầu tiên sau năm gốc trong nguồn sàn, ví dụ BSR. Chỉ mục ban đầu bị bác bỏ được giữ trong các file `collection_cohort_rejected_*.csv`; chưa dùng để phân tích.
- Khung hủy niêm yết lịch sử vẫn chưa đầy đủ. Phân ngành, đơn vị, scope và ngày thông tin nền thực sự sẵn có chưa được xác minh từng doanh nghiệp. Không diễn giải lô này thành mẫu đại diện hoặc thiết kế dự báo ngoài mẫu đã hợp lệ.

## Thứ tự nguồn

1. HOSE: API BCTC và BCTN, danh sách tin liên quan, URL tệp đính kèm công khai. Endpoint được quan sát từ mã JavaScript chính thức của HOSE. Không dùng token hay đăng nhập.
2. HNX: form tra cứu báo cáo định kỳ và popup tệp đính kèm công khai. Request POST ở đây chỉ đọc danh mục, không gửi công bố hay thay đổi dữ liệu.
3. Website doanh nghiệp và các bản sao công bố tại 24HMoney/CafeF. Nhãn loại báo cáo trên cổng thứ cấp chỉ là ứng viên, phải đối chiếu PDF.
4. Kho BCTN Zenodo: chỉ mục toàn bộ tài liệu, chọn đúng ticker–năm, tải byte range trong ZIP64 và kiểm tra SHA-256 từng PDF với chỉ mục tác giả. Nếu server không hỗ trợ Range, dừng để tránh tải cả ZIP khoảng 60,8 GB. Nếu không có tài liệu trong chỉ mục, tiếp tục tìm nguồn doanh nghiệp; không tạo URL giả định.

Mọi HTTP sử dụng TLS xác minh, robots và giới hạn tốc độ. Trong lượt chạy, `owa.hnx.vn/robots.txt` trả 403: chỉ mục HNX vẫn đọc được, nhưng PDF từ origin này được ghi thất bại và chuyển nguồn. Không bỏ xác minh TLS/robots.

## Đọc kết quả

| Tệp | Nội dung |
| --- | --- |
| `collection_cohort.csv` | 30 mã dùng thu thập, ngành và biến nền ứng viên |
| `collection_candidate_pool.csv` | Toàn pool được xét trước tra cứu báo cáo |
| `report_candidates.csv` | URL, loại/năm/scope ứng viên, snapshot nguồn, thành viên trong ZIP |
| `document_metadata.csv` | PDF tải thật, đường dẫn, SHA-256, số trang và lỗi |
| `coverage_matrix.csv` | 150 ô cần có: 60 BCTN 2023/2024 và 90 BCTC 2023–2025 |
| `missing_reports.csv` | Ô còn thiếu tài liệu tải được |
| `collection_status.json` | Số lượng thực tế có thể đọc bằng máy |
| `supplemental_sources.csv`, `request_ledger.json` | Nguồn phiên bản cố định, thời điểm tải, hash và request |
| `pdf_extraction_status.csv` | Khả năng đọc text/OCR, gợi ý audit/scope chờ kiểm tra |
| `financial_candidates.csv`, `esg_evidence.csv` | Dòng tài chính và bằng chứng ESG có trang/hash |
| `secondary_financial_panel.csv` | Số liệu nguồn thứ cấp và ICR/FD **ứng viên**, chưa đối chiếu PDF |

150 ô thu thập là nhu cầu theo vai trò tài liệu: BCTN cho năm đặc trưng, BCTC cho cả năm đặc trưng và nhãn. Các kiểm tra nghiên cứu chính A–G vẫn áp dụng cấu hình riêng của pipeline; không dùng chỉ số tải đủ ô để tuyên bố pilot hoàn tất.

`downloaded` nghĩa là tệp qua kiểm tra định dạng PDF, số trang, mã hash và kiểm tra checksum nếu có. Nó chưa chứng minh nội dung đúng năm, hợp nhất, có kiểm toán hay đủ báo cáo. Một PDF thông báo chỉ chứa link cũng có thể qua bước định dạng; `pdf_extraction_status` và đối chiếu nội dung phải phát hiện trước khi chấp nhận. Không lấy ngày tải, timestamp `publishFrom` của danh mục BCTC hay ngày ký kiểm toán làm ngày công bố.

Một số doanh nghiệp có niên độ khác năm dương lịch, như SFC và CMG; phải xác minh kỳ báo cáo và ngày dự báo trước khi ghép t với t+1. Không tự chấm ESGDQ bằng tần suất từ khóa. Không dùng nhãn FD ứng viên ở dữ liệu thứ cấp như nhãn nghiên cứu đã duyệt.

## Bổ sung trực tiếp từ website doanh nghiệp

Lượt tiếp tục ngày 22/10/2026 kiểm tra các công văn trên sàn: nhiều tệp chỉ có 1–2 trang, phần nội dung là ảnh và không có hyperlink có thể đọc bằng text. Không tính các công văn này là BCTN đầy đủ. Các trang chính thức dưới đây cung cấp bản báo cáo trực tiếp; URL đích, snapshot và hash tệp được ghi trong metadata:

- [CHP — quan hệ cổ đông](https://chp.vn/QuanHeCoDong.aspx): mục BCTN 2023 và BCTN 2024, phân biệt với tài liệu đại hội cổ đông thường niên.
- [SABECO — BCTN 2023](https://www.sabeco.com.vn/en-US/2023-9), [BCTN 2024 tiếng Việt](https://sabeco.com.vn/2024-8) và [tiếng Anh](https://sabeco.com.vn/en-US/2024-9).
- [Petrolimex — BCTN 2024](https://www.petrolimex.com.vn/bctn-2024.html): liên kết “Tải báo cáo PDF”.
- [Nafoods — kho BCTN](https://www.nafoods.com/shareholders-relations/annual-reports/): liên kết BCTN 2023. Ngày trong thư mục upload không được coi là ngày công bố lịch sử của bản PDF.

Parser loại ngày đầy đủ như `(16/4/2025)` khỏi phép suy năm tài chính, nhưng giữ nguyên tiêu đề gốc làm bằng chứng. Mâu thuẫn năm báo cáo thực sự giữa tiêu đề và tên tệp vẫn bị chặn. Đây không phải bước xác minh ngày công bố cho OOS.

Đã hoàn tất thu thập 150/150 ô ngày 22/10/2026. Hai PDF NAF 2023 và SAB 2024 vượt giới hạn mặc định 100 MiB; lượt bổ sung chỉ tăng giới hạn cho đúng các tệp này, không tăng giới hạn ZIP. SAB 2024 được tải bằng đoạn 1 MiB, cache từng đoạn và `If-Match` với ETag mạnh; chỉ chấp nhận HTTP 206, đúng Content-Range/kích thước/ETag. Dạng Range lấy đuôi tệp bị máy chủ bỏ qua đã bị từ chối. Kiểm tra SHA-256 toàn tệp và đọc số trang PDF thực hiện sau khi ghép xong. Các helper tái lập lượt bổ sung ở `.qa/fill_official_annual_gaps.py`, `.qa/fill_chp_annual.py`, `.qa/fill_naf_annual.py`, `.qa/fill_sab_ranges.py` từ thư mục cha project; sau đó chạy `.qa/finalize_material_collection.py`. Lệnh CLI `collect-materials` tiếp tục dùng các tệp đã xác nhận hash trong cache.

Lượt đối chiếu checkpoint đã khôi phục các dòng inventory từng bị helper cũ ghi thiếu khi lọc tạm danh sách, bằng cách lấy nguyên các trường nguồn trong metadata và shard, không dựng URL mới. API `download(..., document_ids=...)` hiện lọc riêng lượt tải và giữ toàn bộ inventory trong mọi checkpoint. Tệp NAF 2022 từng bị helper gắn nhầm 2023 do ngày đăng đã được chuyển sang các bảng `*_rejected_wrong_fiscal_year.csv`; không dùng cho coverage hoặc trích xuất nghiên cứu.

## Nguồn nghiên cứu, thư viện và trích dẫn

- Ngo, P. T. (2026), *Vietnam Listed Companies Annual Reports PDF Dataset, 2000–2025*, v1.0.0, [Zenodo DOI 10.5281/zenodo.20949551](https://doi.org/10.5281/zenodo.20949551), [repository và giấy phép CC BY 4.0](https://github.com/thanhnp-uel/vietnam-listed-companies-annual-reports). Giữ PDF nguyên bản, không sửa; chỉ tạo bảng chỉ mục/trích xuất cục bộ.
- [Vietnam Listed Companies Financial Statements, revision v1.0.0](https://huggingface.co/datasets/thanhnp-uel/vietnam-listed-companies-financial-statements/tree/v1.0.0). Đã tải công khai bốn bảng và checksum. Dataset card phiên bản đã lưu ghi quyền phân phối chưa được cấp; tài liệu PyPI mới mô tả khác. Vì vậy không suy ra quyền tái phân phối bộ dữ liệu, chỉ giữ dữ liệu trong workspace phục vụ đối chiếu nghiên cứu. Không cần đăng nhập hoặc tìm token.
- [vnfinancialdata 0.1.2](https://pypi.org/project/vnfinancialdata/0.1.2/) dùng để tìm nguồn và schema; không cài thư viện hoặc thực thi mã của gói. Đọc Parquet trực tiếp bằng PyArrow.
- [Vnstock](https://github.com/thinh-vu/vnstock): tham khảo endpoint danh mục Vietcap và sơ đồ phân ngành. Không cài Vnstock, không áp dụng cơ chế đăng nhập/API key của phiên bản mới.
- [vn-annual-report-miner](https://github.com/Tumiqa/vn-annual-report-miner): nguồn phát hiện kho BCTN và thư viện tài chính bổ sung, không chạy mã repository.
- [vn-bank-bctc-downloader](https://github.com/LamNg99/vn-bank-bctc-downloader): tham khảo endpoint danh mục CafeF và `Quarter=5`. Chỉ dùng cách đọc danh mục cho doanh nghiệp trong lô, không dùng danh sách ngân hàng hay cơ chế thử đổi hostname CDN.
- Tran et al. (2023), [Examining financial distress of the Vietnamese listed firms using accounting-based models](https://doi.org/10.1371/journal.pone.0284451): tham khảo phương pháp ICR. Bài báo dùng dữ liệu Eikon giai đoạn 2012–2021, không cung cấp dữ liệu mở thay cho 2023–2025; không nhập số liệu từ kết quả bài báo vào pilot.

### Trích xuất staging theo mã và tái sử dụng OCR

`collect-materials --extract --tickers AAM` ghi kết quả riêng vào
`outputs/collection/by_tickers/AAM/`. Bỏ `--tickers` để xuất tổng hợp.

Thêm `--use-ocr` để dùng corpus batch đã tổng hợp cho các trang thiếu lớp chữ
gốc. Các trang lỗi hoặc có độ tin cậy thấp vẫn cần đối chiếu và được giữ trong
báo cáo OCR. Ứng viên dùng batch OCR có `extraction_method=tesseract_batch`
và vẫn cần kiểm tra trên PDF gốc.

Nếu thiếu bảng quan sát tài chính thứ cấp, xem `secondary_financial_status`
trong `extraction_status.json`. Panel có tiêu đề cột và không có dòng dữ liệu
khi nguồn chưa có. `collect-materials --prepare` chuẩn bị bảng quan sát từ
Parquet đã đối chiếu checksum, kể cả khi cohort đã tồn tại.
