# Khắc phục TLS HNX

Đã khắc phục và kiểm chứng bằng truy cập mạng thật ngày 2026-10-21 trên môi trường Windows hiện tại. Không sử dụng verify=False, không bỏ qua hostname, không thêm root CA bằng tay và không sửa kho chứng chỉ hệ điều hành.

## Chẩn đoán

Requests/certifi ban đầu báo `CERTIFICATE_VERIFY_FAILED: unable to get local issuer certificate` ngay khi đọc robots.txt. Chẩn đoán bằng OpenSSL với verify_return_error xác nhận máy chủ HNX chỉ gửi **một chứng chỉ máy chủ**, issuer là **GlobalSign GCC R3 EV TLS CA 2025**, không có intermediate trong chuỗi gửi xuống. Chứng chỉ máy chủ có hiệu lực từ 2026-06-18 đến 2027-01-03 tại thời điểm kiểm tra; lỗi không phải do chứng chỉ này hết hạn.

Xác thực native Windows dựng được chuỗi và kiểm tra thành công. Bằng chứng public certificate, fingerprint, AIA và kết quả đối chiếu nằm tại `outputs/discovery/tls_diagnosis.json`. File này chỉ chứa chứng chỉ công khai, không chứa private key.

## Thay đổi code

- Thêm `http_transport.py` với SSLContext riêng cho session, dùng truststore ở chế độ system. Thư viện này sử dụng kho chứng chỉ native và có thể hoàn thiện chứng chỉ trung gian; xem [tài liệu Truststore](https://truststore.readthedocs.io/en/stable/).
- Adapter giữ context qua cách Requests 2.32+ chọn connection pool; không để context certifi mặc định ghi đè context native. Xem [Requests HTTPAdapter API](https://docs.python-requests.org/en/stable/api/#requests.adapters.HTTPAdapter.build_connection_pool_key_attributes).
- Cả `DiscoveryClient` và `Collector` dùng chung session/adapter. CERT_REQUIRED và check_hostname=true; yêu cầu verify=False/None/0 hoặc đường dẫn CA rỗng bị chặn.
- Không dùng `inject_into_ssl()` hoặc monkey-patch toàn bộ tiến trình. Custom CA bundle và REQUESTS_CA_BUNDLE vẫn được hỗ trợ, không bị lặng lẽ thay bằng native context.

Trong `configs/data_sources.yaml`:

```yaml
tls_backend: auto
ca_bundle: null
```

Auto dùng native store trên Windows/macOS và certifi trên Linux. Có thể chọn system/certifi rõ ràng; ca_bundle là PEM hợp lệ tuyệt đối hoặc tương đối với project. Trên Linux, native OpenSSL/certifi không bảo đảm tự tải intermediate như Windows; cần chuỗi CA đầy đủ được xác minh theo môi trường nếu gặp cùng lỗi. Cài lại phụ thuộc bằng `python -m pip install -e '.[test]'` để có truststore.

## Kiểm chứng

- Truy cập thật robots.txt HNX trả HTTP 404 **sau khi TLS được xác thực**. Robots không tồn tại khác với lỗi bắt tay TLS; crawler xử lý 404 theo quy tắc robots hiện có.
- `discover-companies --refresh --timeout 15 --retries 0` đọc được HNX listed, HNX delisted và 14 trang HOSE. Toàn lượt có 18 giao dịch mạng logic, request ledger ghi backend=system.
- Tổng kết quả discovery hiện có 709 mã duy nhất: 406 HOSE + 299 danh tính HNX + 4 dòng bảng hủy niêm yết. HNX listed vẫn partial vì chỉ 10 dòng bảng có chi tiết; không tính dropdown là đủ phân trang.
- Đối chứng âm trên wrong.host.badssl.com và expired.badssl.com đều bị SSLCertVerificationError. Kết quả ở `outputs/discovery/tls_negative_checks.json`, chứng minh bản sửa vẫn từ chối hostname sai và chứng chỉ hết hạn.
- Kiểm thử tự động bao phủ context của pool, chặn tắt xác thực, custom CA, env override, hai client cùng dùng transport và không thay ssl.SSLContext toàn cục.

## Sửa parser phát hiện sau khi kết nối được HNX

Dropdown trên trang hủy niêm yết chứa danh sách tìm kiếm doanh nghiệp hiện tại, không phải danh sách hủy niêm yết. Parser chỉ lấy dòng bảng cho nguồn này. Các dòng dropdown ở trang listed chỉ là danh tính chưa xác minh trạng thái. Metadata suy dẫn từ các lượt chẩn đoán cũ gán trạng thái dựa trên dropdown được chuyển sang `data/interim/discovery/company_candidates_rejected_history.csv`, giữ lý do; snapshot HTTP gốc không bị sửa.

Đây là khắc phục khả năng truy cập và độ chính xác metadata discovery, không phải hoàn thành mẫu nghiên cứu 30 doanh nghiệp. Đầu vào nghiên cứu, điểm ESGDQ và nhãn FD chưa được tự tạo từ các ứng viên này.
