# Báo cáo chất lượng dữ liệu v1

Tạo lúc: 2026-12-14T15:29:29+00:00

**Kết quả tổng: BLOCKED**

Cảnh báo (không chặn cổng): calibration_quota

| Kiểm tra | Trạng thái | Chi tiết |
| --- | --- | --- |
| Schema và taxonomy | PASS | Mọi bản ghi qua schema. |
| ticket_id không trùng | PASS | 0 ID trùng. |
| PII đã rà soát | BLOCKED | Chờ rà soát: 50 pending, 2 flagged. |
| Không rò rỉ nhóm | PASS | 0 nhóm nằm ở nhiều tập. |
| Thành phần tập đánh giá | PASS | 0 dòng sai nguồn, 0 dòng không phải gold. |
| Tổng hợp không rò vào đánh giá | PASS | 0 vi phạm. |
| Nguồn tự viết chỉ ở train | PASS | 0 vi phạm. |
| Gold có bằng chứng | PASS | 0 gold thiếu bằng chứng phân xử hoặc lô kiểm mẫu. |
| Không trùng gần giữa các tập | PASS | 0 cặp ≥ 0,95. |
| Đủ mẫu tối thiểu theo Category | BLOCKED | Thiếu 58 mẫu (ghi theo tập và Category). Thiếu hụt là BLOCKED, không bù bằng dữ liệu sinh. |
| Nhóm lỗi challenge | PASS | Thiếu mẫu ở 0 nhóm (nhóm chưa có thẻ được ghi là 0). |
| Chia tập tái lập | PASS | fingerprint fc873c998ce9… |
| Độ nhất trí A/B (kappa) | PASS | Đạt ngưỡng đã đặt. |
| Không tập trung theo người viết | PASS | Dưới ngưỡng. |
| Người gán không trùng người viết | PASS | Không có ca trùng. |
| Chính sách gold đã được chọn | PASS | Đã chọn: agreement_audited. |
| Kiểm mẫu ca đồng thuận | PASS | Lô AUD-767c25c6aa1d được chấp nhận (139 ca mẫu). |
| Mức calibration | WARN | Nhóm chưa định mức calibration. Không tự tạo dữ liệu. Khi calibration nhỏ, lượt ML dùng GroupKFold out-of-fold. |
| Manifest và checksum | BLOCKED | Chưa đóng băng. Chỉ đóng băng khi gate PASS. |

## Thống kê

- Bản ghi đầu vào: 1186; đã phân tập: 1134
- Theo tập: {'train': 569, 'validation': 165, 'calibration': 0, 'test': 330, 'challenge': 70}
- Theo nguồn: {'public_translated': 191, 'single_author_pilot': 232, 'surveyed': 711}
- Theo trạng thái nhãn: {'adjudicated': 423, 'gold': 711}
- Theo resolution: {'adjudicated': 53, 'agreement': 1081}

### Tỷ lệ agreement và adjudicated theo tập

| Tập | agreement | adjudicated | tỷ lệ agreement |
| --- | --- | --- | --- |
| train | 528 | 41 | 92.8% |
| validation | 155 | 10 | 93.9% |
| calibration | 0 | 0 |  |
| test | 329 | 1 | 99.7% |
| challenge | 69 | 1 | 98.6% |

Trạng thái BLOCKED nghĩa là thiếu dữ liệu hoặc chờ quyết định của nhóm. Đây không phải lỗi dữ liệu.
