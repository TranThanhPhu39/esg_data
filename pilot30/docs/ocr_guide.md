# Trích xuất text và OCR lô dữ liệu thật

Các số liệu ở phần mô tả lượt đầu bên dưới là lịch sử. Kết quả sau đối chiếu nguồn/text ngày 07/11/2026 nằm ở [phần bổ sung](#đối-chiếu-bổ-sung-ngày-07112026) và `outputs/ocr/ocr_status.json`; không cộng hai lượt với nhau.

Lượt thực hiện bắt đầu ngày **23/10/2026** (Asia/Saigon). Kết quả được tạo bằng Tesseract cục bộ với `vie+eng`, ảnh grayscale 300 DPI, PSM 3 và một luồng OpenMP cho mỗi tiến trình. PDF gốc trong `data/raw/` được kiểm hash trước và sau khi chạy, không thêm lớp chữ hoặc ghi đè tệp gốc. Không cần gửi PDF tới dịch vụ OCR bên ngoài.

## Phạm vi và cách chọn trang

Đọc tất cả bản metadata tải thành công trong `outputs/collection/document_metadata.csv`, gộp theo SHA-256 để mỗi PDF chỉ xử lý một lần. Một PDF có thể được dẫn bởi nhiều bản metadata; giữ tất cả liên kết. Số trang duy nhất khác số trang cộng theo metadata ở báo cáo thu thập.

Giữ text gốc khi đủ chữ và không có cờ hỏng encoding. Chạy OCR cho trang dưới 40 ký tự, trang có tỷ lệ ký tự thay thế/control trên 2%, hoặc trang có ảnh phủ từ 65% và text gốc dưới 160 ký tự. Điều kiện cuối nhằm bắt một số trang scan chỉ có header/text rời. Phủ ảnh là tín hiệu máy, không phải xác nhận ảnh có chữ. Bộ chọn không phát hiện được mọi trường hợp text layer dài nhưng sai hoặc bảng có thứ tự đọc lỗi.

Không lọc từ ESG khi tạo corpus. Giữ nguyên số, đơn vị, dấu phủ định và văn bản đầy đủ theo trang để có thể áp dụng bộ tiêu chí khác sau này.

Kiểm tra mở rộng phát hiện 227 trang có text gốc dưới 600 ký tự và ảnh phủ từ 65%; đã bổ sung OCR cho nhóm này bằng `--action supplement-native --workers 2`. Lượt mở rộng ghi `native_image_supplement.json` và `selection_extension_id` trên từng trang, không sửa chữ ký của lần OCR gốc. Tổng phạm vi nhận dạng là 9.442 trang; text gốc vẫn được giữ. Ảnh phủ lớn có thể là nền/bìa, vì vậy đây là cách chọn bảo thủ, không kết luận mọi ảnh đều chứa chữ bị bỏ sót.

## Chạy và tiếp tục

Từ thư mục workspace chứa `pilot30/` và `.venv/`:

```powershell
.\.venv\Scripts\python.exe -m pilot30.ocr_batch --project pilot30 --workers 8
```

Tham số tùy chọn: `--tesseract "C:/Program Files/Tesseract-OCR/tesseract.exe"`, `--dpi 300`, `--action plan`, `--action summarize`, `--limit 3` để thử ít trang OCR. `--limit` chỉ giới hạn job OCR của lượt đó; không có nghĩa hoàn tất toàn bộ corpus. Luôn xem `pending` và `status` trong summary.

Chạy lại cùng lệnh sẽ dùng cache theo hash PDF, trang, engine/model và thiết lập; không OCR lại trang đã lưu hợp lệ. Chạy lại không tự thử lại một trang đã ghi `ocr_error`: cần xác định nguyên nhân và xử lý có chủ đích. Không xóa cả cache để sửa một trang. Khi đổi DPI/engine/model/thiết lập có ý nghĩa, sẽ tạo cache khác; các bản trước được giữ lại. Plan có hash metadata và được kiểm lại nguồn khi tiếp tục.

Mỗi trang có checkpoint riêng. Đầu ra tổng hợp được xây sau khi lượt job kết thúc; trong lúc chạy xem `outputs/ocr/progress.json`. File summary cũ không phản ánh trực tiếp tiến độ một lượt đang chạy. `ProcessPoolExecutor` tách MuPDF theo tiến trình; giới hạn số worker để giữ tài nguyên cho máy.

Lượt kiểm tra hướng xoay có thể chạy riêng khi lượt chính đang chạy:

```powershell
.\.venv\Scripts\python.exe -m pilot30.ocr_repair --project pilot30 --workers 2 --follow
```

Bỏ `--follow` để chỉ kiểm các checkpoint đã có. Chỉ thử trên trang có cờ độ tin cậy thấp/ít chữ, dùng OSD ở 150 DPI. Chỉ xoay 90/180/270 độ khi confidence hướng ít nhất 3; nhận dạng lại ở 300 DPI và chỉ chọn bản mới nếu confidence tăng ít nhất 5, có ít nhất 40 ký tự và số từ giữ ít nhất 50% bản trước, tối thiểu 5 từ. Các ngưỡng này là quy tắc vận hành chưa kiểm định, không chứng minh đúng hướng/đúng nội dung.

Khi chọn bản xoay, JSON giữ `first_pass`, `orientation_checked`, góc xoay chiều kim đồng hồ và thông số nhận dạng; TSV ban đầu được giữ, TSV mới có hậu tố `.rot90/.rot180/.rot270.tsv.gz`. Tọa độ TSV mới tính trên ảnh đã xoay, không trực tiếp trên ảnh ban đầu. Kết quả vẫn chưa được duyệt. Chi tiết lượt thử ở `outputs/ocr/orientation_repairs.json`; lỗi sửa hướng không xóa kết quả OCR đầu tiên.

Sau khi **cả lượt chính và lượt sửa hướng đều kết thúc**, tổng hợp lại corpus để nhận bản sửa cuối:

```powershell
.\.venv\Scripts\python.exe -m pilot30.ocr_batch --project pilot30 --action summarize
```

Không tổng hợp trong khi producer đang chạy: file đầu ra có thể chưa đầy đủ. Hash engine/model và chữ ký lượt sửa hướng được lưu riêng với thông số lần OCR đầu.

Trước bàn giao, chạy `--action refresh-quality` sau khi cả hai lượt đã kết thúc để kiểm lại cờ từ TSV đầy đủ. TSV giữ dấu ngoặc kép theo nghĩa ký tự, không đọc như trường CSV có quote. Lệnh này không OCR lại hay thay văn bản. Nếu xuất hiện trang cần thử lại hướng, chạy `ocr_repair` không `--follow`, kiểm lại chất lượng và cuối cùng `--action summarize`. Nhật ký ở `quality_refresh.json` và lịch sử metadata từng trang. Nếu tiêu chí chọn bản xoay không còn đạt sau tính lại confidence, trang được giữ cờ cần review.

## Các tệp kết quả

| Tệp | Nội dung |
| --- | --- |
| `outputs/ocr/ocr_report.md` | Báo cáo trạng thái và giới hạn |
| `outputs/ocr/ocr_status.json` | Tổng số trang duy nhất, trạng thái, hash corpus, kiểm hash nguồn |
| `outputs/ocr/document_index.csv` | Ticker/năm ứng viên/loại báo cáo/document ID/hash và đường dẫn tới text/PDF |
| `outputs/ocr/documents.md` | Danh mục dễ mở: link text/PDF theo từng mã, năm ứng viên và loại báo cáo |
| `outputs/ocr/page_index.csv` | Chỉ mục theo hash/trang, số chữ, độ tin cậy, cờ lỗi, đường dẫn JSON |
| `outputs/ocr/manual_review_pages.csv` | Trang bị cờ tự động: độ tin cậy thấp, ít chữ, lỗi; không phải toàn bộ trang đã/không được duyệt |
| `outputs/ocr/corpus.jsonl` | Một dòng cho mỗi trang đã xử lý: text được chọn, native_text, ocr_text, provenance, góc xoay và trạng thái |
| `outputs/ocr/text/<sha256>.txt` | Text đầy đủ của từng PDF, `[PAGE n]` và form-feed phân trang |
| `outputs/ocr/run_manifest.json` | Engine, hash executable/model, tham số, các bản metadata liên kết |
| `outputs/ocr/page_plan.json` | Plan với text gốc và lý do chọn OCR; có thể tái dùng khi nguồn/thiết lập khớp |
| `data/interim/ocr/<settings_id>/<sha256>/page_NNNN.json` | Giữ native_text, ocr_text, text được chọn và thông tin nguồn/độ tin cậy |
| `page_NNNN.tsv.gz` cùng thư mục | TSV Tesseract đầy đủ nén gzip: tọa độ pixel, nhóm dòng/khối, từ và confidence; chưa phải bảng tài chính đã chuẩn hóa |

Tất cả trang đều `review_status=not_reviewed` ở đầu ra máy. Tham số tự động chưa được một người kiểm tra xác nhận, không tự ghi tên reviewer.

`native_text` và `ocr_text` là hai cách đọc **cùng một trang**, không phải hai lần công bố độc lập. Bộ lọc có thể dùng `text` được chọn hoặc đối chiếu hai luồng khi cần; không cộng lặp cả hai để tính tần suất/điểm. Gắn đúng phiên bản tài liệu, kỳ và ngày công bố trước khi tổng hợp theo doanh nghiệp–năm.

## Hiểu trạng thái và kiểm tra chất lượng

- `native_text_unreviewed`: dùng text PDF; vẫn có thể sai thứ tự hoặc bảng.
- `ocr_text_candidate`: đủ 40 ký tự, confidence trung bình ít nhất 70 và tối đa 30% từ có confidence dưới 50; **không phải kết quả được duyệt hoặc xác suất chính xác**.
- `ocr_low_confidence_review`: đã OCR nhưng cần xem lại; văn bản vẫn được giữ đầy đủ.
- `ocr_sparse_or_blank_review`: ít chữ sau OCR; có thể là bìa/ảnh/trang trống hoặc lỗi nhận dạng, không tự bỏ trang.
- `ocr_error`: lỗi engine/render/timeout; giữ text gốc nếu có, chưa được coi là đã đọc nội dung.
- `pending`: chưa có checkpoint hợp lệ.

Confidence được tính trung bình trên các từ Tesseract có confidence không âm; không phải chỉ số CER/WER. Ngưỡng chỉ lập hàng đợi kiểm tra, chưa được tối ưu/kiểm định trên lô này. Khi cùng trang có hai luồng text, chọn luồng dài hơn bằng quy tắc cơ học để tạo corpus, đồng thời giữ cả hai để đối chiếu; lựa chọn đó không đảm bảo luồng dài hơn đúng hơn.

Trước dùng kết quả cho nghiên cứu, cần đối chiếu trang gốc, ưu tiên dòng tài chính, số/đơn vị, dấu tiếng Việt, trang xoay/nghiêng, hai cột và các cờ trên. Việc nhìn một số trang trong lượt chạy là kiểm tra vận hành, không đại diện cho độ chính xác toàn bộ 12 nghìn trang. Một bảng có text không có nghĩa các giá trị đã ghép đúng hàng/cột/năm.

## Quan hệ với bộ lọc và pipeline chính

Lượt OCR chỉ tạo corpus dùng lại được. Chưa tích hợp bộ tiêu chí [ESGDQ v1.0](esgdq_v1/README.md), chưa chạy chấm tự động, chưa tạo lại ứng viên tài chính/ESG theo corpus mới và không ghi review vào `data/external`. Cấu hình pipeline chính vẫn giữ nguyên; cache OCR này chưa thay cho kiểm tra `fully_readable` của pipeline chính.

Phần I của `pilot_report.md` giữ thống kê lần trích xuất cũ. Phần J, được sinh từ summary OCR, tách riêng kết quả mới theo trang duy nhất. Không lấy “OCR chạy xong” làm bằng chứng mẫu nghiên cứu đã đủ điều kiện, ngày công bố đã xác minh hay OOS đã hợp lệ.

Nguồn kỹ thuật: [Tesseract: chất lượng ảnh và bố cục](https://tesseract-ocr.github.io/tessdoc/ImproveQuality.html), [Tesseract: định dạng TXT/TSV và chạy đa luồng](https://tesseract-ocr.github.io/tessdoc/FAQ.html). Các quy tắc chọn trang/confidence/cache là quyết định vận hành của project, không phải ngưỡng chất lượng được Tesseract chứng nhận.

## Đối chiếu bổ sung ngày 07/11/2026

**Bản mới nhất: `outputs/ocr/repair_20261107_v2/`.** Đợt 2 xử lý tiếp 112 trang tồn đọng của đợt 1, thay text 61 trang. Có 26 trang đã sửa phần chữ chính trong phạm vi đối chiếu; 86 trang còn vùng chữ/số chưa xác minh (69 còn lỗi, 16 sửa một phần, 1 giới hạn nguồn). Xem `review_report.md`, `index.html` và `pending_text_review.csv` trong bản mới. Các số ở đợt 1 bên dưới là lịch sử, không phải kết quả hiện tại.

Đợt 2 dùng nhận dạng dòng RapidOCR/PP-OCRv5, kết hợp Tesseract tiếng Việt và sửa trực tiếp theo ảnh khi đọc rõ. SAB có bản PDF rõ hơn từ website doanh nghiệp: phải đối chiếu pháp nhân/năm/phạm vi/nội dung trước khi dùng, không dùng cùng số trang cho hai PDF khác nhau. `support_page_mapping.json` ghi ánh xạ từng trang; `supporting_sources/` giữ PDF và checksum. DCM vẫn có vùng chữ rất nhỏ, không tự suy ra số hoặc nội dung từ ngữ cảnh.

`auxiliary_recognition` lưu riêng engine, bằng chứng dòng, hash và các sửa chính tả; điểm dòng của mô hình mới **không thay confidence từng từ của Tesseract**. `followup_history` giữ quyết định đợt trước; `followup_review.has_unresolved_text` và `unresolved_regions` giữ cờ/vùng chưa xác minh. `review_status=not_reviewed` và `financial_cell_validation=not_performed` vẫn được giữ. Không coi 26 trang sửa chữ là 26 trang tài chính đã được duyệt.

Sau khi đã có đầy đủ ứng viên và quyết định đối chiếu gắn hash trong revision, dùng:

```powershell
python -m pilot30.ocr_review apply --project pilot30 --revision repair_20261107_v2
python -m pilot30.ocr_batch --project pilot30 --action summarize
python -m pilot30.ocr_review browse --project pilot30 --revision repair_20261107_v2
python -m pilot30.ocr_review package --project pilot30 --revision repair_20261107_v2
```

Không chạy lại `apply` của bản cũ lên cache đã có bản sửa mới. Các bộ ZIP được đặt tên theo revision; chia sẻ bộ mới nhất để nhóm nhận đúng text đã cập nhật.

Đợt `outputs/ocr/review_20261107/` tiếp nhận workbook nhóm gửi gồm 226 trang. Hai cột **Người kiểm tra / Ngày kiểm tra được bỏ qua theo yêu cầu**; không điền tên hoặc thời gian giả. Kết quả đối chiếu OCR được ghi riêng trong `followup_review`, không tự chuyển thành phê duyệt số liệu tài chính, ngày công bố hoặc điểm ESG.

Mở `outputs/ocr/review_20261107/index.html` để xem ảnh PDF gốc và text trước–sau. `review_report.md` giải thích kết quả, `review_results.csv` liệt kê từng trang, `residual_review_pages.csv` liệt kê phần chữ/số còn lỗi. Giữ STT gốc và **số trang vật lý**, không ghép trang của một PDF sang phiên bản khác. `manual_review_pages.csv` là hàng đợi máy được tạo lại; số dòng có thể thay đổi, không dùng nó thay cho danh sách 226 dòng đã đóng băng.

Đã xác minh PDF tài chính 2023 gắn VLA là **Ngân Sơn**, thay bằng bản đúng Văn Lang 42 trang từ liên kết công bố của doanh nghiệp. Cũng phát hiện một BCTN 2023 của **Petrolimex Nghệ Tĩnh** gắn PLX; bản đúng Tập đoàn PLX 109 trang đã có sẵn. Cả hai bản nhầm bị loại khỏi corpus/danh mục đang dùng và các ứng viên trích xuất collection; PDF gốc và ghi nhận lịch sử vẫn được giữ. Chi tiết ở `outputs/collection/document_adjudications.json`. Việc sửa tên nguồn không phê duyệt số liệu hoặc tính đầy đủ của mẫu.

Module `pilot30.ocr_review` thực hiện lần lượt:

```powershell
# Đóng băng hàng đợi và cache trước khi sửa; dùng revision mới cho workbook khác.
python -m pilot30.ocr_review prepare --project pilot30 --workbook "duong-dan-workbook.xlsx"
python -m pilot30.ocr_review recognize --project pilot30 --workers 4
# Đối chiếu ảnh gốc, ghi quyết định rõ ràng vào visual_observations.json.
python -m pilot30.ocr_review apply --project pilot30
python -m pilot30.ocr_batch --project pilot30 --action summarize
python -m pilot30.ocr_review browse --project pilot30
python -m pilot30.ocr_review package --project pilot30
```

`apply` yêu cầu đủ quyết định gắn đúng hash PDF/trang/text gốc, kiểm tra mọi nguồn và TSV trước khi ghi cache. Bản nhận dạng đầu được lưu trong `before/pages` và `followup_before`; text gốc của PDF vẫn được giữ. Bản sửa thủ công không được gán confidence giả: chỉ số engine còn lại thuộc luồng OCR gốc, không phải độ chính xác của text đã sửa. Với trang tách đôi, mỗi nửa có TSV, vùng cắt và góc xoay riêng. Confidence cao hơn chỉ tạo gợi ý; không tự phê duyệt nội dung.

Đợt này bổ sung các ứng viên dùng `tessdata_best` (Việt/Anh, commit và SHA-256 model lưu trong thư mục revision), cùng ảnh 400 DPI và xử lý riêng các trang ghép. Tăng DPI không phục hồi được thông tin đã mất trong ảnh nguồn; DCM BCTN 2024 và một số bảng tài chính vẫn cần nguồn tốt hơn hoặc đối chiếu từng ô. Không chạy `refresh-quality` để suy ra chất lượng của text sửa thủ công hay một trang đã tách nửa; dùng kết quả đối chiếu và kiểm hash/TSV của revision.

Gói `ocr_review_team_20261107.zip` chứa PDF/text, trang đối chiếu và checksum. Giải nén vào thư mục trống rồi mở HTML, không cần Python/Tesseract để đọc. `team_package.json` ghi dung lượng, SHA-256 và kết quả kiểm CRC. Gói này **chưa tự được tải lên GitHub/Drive hoặc gửi cho thành viên**; cần chia sẻ chính tệp ZIP/thư mục đã giải nén để nhóm có PDF.
