# Hướng dẫn thu thập báo cáo và OCR theo từng lô

Tài liệu dành cho thành viên phụ trách một nhóm mã trong danh sách 150 doanh nghiệp. Các lệnh dưới đây dùng **PowerShell trên Windows** và bản mã nguồn GitHub trên nhánh `main`.

Với mỗi doanh nghiệp được giao, code tìm **BCTN năm tài chính 2023–2024** và **BCTC năm tài chính 2023–2025**, theo phạm vi pilot đang cấu hình. Cột năm là kỳ tài chính. Chẳng hạn, BCTN năm 2024 có thể được công bố trong năm 2025. Đầu ra của lô gồm PDF, chỉ mục nguồn, văn bản theo trang và danh sách trường hợp cần rà.

## 1. Nhận danh sách và tạo bản clone riêng

- Nhận tệp `collection_cohort.csv` của danh sách 150 mã và danh sách mã được giao từ người điều phối. Khi bàn giao README, gửi kèm CSV danh sách 150 mã (`pilot30/outputs/collection_150/collection_cohort.csv`) từ máy chuẩn bị dữ liệu.
- Nếu có, nhận thêm tệp `zenodo_file_index.csv` để dùng kho BCTN bổ sung và các PDF đã đối chiếu dành cho mã trùng pilot. Với PDF đã có, nhận cả dòng metadata tương ứng để giữ đúng SHA-256 và đường dẫn.
- Mỗi người chạy trong **bản clone riêng** trên ổ đĩa cục bộ. Nếu cùng phụ trách nhiều lô, dùng một bản clone riêng cho mỗi lô để các tiến trình ghi vào thư mục khác nhau.

Mở PowerShell ở thư mục bạn muốn đặt bản clone. Chạy các lệnh sau một lần.

```powershell
git clone https://github.com/TranThanhPhu39/esg_data.git esg_data_lo_cua_toi
Set-Location .\esg_data_lo_cua_toi
git rev-parse HEAD
```

Ghi lại mã commit ở dòng cuối để bàn giao cùng kết quả. Các bước tiếp theo đều chạy tại **thư mục gốc của bản clone**, nơi có thư mục `pilot30`.

## 2. Cài Python và Tesseract

### Python

Cài Git và Python **3.12 64-bit**. Khai báo đường dẫn Python của môi trường ảo ngay trong PowerShell để dùng lại ở các bước sau.

```powershell
py -3.12 -m venv .venv
$Python = ".\.venv\Scripts\python.exe"
& $Python -m pip install -e ".\pilot30[ocr]"
& $Python --version
& $Python -X utf8 -m pilot30 --project pilot30 collect-materials --help
& $Python -X utf8 -m pilot30.ocr_batch --help
& $Python -X utf8 -m pilot30.ocr_repair --help
```

Lệnh cài đặt cần Internet. Nếu máy chỉ có Python 3.11, dùng `py -3.11 -m venv .venv` ở dòng đầu. Nếu mở PowerShell mới, quay lại thư mục gốc của bản clone và gán lại biến `$Python`.

### Tesseract

Cài Tesseract 5 cho Windows. Cài dữ liệu tiếng Việt và tiếng Anh trong bộ cài hoặc bổ sung các tệp `vie.traineddata` và `eng.traineddata` vào thư mục `tessdata` của Tesseract. [Hướng dẫn cài Tesseract trên Windows](https://tesseract-ocr.github.io/tessdoc/Installation.html#windows) · [Dữ liệu tiếng Việt chính thức](https://github.com/tesseract-ocr/tessdata_fast/blob/main/vie.traineddata) · [Dữ liệu tiếng Anh chính thức](https://github.com/tesseract-ocr/tessdata_fast/blob/main/eng.traineddata)

```powershell
$Tesseract = "C:\Program Files\Tesseract-OCR\tesseract.exe"
& $Tesseract --version
& $Tesseract --list-langs
```

Đổi `$Tesseract` theo vị trí cài nếu khác đường dẫn trên. Kết quả `--list-langs` phải có `vie`, `eng` và `osd` (tệp `osd.traineddata` để nhận diện hướng chữ). Mỗi nhóm nên dùng cùng phiên bản Tesseract và bộ dữ liệu ngôn ngữ. Lần chạy lưu thông tin này trong `run_manifest.json`.

## 3. Tạo đầu vào chỉ chứa mã được giao

Đoạn lệnh dưới đây hỏi đường dẫn tới tệp 150 mã và danh sách mã của bạn, sau đó tạo `pilot30/outputs/collection/collection_cohort.csv` chứa đúng lô được giao. Nhập các mã cách nhau bằng dấu phẩy, ví dụ `AAM,CLL,TMB` nếu cả ba mã được giao cho bạn.

```powershell
$RosterPath = (Read-Host "Duong dan toi tep CSV danh sach 150 ma").Trim('"')
$Tickers = @((Read-Host "Nhap cac ma duoc giao, cach nhau bang dau phay") -split ',' |
    ForEach-Object { $_.Trim().ToUpperInvariant() } |
    Where-Object { $_ })

if ($Tickers.Count -eq 0) { throw "Ban chua nhap ma duoc giao." }
if (($Tickers | Sort-Object -Unique | Measure-Object).Count -ne $Tickers.Count) {
    throw "Danh sach ma vua nhap co ma lap."
}

$Roster = @(Import-Csv -LiteralPath $RosterPath -Encoding UTF8 -ErrorAction Stop)
$Assigned = @($Roster | Where-Object { $Tickers -contains $_.ticker })
$Missing = @($Tickers | Where-Object { $Assigned.ticker -notcontains $_ })
if ($Missing.Count -gt 0) { throw "Ma khong co trong danh sach chung: $($Missing -join ', ')" }
if ($Assigned.Count -ne $Tickers.Count) { throw "Kiem tra ma lap trong tep danh sach chung." }

$CollectionDir = ".\pilot30\outputs\collection"
$CohortPath = Join-Path $CollectionDir "collection_cohort.csv"
if (Test-Path -LiteralPath $CohortPath) {
    throw "Da co danh sach cua lo nay. Dung tiep lo cu hoac tao ban clone rieng cho lo moi."
}
New-Item -ItemType Directory -Path $CollectionDir -Force | Out-Null
$Assigned | Export-Csv -LiteralPath $CohortPath -NoTypeInformation -Encoding UTF8
$Assigned | Select-Object ticker, company_name, exchange
```

Kiểm tra bảng vừa in có đủ mã được giao. Giữ nguyên các cột của tệp chung, đặc biệt là `exchange` và `field_evidence`, vì code dùng ID trong `field_evidence` để tra HOSE. Lệnh `--prepare` là bước tạo mẫu pilot 30 mã. Với lô 150 mã, dùng CSV đã chia ở trên.

Nếu được cấp `zenodo_file_index.csv`, đặt tại `pilot30/data/raw/supplemental/zenodo_file_index.csv`. Tệp chỉ mục giúp code tìm BCTN còn thiếu từ kho bổ sung. Các nguồn sàn và nguồn khác vẫn chạy khi thiếu chỉ mục.

Nếu được cấp PDF dùng lại, giữ đường dẫn tương đối `data/raw/…` và dòng metadata do người điều phối chuẩn bị riêng cho lô. Với lô đã phát sinh metadata, gửi người điều phối thông tin về tệp bổ sung để gộp theo `document_id` và SHA-256 trước khi chạy tiếp.

## 4. Thu thập PDF

Đọc mã từ CSV của lô để khôi phục lệnh khi quay lại làm việc. Khi chạy lần đầu, thử một mã trước.

```powershell
$Python = ".\.venv\Scripts\python.exe"
$CohortPath = ".\pilot30\outputs\collection\collection_cohort.csv"
$Tickers = @((Import-Csv -LiteralPath $CohortPath -Encoding UTF8 -ErrorAction Stop).ticker)
if ($Tickers.Count -eq 0 -or -not $Tickers[0]) { throw "CSV cua lo khong co ma." }

& $Python -X utf8 -m pilot30 --project pilot30 collect-materials --tickers $Tickers[0]
```

Kiểm tra `pilot30/outputs/collection/document_metadata.csv` để xem mã thử đã tải được tài liệu nào. Nếu một nguồn báo lỗi, xem `source_attempts.csv` và lý do tải trong metadata trước khi thử lại. Khi sẵn sàng, chạy cả lô.

```powershell
& $Python -X utf8 -m pilot30 --project pilot30 collect-materials --tickers ($Tickers -join ',')
```

Có thể chạy lại câu lệnh trên trong cùng bản clone để tiếp tục. Code dùng lại tệp đã tải nếu khớp SHA-256. Đợi một lượt kết thúc trước khi chạy lượt khác ghi vào cùng thư mục.

| Tệp trong `pilot30/outputs/collection/` | Cách đọc |
| --- | --- |
| `coverage_matrix.csv` | Mỗi doanh nghiệp có 5 dòng dự kiến. Dùng `ticker`, `document_family`, `fiscal_year` và `status` để rà từng kỳ. |
| `missing_reports.csv` | Các dòng cần tìm thêm hoặc xác nhận lý do thiếu. Giữ mã được giao trong danh sách kể cả khi nguồn tải thất bại. |
| `document_metadata.csv` | Có `source_url`, `local_path`, `file_hash`, số trang, loại báo cáo ứng viên và lý do lỗi. `local_path` tính từ thư mục `pilot30`. |
| `collection_status.json` | Dùng `requested_core_cells` và `downloaded_core_cells` để báo độ phủ của lô. Số PDF có thể lớn hơn số ô vì một kỳ có nhiều bản. |

Mở PDF để đối chiếu mã/tên doanh nghiệp, kỳ tài chính, loại báo cáo và phạm vi hợp nhất/riêng lẻ. Với BCTC, xác nhận có ý kiến kiểm toán. Công văn ngắn chỉ dẫn đến báo cáo cần được ghi riêng để tìm bản đầy đủ. Nếu xác nhận được ngày công bố, lưu **ngày gắn với đúng phiên bản PDF** cùng URL bài công bố. Ngày ký, ngày tải và ngày cuối kỳ là các thông tin riêng.

Khi cần tìm tay, ưu tiên trang quan hệ cổ đông hoặc bài công bố của sở giao dịch. Ghi mã, năm, loại báo cáo, URL bài đăng, URL PDF và ghi chú vào nhật ký lô. Nếu PDF tìm tay chưa có dòng metadata, bàn giao PDF và thông tin nguồn để người điều phối cập nhật trước khi OCR tệp đó.

## 5. OCR PDF đã tải

OCR đọc **mọi PDF tải thành công trong `document_metadata.csv` của bản clone**. Việc chia mã nằm ở đầu vào lô. Trước khi chạy, kiểm tra không có PDF tải thành công của mã ngoài phần bạn phụ trách.

```powershell
$MetadataPath = ".\pilot30\outputs\collection\document_metadata.csv"
$Downloaded = @(Import-Csv -LiteralPath $MetadataPath -Encoding UTF8 -ErrorAction Stop |
    Where-Object { $_.download_status -in @('downloaded', 'cached') })
if ($Downloaded.Count -eq 0) { throw "Chua co PDF tai thanh cong de OCR." }
$Outside = @($Downloaded | Where-Object { $Tickers -notcontains $_.ticker })
if ($Outside.Count -gt 0) { throw "Metadata co PDF cua ma ngoai lo. Kiem tra lai ban clone." }
$MissingPdfs = @($Downloaded | Where-Object {
    -not $_.local_path -or -not (Test-Path -LiteralPath (Join-Path ".\pilot30" $_.local_path) -PathType Leaf)
})
if ($MissingPdfs.Count -gt 0) { throw "Thieu PDF ghi trong metadata. Kiem tra local_path truoc khi OCR." }

& $Python -X utf8 -m pilot30.ocr_batch --project pilot30 --tesseract $Tesseract --action plan
& $Python -X utf8 -m pilot30.ocr_batch --project pilot30 --tesseract $Tesseract --workers 2 --limit 3
```

`--limit 3` thử tối đa ba công việc OCR cần xử lý trong lượt đó. Trang có lớp chữ dùng được có thể được trích xuất trực tiếp. Nếu kết quả thử hợp lý, chạy tiếp cả lô bằng cách bỏ `--limit`.

```powershell
& $Python -X utf8 -m pilot30.ocr_batch --project pilot30 --tesseract $Tesseract --workers 2
```

Nếu bị gián đoạn, chạy lại lệnh cả lô với cùng thiết lập để dùng các kết quả theo trang đã lưu. Máy ít bộ nhớ có thể dùng `--workers 1`. Xem `progress.json` khi lệnh đang chạy và `ocr_status.json` sau khi kết thúc.

### Kiểm tra hướng chữ trước khi bàn giao

Khi lượt OCR chính đã kết thúc, chạy lần lượt ba lệnh sau. Bước đầu thử chỉnh hướng chữ 90°, 180° hoặc 270° trên các trang OCR ít chữ hoặc có độ tin cậy thấp. Bước tiếp theo kiểm tra lại chất lượng và bước cuối xuất lại văn bản từ cache. Giữ nguyên trang khổ ngang có chữ đúng chiều.

```powershell
& $Python -X utf8 -m pilot30.ocr_repair --project pilot30 --workers 2
if ($LASTEXITCODE -ne 0) { throw "Kiem tra osd.traineddata va run_manifest.json." }
& $Python -X utf8 -m pilot30.ocr_batch --project pilot30 --action refresh-quality
if ($LASTEXITCODE -ne 0) { throw "Kiem tra nhat ky chat luong OCR." }
& $Python -X utf8 -m pilot30.ocr_batch --project pilot30 --tesseract $Tesseract --action summarize
```

Kiểm tra `orientation_repairs.json` để tìm trang gặp `repair_error`. Nếu `quality_refresh.json` yêu cầu thử lại, lặp lại ba lệnh trên. Với trang ghép đôi hoặc chữ vẫn sai hướng, chuyển mã PDF và trang vật lý cho người điều phối dùng [quy trình rà soát từng trang](ocr_guide.md) để thử tách hai nửa và kiểm tra trên PDF.

Trong `ocr_status.json`, kiểm tra `status`, `page_status_counts` và `source_pdf_hashes_unchanged`. Khi `status` là `completed`, các trang đã có kết quả hoặc trạng thái lỗi, nên xem riêng số `ocr_error`. Khi còn trang chờ, lượt chạy có `status: partial` và số trang trong `page_status_counts.pending`. Mở `documents.md` để tra PDF và text theo mã, rồi rà các dòng trong `manual_review_pages.csv`. Ưu tiên trang sai thứ tự cột, ít chữ, lỗi nhận dạng, bảng tài chính và đơn vị. Trạng thái `ocr_text_candidate` cho biết máy đã tạo văn bản ứng viên. Mức độ đúng của nội dung cần đối chiếu cùng PDF.

## 6. Bàn giao cho người điều phối

Đặt tên gói theo người chạy và lô, ví dụ `lo02_ten_thanh_vien.zip`. Giữ cấu trúc thư mục dưới đây để người nhận mở được liên kết tương đối từ `documents.md`.

```text
pilot30/
  outputs/
    collection/
      collection_cohort.csv
      report_candidates.csv
      document_metadata.csv
      coverage_matrix.csv
      missing_reports.csv
      collection_status.json
      source_attempts.csv
    ocr/
      ocr_status.json
      run_manifest.json
      orientation_repairs.json
      quality_refresh.json
      documents.md
      document_index.csv
      page_index.csv
      manual_review_pages.csv
      corpus.jsonl
      text/
  data/
    raw/
      <PDF theo đường dẫn trong document_metadata.csv>
```

Kèm một ghi chú ngắn có **tên người chạy, commit, các mã được giao, số ô có báo cáo trên số ô dự kiến, số trang OCR lỗi/chờ và danh sách hồ sơ còn thiếu**. Với mỗi hồ sơ cần tìm thêm, ghi theo mẫu sau.

| Mã | Năm tài chính | Loại báo cáo | Vấn đề | URL bài công bố hoặc PDF | Ngày công bố nếu xác minh được | Việc đã thử |
| --- | --- | --- | --- | --- | --- | --- |
|  |  |  |  |  |  |  |

PDF cần bàn giao là các tệp được dẫn trong metadata của lô. Nếu nhóm đã có cùng tệp, có thể gửi SHA-256 và đường dẫn chia sẻ để người điều phối lấy lại đúng bản. Gửi lô qua thư mục chung của nhóm. Người điều phối đối chiếu trùng tài liệu và hợp nhất các bảng sau khi các lượt ghi kết thúc.

## Lỗi thường gặp

| Hiện tượng | Kiểm tra và xử lý |
| --- | --- |
| Python báo `No module named pilot30` | Quay về thư mục gốc, dùng đúng biến `$Python` trỏ vào `.venv`, rồi chạy lại lệnh cài `pip install -e ".\pilot30[ocr]"`. |
| Lệnh thu thập không chạy mã dự kiến | Kiểm tra `collection_cohort.csv` của lô, cột `ticker` và danh sách truyền cho `--tickers`. |
| HNX hoặc một nguồn báo TLS, HTTP 403 hoặc timeout | Xem `source_attempts.csv`. Duy trì xác minh TLS và dùng nguồn công bố khác nếu nguồn hiện tại không truy cập được. Ghi lại URL và lỗi nếu chưa tìm được bản PDF. |
| Tesseract báo thiếu `vie` hoặc `eng` | Chạy lại `--list-langs` với đúng `$Tesseract`, rồi kiểm tra thư mục `tessdata` mà lệnh in ra. |
| OCR báo sai SHA-256 hoặc không thấy PDF | So khớp `local_path` và `file_hash` trong metadata với PDF thực tế. Lấy lại đúng tệp hoặc nhờ người điều phối cập nhật phiên bản nếu nguồn đã đổi. |
| `pending` còn dương sau khi thử `--limit` | Chạy tiếp OCR cả lô, bỏ `--limit`. Nếu có trạng thái lỗi, ghi số trang và lý do trong nhật ký lô. |

Tài liệu kỹ thuật bổ sung nằm trong [hướng dẫn thu thập](real_collection_guide.md) và [hướng dẫn OCR](ocr_guide.md).
