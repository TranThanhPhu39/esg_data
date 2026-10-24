# Tự động tìm doanh nghiệp và URL báo cáo

Đã bổ sung code chạy thật, không chỉ mẫu cấu hình. Luồng mới gồm:

`Nguồn công khai → snapshot HTTP → ứng viên doanh nghiệp → website/IR → trang báo cáo/PDF → review → nhập vào pipeline`

**Discovery không phải chọn mẫu nghiên cứu.** Không thay khung mẫu lịch sử bằng danh sách hiện tại; không tự tạo tài sản, ICR lịch sử, ngành chuẩn, ngày thông tin sẵn có hoặc ngày công bố.

## Chạy nhanh

Từ thư mục project `pilot30/`, dùng Python môi trường đã cài (trong workspace này có thể thay `python` bằng `..\.venv\Scripts\python.exe`):

```powershell
python -m pip install -e '.[test]'
python -m pilot30 init
python -m pilot30 discover-companies --timeout 12 --retries 0
python -m pilot30 discover-reports --tickers AAA,AAM --limit-companies 2
```

`discover-reports` dùng website/profile đã tìm được từ danh mục. Nếu đã có mẫu chọn chính thức thì mặc định dò các mã đã chọn. Khi chưa có mẫu, nó dò tối đa `max_companies` ứng viên theo ticker; thứ tự này chỉ để giới hạn workload, **không phải quy tắc chọn 30 doanh nghiệp**.

```powershell
# Gộp hai bước; mặc định có giới hạn trang, độ sâu, tổng request.
python -m pilot30 discover --limit-companies 5

# Chỉ một nguồn danh mục; có thể lặp --source.
python -m pilot30 discover-companies --source hose_directory --max-pages 30

# Dò trực tiếp một trang IR đã biết, không cần nhập trước từng URL PDF.
python -m pilot30 discover-reports --tickers ALT --start-url https://alta.com.vn/quan-he-co-dong/ --max-pages 12 --probe-pdfs

# Tái lập từ snapshot đã tải, không dùng mạng.
python -m pilot30 discover-reports --offline --tickers ALT --start-url https://alta.com.vn/quan-he-co-dong/ --max-pages 12 --probe-pdfs

# Nối tùy chọn vào run: danh mục trước build-frame; URL sau select.
python -m pilot30 run --discover
python -m pilot30 run --discover --dry-run
```

`--start-url` yêu cầu đúng một ticker để tránh gán cùng website cho nhiều doanh nghiệp. `--probe-pdfs` chỉ kiểm tra tối đa 4096 byte đầu và header PDF, **không tải đủ tài liệu, không tạo full-file hash và không xác minh nội dung/năm/kiểm toán**. Tải đầy đủ vẫn do `report_collector` thực hiện sau khi metadata được review.

## Nguồn danh mục

Cấu hình ở `configs/discovery.yaml`:

- `hose_directory`: API GET công khai mà JavaScript chính thức HOSE đang gọi. Endpoint và mã ngôn ngữ được quan sát từ `https://www.hsx.vn/static/js/main.d430e296.js`; không sử dụng token, đăng nhập hoặc header xác thực. Adapter đọc `data.list`, đối chiếu `data.paging.totalCount`, phân trang pageIndex/pageSize. API có thể thay đổi; schema thay đổi sẽ tạo lỗi thay vì trả danh sách giả định.
- `hnx_listed`: parser bảng HTML và danh sách chọn mã trên trang cổ phiếu niêm yết chính thức HNX.
- `hnx_delisted`: parser bảng cổ phiếu hủy niêm yết. Ngày giao dịch cuối được lưu **last_trading_date**, không bị đổi thành ngày hủy niêm yết. Tương tự, ngày giao dịch đầu không tự đổi thành listing_date.

Adapter bảng HTML chỉ xác nhận đủ phân trang nếu có tổng số bản ghi và đủ mã từ bảng chi tiết; dropdown không thay thế phân trang. JavaScript-only/trang rỗng/lỗi schema được ghi riêng. Mã chỉ thấy trong dropdown mang listing_status=directory_identity_unconfirmed. Trang hủy niêm yết dùng lại dropdown doanh nghiệp hiện tại nên hoàn toàn không lấy dropdown đó làm bằng chứng hủy niêm yết. Kể cả tải đủ danh mục hiện tại, historical_frame_complete vẫn false.

Adapter JSON có thể cấu hình thêm nguồn công khai thực sự đã quan sát, qua `records_path`, `columns`, `total_path`, `date_formats`, `pagination`, `allowed_hosts`. Không tự đoán endpoint riêng tư hoặc cách xác thực. Các epoch âm/sentinel để trống. Website thiếu scheme trong nguồn được thử như ứng viên HTTPS; chỉ fetch thành công với chứng chỉ hợp lệ mới chứng minh khả năng truy cập. Giá trị HTTP nguyên gốc có trong field_evidence, không được tự coi HTTPS đã xác minh.

Chưa dùng `financial_sector_hint` để tự quyết định ngành tài chính: đó chỉ là cờ theo tên/ngành thô. Danh mục discovery có thể chứa ngân hàng/chứng khoán/bảo hiểm; bước build-frame vẫn yêu cầu mapping ngành có nguồn trước khi loại/chọn ứng viên.

## Dò URL từ website doanh nghiệp

Crawler lấy website/profile trong danh mục; nếu profile có link Website thì tiếp tục sang website doanh nghiệp đó. Từ homepage/IR, nó ưu tiên liên kết báo cáo, quan hệ cổ đông, công bố thông tin, năm cần nghiên cứu, trang tiếp theo và sitemap được khai báo trong robots.txt. Hỗ trợ anchor PDF, iframe/embed/object PDF và link PDF bên trong viewer có tham số url/file.

Phạm vi HTML giữ trong các host của issuer/profile/seed; không đi theo tin bên ngoài tùy ý. Link PDF ngoài host (ví dụ CDN) được lưu như bằng chứng nguồn và chỉ được probe đúng link đó nếu bật tùy chọn; không mở rộng toàn bộ CDN vào hàng đợi HTML. HTTPS redirect chỉ theo các host đã cho phép, và robots được kiểm tra lại ở đích. Không tắt TLS verification.

Bổ sung seed nếu doanh nghiệp không có website trong danh mục, hoặc IR nằm trên host riêng:

`data/external/discovery_seeds.csv` gồm ticker, seed_url, allowed_attachment_hosts (cách bằng `;`), identity_source_url, notes. URL seed do researcher cung cấp vẫn chỉ là ngữ cảnh gán mã, không phải xác minh công ty tự động. Nếu có XLSX cùng tên thì sheet đầu được ưu tiên như các đầu vào khác.

Phân loại dựa trên tiêu đề và filename: annual, sustainability, governance, audited_financial, financial_unconfirmed, interim_financial hoặc governance_interim. Báo cáo quý/bán niên không được tự coi là BCTC kiểm toán năm. Năm lấy từ tiêu đề/filename rõ ràng, **không lấy năm thư mục upload, ngày công bố hoặc ngày crawl làm năm tài chính**; nhiều năm hoặc title/filename mâu thuẫn để trống. Thời gian bài viết chỉ lấy từ time datetime hoặc meta article:published_time, lưu bằng chứng và giữ unverified.

Cùng URL PDF trong một doanh nghiệp chỉ đếm một lần. Nếu được gắn vào nhiều trang có loại/kỳ/scope mâu thuẫn, lưu `conflicts` và toàn bộ `alternate_evidence`; loại báo cáo thành ambiguous hoặc giá trị tương ứng để trống/unknown. Một trong sáu URL thử trên ALTA có ngữ cảnh trang năm/quý và hợp nhất/riêng không thống nhất, đã được đưa ra kiểm tra thay vì tự chọn loại.

## Đầu ra và cache

| File trong `outputs/discovery/` | Nội dung |
| --- | --- |
| company_candidates.csv | Mã, tên, sàn, website/profile, ngành thô, ngày nguồn cung cấp, nguồn, hash snapshot, phương pháp parser |
| company_sources.csv | Thành công/lỗi theo nguồn; tổng trang/bản ghi, độ đầy đủ phân trang, lý do TLS/robots/schema/budget |
| sample_frame_draft.csv | Bản nháp theo schema frame; tài sản/proxy/ngày availability còn trống |
| frame_provenance_draft.csv | Nguồn từng trường quan sát được, trạng thái candidate |
| report_candidates.csv | URL PDF, ticker ngữ cảnh, loại/năm/scope gợi ý, bằng chứng ngày, trạng thái probe |
| report_crawls.csv | Tình trạng và số trang/URL theo từng doanh nghiệp |
| report_manifest_draft.csv | Bản nháp manifest; source_verified/audited/publication_date_verified/selected_for_analysis đều false |
| manual_discovery_queue.csv | Chưa tìm được URL hoặc còn lỗi/budget khiến phạm vi dò chưa hoàn chỉnh; không suy ra không công bố |
| companies_requests.csv, reports_requests.csv | URL truy cập, cache, status, lỗi, hash response và thời gian |
| companies_status.json, reports_status.json | Tóm tắt lượt chạy; research_inputs_modified=false |

`data/interim/discovery/http/` lưu snapshot bất biến theo SHA-256, cache URL, thời điểm retrieval. Hash này là hash HTML/JSON hoặc đoạn PDF probe, không thay hash PDF đầy đủ. TTL mặc định 24h; offline có thể dùng snapshot cũ và giữ retrieval timestamp gốc. `--refresh` tải lại nhưng giữ snapshot cũ. Các `*_history.csv` giữ quan sát qua các lượt chạy; file không có hậu tố history là view của lượt gần nhất.

Giới hạn mặc định: 250 GET giao dịch logic (không tính riêng các lần retry), 30 trang/nguồn, 18 trang/doanh nghiệp, độ sâu 3, tối đa 30 doanh nghiệp, 5MB HTML, 3 sitemap/doanh nghiệp. Robots, rate limiting, retry và timeout áp dụng cho fetch; lỗi được ghi riêng. Có thể tăng bằng cấu hình khi mở rộng. Không crawl search engine hay sử dụng API key bên ngoài.

## Đưa dữ liệu đã kiểm tra vào pipeline

Discovery không tự sửa sample_frame, frame_provenance hay report_manifest. Có hai cách: ghép các draft vào đầu vào chính thức bằng công cụ hiện có; hoặc dùng `import-discovery` với `data/external/discovery_reviews.csv`.

Review gồm:

- candidate_type: company hoặc report; candidate_id lấy đúng từ bảng latest tương ứng.
- status=approved; reviewer, reviewed_at ISO; confirmed_fields là tên trường đã xác nhận, cách bằng `;`.
- overrides_json là JSON object để sửa rõ trường cần thiết; notes lưu giải thích. Khi dùng CSV, để trình soạn CSV/Excel xử lý dấu ngoặc kép.

Với company, tối thiểu xác nhận `ticker;company_name;exchange`. Chỉ xác nhận các trường danh mục; tài sản, ICR và ngày availability phải bổ sung bằng nguồn tài chính riêng. Những available_date lịch sử trong provenance **vẫn để trống**, không lấy ngày crawl làm ngày quá khứ; researcher phải xác minh trước khi build-frame coi hợp lệ.

Với report, tối thiểu xác nhận `ticker;document_type;fiscal_year;source_url;access_terms_reviewed`. Nếu muốn xác nhận kiểm toán, thêm audited và kiểm tra PDF gốc. Chỉ bật publication_date_verified khi cả publication_date và publication_date_source_url được xác nhận. interim/unconfirmed phải được xử lý về đúng loại năm trước nhập. `selected_for_analysis` luôn false sau import; researcher phải chọn phiên bản/phạm vi sử dụng một cách rõ ràng, không tự chọn bản mới nhất.

```powershell
python -m pilot30 import-discovery
```

Lệnh kiểm tra toàn bộ approval trước khi ghi; sao lưu CSV đầu vào theo hash; chỉ thêm khóa chưa tồn tại. **Không ghi đè bản ghi thủ công/đã review**, không tự cập nhật các ô đã có. Khóa đã tồn tại phải chỉnh trong đầu vào có thẩm quyền. Import lặp không tạo bản ghi trùng. Nếu đầu vào chính thức là XLSX, lệnh yêu cầu ghép draft thủ công để giữ nguyên workbook; không âm thầm ghi vào CSV bị XLSX che.

Sau import, hoàn thiện phân ngành/tài sản/proxy/ngày availability, lịch dự báo và phiên bản báo cáo theo các tài liệu phương pháp, rồi chạy lại pipeline. Discovery không làm thay đổi yêu cầu chống look-ahead bias hoặc tiêu chí hoàn thành pilot.

## Kiểm chứng nguồn thật trong bản bàn giao

Ngày 2026-10-21, đã chạy danh mục HOSE: **406 mã ứng viên, 14 trang**, khớp tổng API ở thời điểm truy cập. Đây là snapshot danh mục, chưa phải 406 doanh nghiệp phi tài chính đủ điều kiện nghiên cứu lịch sử.

Đã dò website ALTA từ `https://alta.com.vn/quan-he-co-dong/` với budget 12 trang: **6 URL PDF**, probe thành công cả 6; có báo cáo thường niên 2023/2024/2025 và các tài liệu tài chính cần xác minh loại/kỳ/scope. Đã chạy lại offline từ cache với 0 giao dịch mạng. Không tự chọn ALTA làm doanh nghiệp trong mẫu 30.

TLS HNX đã được khắc phục: dùng truststore.SSLContext và kho chứng chỉ Windows để dựng chuỗi còn thiếu, vẫn CERT_REQUIRED và check_hostname=true. Chạy --refresh bằng mạng thật đã đọc được hai trang HNX. Nguồn hiện cho 299 danh tính HNX (10 dòng bảng chi tiết, còn lại dropdown chưa xác minh trạng thái) và 4 dòng bảng hủy niêm yết trong trang hiện tại. Tổng cùng HOSE là 709 mã. Không coi đã tái dựng đủ lịch sử hủy niêm yết hoặc đủ phân trang chi tiết HNX.

`data_sources.yaml` có tls_backend: auto/system/certifi và ca_bundle tùy chọn. Auto dùng native store trên Windows/macOS, certifi trên Linux; cả discovery và collector dùng chung transport. Không inject SSL toàn tiến trình, không sửa root store hoặc thêm chứng chỉ tùy tiện. Xem tls_fix.md cho bằng chứng và giới hạn theo nền tảng.
