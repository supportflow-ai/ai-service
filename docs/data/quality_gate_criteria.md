# Điều kiện PASS của cổng chất lượng (19 kiểm tra)

Nguồn: `training/data_pipeline/quality.py`, hàm `run_gate`. Ngưỡng cố định: `training/data_pipeline/split.py` (`TARGETS`, `CHALLENGE_TARGET`, `CHALLENGE_GROUPS`). Ngưỡng do nhóm đặt: `[gates]` trong cấu hình. Tài liệu này mô tả đúng code hiện tại. Nếu code đổi, sửa tài liệu theo code.

## Quy tắc tổng

- Trạng thái mỗi kiểm tra: `PASS`, `WARN`, `FAIL`, `BLOCKED`.
- Tổng thể là `FAIL` nếu có kiểm tra `FAIL`. Nếu không có `FAIL` nhưng có `BLOCKED` thì tổng thể là `BLOCKED`. Chỉ khi tất cả là `PASS` hoặc `WARN` thì tổng thể là `PASS`.
- `WARN` không chặn cổng.
- Kiểm tra 18 (manifest) không tính vào tổng thể. Nó chỉ có sau `freeze`.
- `BLOCKED` nghĩa là thiếu dữ liệu hoặc chờ quyết định của nhóm, không phải lỗi dữ liệu.

## Bảng 19 kiểm tra (18 kiểm tra và kiểm tra 6b)

| # | id | Kiểm tra | PASS khi | BLOCKED khi | FAIL khi |
| --- | --- | --- | --- | --- | --- |
| 1 | `schema_taxonomy` | Schema và taxonomy | Mọi bản ghi qua schema: Category trong 11 mã, Impact và Urgency trong Low, Medium, High hoặc null | Chưa có bản ghi | Có lỗi schema |
| 2 | `unique_ticket_id` | ticket_id không trùng | Không có ID trùng | Chưa có bản ghi | Có ID trùng |
| 3 | `pii_review` | PII đã rà soát | Không còn bản ghi `pending` hoặc `flagged` | Còn `pending` hoặc `flagged`, hoặc chưa có bản ghi | Không có. Chưa rà soát là BLOCKED, không phải FAIL |
| 4 | `group_leakage` | Không rò rỉ nhóm | Mỗi `split_group_id` nằm đúng một tập | Chưa có phân công tập | Có nhóm nằm ở nhiều tập |
| 5 | `eval_composition` | Thành phần tập đánh giá | Mọi dòng ở `validation`, `test`, `challenge` có `source` là `real` hoặc `surveyed`, và `label_status` là `gold` | Tập đánh giá trống | Có dòng sai nguồn hoặc không phải gold |
| 6 | `synthetic_isolation` | Tổng hợp không rò vào đánh giá | `source = synthetic` chỉ ở `train`, và không có cha ở tập đánh giá | Chưa có phân công tập | Có vi phạm |
| 6b | `single_author_isolation` | Nguồn tự viết chỉ ở train | `source = single_author_pilot` chỉ ở `train` (D15, phương án b) | Chưa có phân công tập | Có dòng ở tập khác `train` |
| 7 | `gold_evidence` | Gold có bằng chứng | Mỗi gold có `resolution = adjudicated`, hoặc (kịch bản B) `resolution = agreement` kèm `audit_batch_id` | Chưa có gold | Có gold thiếu bằng chứng |
| 8 | `cross_split_duplicates` | Không trùng gần giữa các tập | Không có cặp đánh giá–train có cosine ≥ 0,95 | Thiếu dữ liệu train hoặc đánh giá | Có cặp ≥ 0,95 |
| 9 | `min_per_category` | Đủ mẫu tối thiểu theo Category | Mỗi Category: `train` ≥ 50, `validation` ≥ 15, `test` ≥ 30. Không tính `source = synthetic` | Chưa có phân công, hoặc thiếu mẫu ở bất kỳ tập nào | Không có. Thiếu mẫu là BLOCKED |
| 10 | `challenge_groups` | Nhóm lỗi challenge | Mỗi trong 7 nhóm có ≥ 10 mẫu challenge | Có nhóm thiếu mẫu, hoặc challenge trống | Không có |
| 11 | `split_reproducible` | Chia tập tái lập | Chạy phân chia lần hai cho cùng fingerprint | Chưa có phân công để so | Fingerprint lệch |
| 12 | `kappa` | Độ nhất trí A/B | Mỗi trục (category, impact, urgency) có kappa ≥ ngưỡng đã đặt | Chưa có cặp A/B độc lập, hoặc chưa đặt ngưỡng cho một trục | Có trục dưới ngưỡng |
| 13 | `writer_concentration` | Không tập trung theo người viết | Không có `writer_id` vượt `writer_share_max` trong tập đánh giá | Chưa đặt `writer_share_max`, hoặc tập đánh giá trống | Có người viết vượt ngưỡng |
| 14 | `writer_annotator_conflict` | Người gán không trùng người viết | Không có ca trùng, hoặc mọi ca trùng đã bị loại khỏi kappa | Không có BLOCKED | Có ca trùng chưa bị loại |
| 15 | `gold_policy` | Chính sách gold đã chọn | `gold_policy` là `adjudicated_only` hoặc `agreement_audited` | Chưa chọn | Không có |
| 16 | `agreement_audit` | Kiểm mẫu ca đồng thuận | Chính sách A: không áp dụng, PASS. Chính sách B: lô kiểm mẫu được chấp nhận | Chưa chọn chính sách; B nhưng chưa đặt `agreement_audit_rate`; B nhưng chưa có lượt kiểm; lô chưa đủ quyết định | Lô có ca bị lật nhãn (`overturned`) |
| 17 | `calibration_quota` | Mức calibration | Đã đặt `calibration_quota_per_category` và mọi Category đủ mẫu | Không có BLOCKED | Không có. Chưa đặt là WARN, thiếu là WARN. WARN không chặn cổng |
| 18 | `manifest_checksum` | Manifest và checksum | Có sau `freeze` và SHA khớp | Chưa đóng băng | SHA lệch. Không tính vào tổng thể |

## Ngưỡng nhóm phải đặt trong `[gates]`

| Khóa | Dùng ở kiểm tra | Trạng thái trong code | Ghi chú |
| --- | --- | --- | --- |
| `gold_policy` | 7, 15, 16 | Chưa đặt | `adjudicated_only` (A) hoặc `agreement_audited` (B) |
| `agreement_audit_rate` | 16 | Chưa đặt | Chỉ khi chính sách B. Trong (0, 1] |
| `writer_share_max` | 13 | Chưa đặt | Tỷ lệ tối đa của một người viết trong tập đánh giá |
| `kappa_min_category`, `kappa_min_impact`, `kappa_min_urgency` | 12 | Chưa đặt | Mỗi trục một ngưỡng. Đặt trước khi gán nhãn chính thức |
| `calibration_quota_per_category` | 17 | Chưa đặt | Chỉ ảnh hưởng WARN, không chặn cổng |

## Mẫu tối thiểu để cổng PASS (theo code)

| Tập | Mức tối thiểu | Điều kiện nguồn và nhãn | Ghi chú |
| --- | --- | --- | --- |
| `train` | 50 mỗi Category, tức ≥ 550 cho 11 Category | Không tính `synthetic` | Code dùng 50. Bản kế hoạch ghi 60 và chưa được đồng bộ |
| `validation` | 15 mỗi Category, tức ≥ 165 | `real` hoặc `surveyed`, gold | Tập đánh giá |
| `test` | 30 mỗi Category, tức ≥ 330 | `real` hoặc `surveyed`, gold | Niêm phong, chỉ mở sau khi khóa ứng viên |
| `challenge` | 10 mỗi nhóm, tức ≥ 70 cho 7 nhóm | `real` hoặc `surveyed`, gold, có thẻ thuộc nhóm | Nhóm lấy từ `variation_focus` của thẻ |

Pilot: code không đặt số mẫu tối thiểu để tính kappa. Kiểm tra 12 chỉ cần có ít nhất một cặp A/B độc lập (`paired_samples > 0`) để tính, và cần ngưỡng đã đặt để PASS. Số mẫu pilot là quyết định của nhóm.

Dữ liệu tasksource đã dịch chỉ đưa vào `train` (`EVAL_SOURCES` gồm `real` và `surveyed`). Nó không đóng góp vào các tập đánh giá.

## Cách kiểm tra điều kiện này bằng code

```sh
python -m pytest -o addopts="" -q tests/data
```

Các test trong `tests/data` kiểm logic cổng với dữ liệu giả lập (tiền tố `FX-`). PASS trên dữ liệu giả lập chỉ chứng minh logic, không chứng minh chất lượng dữ liệu.
