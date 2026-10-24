# Khảo sát nguồn công khai

Ngày khảo sát: 2026-10-21 (Asia/Saigon). Đã bổ sung crawler danh mục/IR và lưu các ứng viên thật ở outputs/discovery; chưa nhập chúng vào khung mẫu sản xuất hoặc gán nhãn nghiên cứu. Xem discovery_guide.md.

| Nguồn | Mục đích | Trạng thái |
| --- | --- | --- |
| https://www.hnx.vn/vi-vn/co-phieu-etfs/chung-khoan-ny-huy.html | Trang danh sách hủy niêm yết HNX, có cấu trúc ngày giao dịch/cuối và lý do | Discovery only; chưa tái dựng toàn bộ lịch sử |
| https://cbinfo.hnx.vn/vi-vn/cophieu-etfs/chung-khoan-ny.html | Danh sách cổ phiếu niêm yết, ngành, ngày giao dịch đầu tiên | Discovery only; danh sách hiện tại không thay khung mẫu lịch sử |
| https://www.hsx.vn/ | Điểm vào HOSE để kiểm tra lịch sử và công bố thông tin | Discovery only; chưa triển khai adapter lịch sử |

Không coi kết quả search hoặc một bảng hiện tại là bằng chứng đầy đủ cho eligibility hay số liệu tài chính. Researcher cần lưu nguồn cụ thể từng trường, kiểm tra niêm yết/hủy niêm yết trong giai đoạn, phân ngành và thời điểm thông tin sẵn có. Báo cáo doanh nghiệp cần URL PDF và bằng chứng ngày công bố riêng.

Nguồn live đã kiểm chứng thêm:

- Danh mục cổ phiếu HOSE: `https://api.hsx.vn/l/api/v1/1/securities/stock?pageIndex=1&pageSize=30`, endpoint quan sát trong JavaScript chính thức `https://www.hsx.vn/static/js/main.d430e296.js`. Đã GET không xác thực, tải đủ 14 trang, thu được 406 mã khớp totalCount của API tại thời điểm truy cập. Đây chưa phải khung mẫu lịch sử đầy đủ hoặc mẫu phi tài chính.
- IR ALTA: `https://alta.com.vn/quan-he-co-dong/`. Đã dò 12 trang, phát hiện 6 URL và xác nhận header PDF bằng fetch có giới hạn. Các URL/năm/loại/scope là candidate, không tự duyệt. Tái lập offline từ cache thành công.
- Nguồn HNX niêm yết/hủy niêm yết: lỗi TLS đã được sửa bằng native chain verification Windows. Live GET với --refresh thành công. Thu 299 danh tính (10 dòng chi tiết và phần còn lại trong dropdown chưa xác minh trạng thái) cùng 4 dòng bảng hủy niêm yết ở trang hiện tại; không gán doanh nghiệp trong dropdown tìm kiếm thành doanh nghiệp hủy niêm yết. Chưa tuyên bố đủ lịch sử/phân trang HNX.

Các nguồn có thể thay đổi giao diện, bị chặn tự động, chuyển hướng hoặc giới hạn truy cập. Collector sử dụng URL đã xác minh trong manifest; không vượt bảo vệ truy cập. Đầu vào CSV/Excel là cơ chế dự phòng có chủ đích để tránh tạo khung mẫu lịch sử không đáng tin cậy.
# Nguồn bổ sung đã thực hiện thu thập thật

Đã tra cứu thêm GitHub, Zenodo, Hugging Face, tài liệu Vnstock/vnfinancialdata và nghiên cứu ICR Việt Nam. Danh mục nguồn, URL, quyền sử dụng ghi trong tài liệu nguồn, checksum và cách xử lý được lưu tại [real_collection_guide.md](real_collection_guide.md). Dữ liệu/PDF thực tế và truy vết nguồn tại `outputs/collection/`; không dùng dữ liệu dự báo trong báo cáo phân tích chứng khoán thay cho BCTC đã công bố.
