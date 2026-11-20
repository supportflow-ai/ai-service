# Báo cáo chất lượng dữ liệu v1

Tạo lúc: 2026-11-20T03:03:59+00:00

**Kết quả tổng: BLOCKED**

| Kiểm tra | Trạng thái | Chi tiết |
| --- | --- | --- |
| Schema và taxonomy | BLOCKED | Chưa có bản ghi. |
| ticket_id không trùng | BLOCKED | Chưa có bản ghi. |
| PII đã rà soát | BLOCKED | Chưa có bản ghi. |
| Không rò rỉ nhóm | BLOCKED | Chưa có phân công tập. |
| Thành phần tập đánh giá | BLOCKED | Tập đánh giá trống: chưa có gold. |
| Tổng hợp không rò vào đánh giá | BLOCKED | Chưa có phân công tập. |
| Gold có bằng chứng phân xử | BLOCKED | Chưa có gold nào. |
| Không trùng gần giữa các tập | BLOCKED | Thiếu dữ liệu để so: train 0, đánh giá 0. |
| Đủ mẫu tối thiểu theo Category | BLOCKED | Chưa có dữ liệu. |
| Nhóm lỗi challenge | BLOCKED | Thiếu mẫu ở 7 nhóm (nhóm chưa có thẻ được ghi là 0). |
| Chia tập tái lập | BLOCKED | Chưa có phân công để so. |
| Độ nhất trí A/B (kappa) | BLOCKED | Chưa có cặp nhãn A/B độc lập. CHƯA ĐO. |
| Không tập trung theo người viết | BLOCKED | Ngưỡng tỷ lệ người viết chưa đặt. |
| Người gán không trùng người viết | PASS | Không có ca trùng. |
| Mức calibration | BLOCKED | Nhóm chưa định mức calibration. Không tự tạo dữ liệu. |
| Manifest và checksum | BLOCKED | Chưa đóng băng. Chỉ đóng băng khi gate PASS. |

## Thống kê

- Bản ghi đầu vào: 0; đã phân tập: 0
- Theo tập: {'train': 0, 'validation': 0, 'calibration': 0, 'test': 0, 'challenge': 0}
- Theo nguồn: {}
- Theo trạng thái nhãn: {}
- Theo resolution: {}

Trạng thái BLOCKED nghĩa là thiếu dữ liệu hoặc chờ quyết định của nhóm. Đây không phải lỗi dữ liệu.
