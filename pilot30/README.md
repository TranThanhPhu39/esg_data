# Pilot ESGDQ và kiệt quệ tài chính: 30 doanh nghiệp HOSE/HNX

**Ngày 22/10/2026 đã tải PDF thật cho đủ 30 doanh nghiệp, phủ 150/150 ô tài liệu ứng viên**: 60 BCTN 2023–2024 và 90 BCTC 2023–2025. Có 224 tệp PDF khác nhau, bao gồm các nguồn/phiên bản bổ sung. Mở từng PDF theo mã và năm tại [collection/collection_report.md](outputs/collection/collection_report.md); xem thêm [ma trận báo cáo](outputs/collection/coverage_matrix.csv) và [metadata PDF](outputs/collection/document_metadata.csv). Lô gồm 20 HOSE, 10 HNX, có doanh nghiệp hủy niêm yết; biến nền lấy từ nguồn dữ liệu thật. Đây là lô thu thập tạm thời, chưa thay cho mẫu nghiên cứu đã xác minh. Xem [hướng dẫn chạy lại và các nguồn bổ sung](docs/real_collection_guide.md).

Hệ thống kỹ thuật đã triển khai và được kiểm thử bằng dữ liệu **synthetic trong thư mục tạm của pytest**, đồng thời đã chạy thu thập trên dữ liệu thật. Các thống kê A–G và workbook nghiên cứu chính còn phản ánh **0 doanh nghiệp đã xác minh đủ điều kiện**, vì khung mẫu lịch sử, ngày sẵn có thông tin, đối chiếu PDF và thang ESGDQ chưa hoàn tất. Kết quả thu thập thật được báo cáo riêng tại mục I và `outputs/collection/`; không trộn dữ liệu ứng viên vào mẫu nghiên cứu đã duyệt.

**Thiết kế ESGDQ ngày 22/10/2026:** đã đặc tả [quy trình v1.0](docs/esgdq_v1/README.md), [32 tiêu chí và bộ lọc Việt–Anh](docs/esgdq_v1/criteria.md), [quy tắc áp dụng theo hoạt động](docs/esgdq_v1/applicability.md), [nguồn và giới hạn đối chiếu](docs/esgdq_v1/source_crosswalk.md), [biểu mẫu review](docs/esgdq_v1/review_forms.md). Chỉ số chính có 27 tiêu chí lõi, 5 tiêu chí bổ sung có điều kiện; điểm 0–4, mỗi trụ cột 1/3. Đây là đặc tả phương pháp cho bước 1–3, chưa thử gán nhãn/kiểm định bước 4 và **chưa tích hợp vào code**. YAML đang chạy vẫn là ba tiêu chí minh họa 0–2. Không coi tài liệu này là đã có điểm ESGDQ hoặc đã tái lập đầy đủ các thang đo gốc chưa đọc được toàn văn.

**OCR ngày 23/10/2026 đã hoàn tất lượt nhận dạng máy:** xử lý **224 PDF / 12.601 trang duy nhất**, liên kết đủ 30 doanh nghiệp. Có **9.442 trang OCR**, **3.159 trang dùng text gốc**, đã chọn bản thử sửa hướng cho **476 trang**. **226 trang có cờ cần kiểm tra** (186 độ tin cậy thấp, 40 ít/không có chữ); các trang khác cũng chưa được người đọc duyệt. Xem [báo cáo OCR](outputs/ocr/ocr_report.md), [mở text/PDF theo doanh nghiệp và năm](outputs/ocr/documents.md), [hướng dẫn tiếp tục/kiểm tra](docs/ocr_guide.md). Văn bản đầy đủ theo trang được giữ độc lập bộ lọc; chưa tự tạo điểm ESGDQ/FD hoặc thay cache/đầu vào của pipeline nghiên cứu chính.

**Bổ sung discovery:** đã khắc phục TLS HNX, kiểm chứng thật với **406 mã HOSE + 299 danh tính HNX + 4 dòng trên trang hủy niêm yết HNX**, tổng 709 mã ứng viên; đã dò 6 URL PDF từ IR ALTA. Kết quả nằm ở `outputs/discovery/`, chưa được duyệt/nhập thành mẫu nghiên cứu. HNX niêm yết mới có chi tiết 10 dòng đầu, các mã còn lại từ dropdown chưa xác minh trạng thái; chưa coi là đủ phân trang. Hướng dẫn ở [discovery_guide.md](docs/discovery_guide.md).

## Cài đặt và chạy

Python 3.11 trở lên, chạy từ thư mục chứa README này:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pilot30 init
python -m pilot30 run --dry-run
python -m pilot30 run --offline
python -m pytest -q
```

Trong workspace bàn giao, môi trường đã cài ở **thư mục cha** `.venv/`; có thể chạy trực tiếp bằng `..\.venv\Scripts\python.exe` thay cho `python` khi đứng trong `pilot30/`. Không cần tạo lại môi trường để kiểm tra bản bàn giao.

`--dry-run` chỉ đọc cấu hình/schema và in kế hoạch, không tải mạng, không sửa file. `--offline` chạy đầy đủ bằng PDF bổ sung thủ công hoặc cache; file chưa có được đưa vào hàng đợi. `run` thông thường được phép tải các URL đã xác minh trong manifest theo robots và điều kiện truy cập. Exit code 0 thể hiện thao tác phần mềm thành công; xem `pilot_complete` trong báo cáo để biết trạng thái dữ liệu.

Chạy từng bước:

```powershell
python -m pilot30 build-frame
python -m pilot30 select --n 30 --seed 42
python -m pilot30 download --offline
python -m pilot30 extract-financial
python -m pilot30 extract-esg
python -m pilot30 compute-fd
python -m pilot30 validate-time
python -m pilot30 audit
python -m pilot30 report
```

Đổi thư mục cấu hình/dữ liệu: `python -m pilot30 --project PATH run --offline`. Tăng mẫu bằng `sampling.yaml: n: 150` hoặc `run --n 150`. Tên output `pilot_30_companies.xlsx` giữ ổn định theo yêu cầu; số mẫu thực tế có trong bảng Selection và báo cáo.

## Nhập dữ liệu thật

Lệnh `init` tạo **9 CSV chỉ có header** (7 bảng nghiên cứu, discovery_seeds, discovery_reviews), không ghi đè file có sẵn. Có thể dùng `.xlsx` với cùng tên, dữ liệu nằm ở sheet đầu. Nếu cả CSV và XLSX cùng tồn tại thì **XLSX được ưu tiên**. Giữ nguyên các cột, dùng ngày ISO `YYYY-MM-DD`, dùng ticker nhất quán và trường `data_kind=real` chỉ cho dữ liệu thật.

1. `data/external/sample_frame.csv`: các trường doanh nghiệp–năm, tổng tài sản **đã quy đổi VND** và `financial_risk_proxy` là **ICR lịch sử**. `assets_available_date`, `risk_available_date`, `record_available_date` phải phản ánh ngày thông tin thực sự sẵn có. Khung mẫu chứa HOSE và HNX, kể cả doanh nghiệp hủy niêm yết, cảnh báo, kiểm soát và đình chỉ trong giai đoạn nghiên cứu. Giải quyết trùng ticker–năm/chuyển sàn trước khi nhập.
2. `industry_mapping.csv`: bảng ánh xạ phân ngành thống nhất; `is_financial=true` cho ngân hàng, bảo hiểm, chứng khoán và định chế tài chính khác; `false` chỉ sau khi xác minh. Mã ngành chưa có mapping được đưa ra kiểm tra, không tự đoán ngành.
3. `frame_provenance.csv`: mỗi ticker–năm–trường có đúng một nguồn, `verification_status=verified`, URL, trang nếu có và `available_date`. Có thể xác nhận giá trị trống của ngày hủy niêm yết hoặc report availability bằng nguồn xác minh thích hợp; để thiếu nguồn thì không đủ điều kiện. `size_group` được suy ra nên không cần nguồn nhập.
4. Đặt `sampling.yaml: selection_date` theo thiết kế nghiên cứu; không lấy ngày hiện tại làm ngày chọn mẫu mặc định. `historical_frame_complete=true` chỉ sau khi người nghiên cứu đối chiếu lịch sử niêm yết/hủy niêm yết. Các thông tin dùng chọn mẫu phải sẵn có không muộn hơn ngày chọn mẫu.
5. `report_manifest.csv`: mỗi phiên bản tài liệu có một dòng và ID ổn định (bỏ trống ID để hệ thống sinh). Nhập URL PDF chính xác, ticker, năm tài chính, loại báo cáo, scope, phiên bản và trạng thái kiểm toán. `source_verified=true` yêu cầu người nghiên cứu đã kiểm tra nguồn; `access_terms_reviewed=true` cần cho tải mạng. Ngày công bố chỉ được sử dụng khi `publication_date_verified=true` và có `publication_date_source_url`; không lấy ngày tải làm ngày công bố. Bổ sung file thủ công bằng `local_path` tương đối với thư mục project hoặc đường dẫn tuyệt đối. Tệp nguồn được sao chép, không bị sửa.
6. Đánh dấu đúng **một** BCTC kiểm toán `selected_for_analysis=true` cho mỗi doanh nghiệp–năm, ưu tiên `report_scope=consolidated`. BCTC riêng lẻ chỉ được chấp nhận khi `standalone_fallback_approved=true`. Không tự chọn báo cáo điều chỉnh mới nhất. Chọn rõ annual/sustainability/governance dùng cho ESG; mọi báo cáo được chọn đều được đưa vào kiểm tra thời gian.
7. Chạy tải và trích xuất. Kiểm tra `data/interim/financial_candidates.csv`, `esg_evidence.csv` và PDF gốc. Ghi quyết định vào `financial_reviews.csv`, `esg_reviews.csv`; xem [hướng dẫn review](docs/manual_review_guide.md). Chạy lại trích xuất và các bước phía sau để áp dụng review.
8. `predictions.csv`: ngày dự báo cho từng ticker–feature_fiscal_year. `target_period_start/end` dùng khi năm tài chính không theo năm dương lịch; để trống áp dụng giả định năm dương lịch được ghi trong báo cáo. Không dùng ngày công bố chưa biết để suy ra ngày dự báo.

Các nguồn công khai được ghi trong [source_inventory.md](docs/source_inventory.md). Crawler tự lấy ứng viên từ danh mục và dò URL, nhưng **không tự nhập ứng viên chưa review vào đầu vào nghiên cứu**; không coi danh mục hiện tại là khung mẫu lịch sử đầy đủ.

```powershell
python -m pilot30 discover-companies --timeout 12 --retries 0
python -m pilot30 discover-reports --tickers AAA,AAM --limit-companies 2
python -m pilot30 discover-reports --tickers ALT --start-url https://alta.com.vn/quan-he-co-dong/ --max-pages 12 --probe-pdfs
python -m pilot30 import-discovery
```

`import-discovery` chỉ nhập ứng viên có approval trong discovery_reviews; giữ nguyên bản ghi đầu vào đã có, sao lưu theo hash. Chọn rõ phiên bản báo cáo sử dụng sau import. Tự động khám phá có thể nối vào `run --discover`; `run --discover --dry-run` không tải mạng hoặc sửa file.

## Cách chọn mẫu

Chỉ sử dụng ứng viên được xác minh: HOSE/HNX, ngành phi tài chính, năm gốc và lịch sử niêm yết phù hợp. Tổng tài sản chia theo hai quantile của toàn bộ ứng viên hợp lệ, hoặc hai ngưỡng VND do người nghiên cứu cấu hình. Tổng tài sản bằng nhau có thể làm một nhóm quy mô trống; hệ thống ghi nhận thay vì chia ngẫu nhiên các giá trị bằng nhau.

Tầng kết hợp ngành × quy mô × proxy ICR lịch sử. Phân bổ trước nhằm bao phủ các nhóm ngành/quy mô/rủi ro, sau đó mức tối thiểu cho tầng và phần còn lại theo độ lệch so với tỷ lệ ứng viên. Nếu số chỗ không đủ, dùng thứ tự tầng ngẫu nhiên có seed và ghi điều chỉnh. Chọn ngẫu nhiên không hoàn lại trong tầng, sắp ticker trước khi lấy mẫu để kết quả không phụ thuộc thứ tự file nhập.

`selection_probability` là xác suất có điều kiện theo phân bổ tầng đã thực hiện. Không diễn giải thành xác suất chọn vô điều kiện khi việc ưu tiên tầng cũng ngẫu nhiên. Thiết kế pilot này cần người nghiên cứu phê duyệt trước suy luận thống kê. Không dùng FD tương lai, chất lượng ESG hay report availability để ưu tiên chọn mẫu.

## Trích xuất, điểm và nhãn

- PyMuPDF đọc text/bảng theo trang. Đầu ra tài chính là **ứng viên cần kiểm tra cột năm, mã chỉ tiêu và đơn vị**. Không tự chấp nhận giá trị nhiều cột, OCR hay số mâu thuẫn. Reviewer có thể nhập chỉ tiêu được đọc trực tiếp từ trang PDF mà bộ dò chưa tìm được.
- Chỉ giá trị đã duyệt đúng ID tài liệu, SHA-256, trang, năm cột, đơn vị, reviewer và thời điểm review mới dùng tính FD. Không đồng nhất chi phí tài chính với chi phí lãi vay.
- EBIT mặc định dùng giá trị công bố đã duyệt, hoặc PBT + chi phí lãi vay đã duyệt trong cùng báo cáo. Công thức và trang nguồn được lưu. EBIT âm, lãi vay dương cho ICR âm và FD=1. Lãi vay bằng 0, âm, thiếu hoặc EBIT thiếu không tự sinh nhãn.
- ESG dùng từ khóa Việt/Anh để tìm bằng chứng E/S/G. **Không tự chấm điểm từ khóa.** Rubric YAML mặc định là `provisional`. Điểm tổng chỉ có khi tất cả tiêu chí được review; điểm 0 yêu cầu xác nhận đã đọc toàn phạm vi và lý do không công bố. Không thấy từ khóa vẫn là `no_evidence_found`, không phải không công bố.
- Thiếu ngày công bố/ngày dự báo/ngày có thông tin nhãn là `unknown`. Dự báo giữa năm được ghi `within_year_forecast`; dự báo trước kỳ là `full_future_period`. Ngày chọn mẫu sau ngày dự báo, đặc trưng công bố sau dự báo, nhãn đã có hoặc kỳ kết quả đã kết thúc bị chặn về thời gian.

OCR tùy chọn:

```powershell
python -m pip install -e '.[ocr]'
```

Cần cài Tesseract và language data `vie`, `eng` trên máy; đặt `ocr_enabled: true` nếu muốn dùng nhánh OCR của pipeline chính. Nếu không có executable/ngôn ngữ hoặc OCR lỗi, ghi rõ trạng thái cần xử lý thủ công. Chế độ mặc định không yêu cầu OCR. Lô collection có [lượt text/OCR riêng ngày 23/10/2026](docs/ocr_guide.md), xem trạng thái trong `outputs/ocr/`. Lượt này gọi Tesseract trực tiếp, không cần wrapper pytesseract; chưa tự duyệt giá trị/điểm hoặc thay cache OCR của pipeline chính.

## Output và chạy lại

| File | Nội dung |
| --- | --- |
| `outputs/pilot_30_companies.xlsx` | Danh sách thực chọn, phân bổ, quy tắc, nguồn từng trường |
| `outputs/esgdq_pilot.xlsx` | Tổng điểm, tiêu chí, bằng chứng có trang và hash |
| `outputs/financial_distress_pilot.xlsx` | ICR/FD và dữ liệu tài chính nguồn |
| `outputs/pilot_summary.xlsx` | Chỉ tiêu chất lượng, phân bố, thiếu dữ liệu, nhóm FD, ước lượng mở rộng, review |
| `outputs/pilot_report.md` | Báo cáo A–G; trạng thái hoàn thành dữ liệu, giới hạn, phương pháp |
| `outputs/audit_metrics.json` | Chỉ tiêu máy đọc được; tỷ lệ không có mẫu số là null |
| `outputs/manual_report_queue.csv` | Báo cáo chưa tìm thấy hoặc chưa tải được |
| `outputs/financial_review_queue.csv` | Chỉ tiêu chưa thể chấp nhận |
| `outputs/manual_review_queue.csv` | Tài chính, ESG và thời gian cần kiểm tra |
| `outputs/pipeline.log`, `run_manifest.json` | Nhật ký và hash cấu hình/đầu vào |

Excel là **snapshot**, không phải mô hình công thức tự tính lại. Sửa review trong `data/external/`, rồi chạy lại CLI; sửa output không làm thay đổi dữ liệu đã chấp nhận. Không dùng workbook trống làm kết quả mẫu 30 doanh nghiệp.

PDF gốc lưu bất biến dưới tên SHA-256 trong `data/raw/`. Cache URL gắn phiên bản tài liệu, kiểm tra hash file trên đĩa, cache text gắn hash PDF và cấu hình OCR/bảng. `download --refresh` tải/nhập lại nguồn nhưng giữ các bản raw cũ; `expected_file_hash` có thể dùng để cố định chính xác bản tài liệu. Redirect được đưa vào hàng đợi để xác minh URL cuối; robots/access challenge không được vượt.

File review trong `data/external/` không bị ghi đè. Review tài chính gắn hash, ESG gắn evidence ID chứa hash và rubric version; đổi tài liệu sẽ làm review cũ mất hiệu lực. Checkpoint lưu trạng thái, thời gian, hash đầu vào và đầu ra; chặn xuất báo cáo khi bước trước đã cũ. Chạy `run` để tái tạo các bảng suy dẫn. Checkpoint hiện **không tự bỏ qua toàn bộ stage**; cache tránh tải lại và đọc PDF lại.

## Cấu trúc

```text
configs/                 6 YAML: project, sampling, financial variables, rubric, sources, discovery
data/external/           9 mẫu CSV/Excel do người nghiên cứu quản lý
data/raw/                PDF bất biến theo hash
data/interim/            metadata, text cache, candidates, evidence, checkpoint
data/processed/          frame, mẫu, tài chính, ESG, FD, temporal
src/pilot30/             module nghiệp vụ + HTTP/danh mục/URL discovery, common, CLI, entrypoints
tests/                   sampling, collection, financial, ESG/time, audit/CLI, integration
outputs/                 báo cáo và hàng đợi
docs/                    dictionary, methodology, manual review, sources, validation
```

Đã có adapter danh mục công khai HOSE và parser HNX, crawler website/IR/sitemap. TLS HNX đã sửa bằng xác thực chuỗi chứng chỉ native của Windows, giữ kiểm tra hostname và không tắt verification; xem [tls_fix.md](docs/tls_fix.md). Chưa tái dựng đầy đủ khung mẫu lịch sử/phân trang chi tiết HNX hoặc dò hết mọi website. Chưa có dữ liệu thị trường, mô hình LightGBM, kiểm định thang ESGDQ hay kết luận dự báo chính thức. Các quyết định còn mở ở [methodology_decisions.md](docs/methodology_decisions.md).
