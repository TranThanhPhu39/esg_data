# ESGDQ / Financial Distress pilot

Pipeline nghiên cứu ESG disclosure quality và kiệt quệ tài chính cho lô pilot 30 doanh nghiệp HOSE/HNX: khám phá nguồn, thu thập báo cáo, trích xuất text/OCR có truy vết, tạo bằng chứng ứng viên và kiểm tra dữ liệu/thời gian.

Mã nguồn, cách cài đặt và lệnh chạy nằm trong [pilot30/README.md](pilot30/README.md). Xem [hướng dẫn OCR](pilot30/docs/ocr_guide.md) và [thiết kế bộ tiêu chí ESGDQ v1.0](pilot30/docs/esgdq_v1/README.md).

Repository gồm mã Python, kiểm thử, cấu hình, tài liệu phương pháp và 9 CSV đầu vào chỉ có header. PDF doanh nghiệp, dữ liệu tải về, corpus OCR, cache, môi trường Python và các kết quả trong `pilot30/outputs/` được lưu cục bộ, không đưa vào Git. Các liên kết đến kết quả chạy trong tài liệu cần được tạo bằng pipeline hoặc có bản dữ liệu cục bộ tương ứng.

Bộ tiêu chí ESGDQ v1.0 đang ở mức đặc tả thử nghiệm, chưa tích hợp vào cấu hình chấm điểm đang chạy. Kết quả OCR và ứng viên trích xuất cần đối chiếu; dữ liệu thu thập chưa tự trở thành mẫu nghiên cứu, điểm ESGDQ hoặc nhãn FD đã được duyệt.
