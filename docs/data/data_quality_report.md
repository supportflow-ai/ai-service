# Báo cáo chất lượng dữ liệu v1

Tạo lúc: 2026-11-28T16:09:26+00:00

**Kết quả tổng: BLOCKED**

Cảnh báo (không chặn cổng): calibration_quota

| Kiểm tra | Trạng thái | Chi tiết |
| --- | --- | --- |
| Schema và taxonomy | PASS | Mọi bản ghi qua schema. |
| ticket_id không trùng | PASS | 0 ID trùng. |
| PII đã rà soát | PASS | Mọi bản ghi đã rà soát. |
| Không rò rỉ nhóm | PASS | 0 nhóm nằm ở nhiều tập. |
| Thành phần tập đánh giá | BLOCKED | Tập đánh giá trống: chưa có gold. |
| Tổng hợp không rò vào đánh giá | PASS | 0 vi phạm. |
| Nguồn tự viết chỉ ở train | PASS | 0 vi phạm. |
| Gold có bằng chứng | BLOCKED | Chưa có gold nào. |
| Không trùng gần giữa các tập | BLOCKED | Thiếu dữ liệu để so: train 20, đánh giá 0. |
| Đủ mẫu tối thiểu theo Category | BLOCKED | Thiếu 1025 mẫu (ghi theo tập và Category). Thiếu hụt là BLOCKED, không bù bằng dữ liệu sinh. |
| Nhóm lỗi challenge | BLOCKED | Thiếu mẫu ở 7 nhóm (nhóm chưa có thẻ được ghi là 0). |
| Chia tập tái lập | PASS | fingerprint 3ac3dba16fed… |
| Độ nhất trí A/B (kappa) | PASS | Đạt ngưỡng đã đặt. |
| Không tập trung theo người viết | BLOCKED | Tập đánh giá trống. |
| Người gán không trùng người viết | PASS | Không có ca trùng. |
| Chính sách gold đã được chọn | PASS | Đã chọn: agreement_audited. |
| Kiểm mẫu ca đồng thuận | BLOCKED | Lô chưa chấp nhận: chưa đủ quyết định hợp lệ. |
| Mức calibration | WARN | Nhóm chưa định mức calibration. Không tự tạo dữ liệu. Khi calibration nhỏ, lượt ML dùng GroupKFold out-of-fold. |
| Manifest và checksum | BLOCKED | Chưa đóng băng. Chỉ đóng băng khi gate PASS. |

## Thống kê

- Bản ghi đầu vào: 20; đã phân tập: 20
- Theo tập: {'train': 20, 'validation': 0, 'calibration': 0, 'test': 0, 'challenge': 0}
- Theo nguồn: {'single_author_pilot': 20}
- Theo trạng thái nhãn: {'adjudicated': 20}
- Theo resolution: {'agreement': 20}

### Tỷ lệ agreement và adjudicated theo tập

| Tập | agreement | adjudicated | tỷ lệ agreement |
| --- | --- | --- | --- |
| train | 20 | 0 | 100.0% |
| validation | 0 | 0 |  |
| calibration | 0 | 0 |  |
| test | 0 | 0 |  |
| challenge | 0 | 0 |  |

Trạng thái BLOCKED nghĩa là thiếu dữ liệu hoặc chờ quyết định của nhóm. Đây không phải lỗi dữ liệu.
