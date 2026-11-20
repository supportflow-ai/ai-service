# Hợp đồng dữ liệu huấn luyện và đánh giá

Trạng thái: CURRENT trong code (`training/data_pipeline/schema.py`), đã chốt các quyết định lượt A ngày 2026-11-20. Các mục đánh dấu **[cần duyệt]** chưa được chủ dự án xác nhận.
Kiểm thử: `tests/data/test_data_schema.py`, `tests/data/test_legacy_mapping.py`.
Hợp đồng này là dữ liệu nội bộ của AI Service. Không thay đổi `contracts/ai/v1/openapi.yaml`.

## 1. Nguyên tắc

- Mỗi bản ghi là một phiếu đã khử định danh với `ticket_id` giả. Không dùng ID gốc của hệ thống.
- Thời điểm dùng UTC có múi giờ (offset 0). Thời điểm không có múi giờ hoặc khác UTC bị từ chối.
- Schema từ chối trường lạ (`extra="forbid"`). Không có trường Priority, người xử lý, nhóm xử lý hay trạng thái phiếu.
- Priority không phải nhãn dự đoán. Backend tính Priority bằng `PriorityMatrix`.
- Impact và Urgency có thể là `null`. Không suy ra `High` khi thiếu tín hiệu.
- Các mã Category, Impact, Urgency lấy từ `domain/classification.py`, trùng `contracts/ai/v1`. Không định nghĩa lại enum.

## 2. Schema lõi

| Trường | Kiểu | Null | Ràng buộc |
| --- | --- | --- | --- |
| `ticket_id` | chuỗi | không | không rỗng; ID giả |
| `created_at` | thời điểm | không | UTC, offset 0 |
| `source` | enum | không | `real`, `surveyed`, `public_translated`, `synthetic` (đã xác nhận) |
| `text_title` | chuỗi | không | không rỗng |
| `text_description` | chuỗi | không | không rỗng |
| `text_normalized` | chuỗi | không | không rỗng; tạo bằng `adapters/classifiers/ml/text.normalize` |
| `text_segmented` | chuỗi | có | chuẩn bị cho PhoBERT, chưa dùng |
| `category_label` | enum 11 mã | có | `ACC NET VPN MAIL SW HW PRINT ACCESS EQUIP SEC OTHER` |
| `impact_label` | enum | có | `Low`, `Medium`, `High`, `null` (schema cho phép cả ba mức; xem mục 4) |
| `urgency_label` | enum | có | `Low`, `Medium`, `High`, `null` (như trên) |
| `tier_label` | enum | có | `L1`, `L2`, `L3`, `null`. PROPOSED, chỉ để mở rộng |
| `signals` | đối tượng | có | sáu khóa ở mục 5 |
| `requester_category` | enum 11 mã | có | nhãn yếu do người gửi chọn. Không làm feature |
| `agent_final_category` | enum 11 mã | có | chỉ dùng sau rà soát. Không làm feature |
| `label_status` | enum | không | `draft`, `adjudicated`, `gold` |
| `annotator_ids` | danh sách chuỗi | không (có thể rỗng) | ID người gán ẩn danh |
| `guideline_version` | chuỗi | không | phiên bản hướng dẫn của Category, ví dụ `CAT-2026-01` (đã xác nhận giữ ở lõi) |
| `provenance` | đối tượng | không | bốn trường bắt buộc, xem bên dưới |
| `split_group_id` | chuỗi | không | nhóm không được nằm ở hai split |
| `split` | enum | không | `train`, `validation`, `calibration`, `test`, `challenge` (đã xác nhận) |

`provenance` gồm bốn trường bắt buộc: `license`, `consent`, `source_revision` (không rỗng), và `checksum` (SHA-256 dạng hex thường, 64 ký tự).

## 3. Schema mở rộng (không đổi schema lõi)

| Trường | Kiểu | Mặc định | Ghi chú |
| --- | --- | --- | --- |
| `parent_id` | chuỗi | null | bắt buộc với `synthetic` |
| `source_language` | chuỗi | null | ví dụ `vi`, `en`, `de` |
| `text_original` | chuỗi | null | bản gốc của `public_translated`; bắt buộc với nguồn đó |
| `flags` | danh sách | rỗng | `needs-context`, `skip`, `multi-intent` |
| `label_a`, `label_b` | đối tượng `category`, `impact`, `urgency` | null | Nhãn của hai người gán độc lập theo từng trục. Adjudicated và gold bắt buộc có cả hai. Bất đồng suy ra từ hai đối tượng này, không có cờ riêng |
| `adjudication_reason` | chuỗi | null | Lý do phân xử. Bắt buộc khi có bất đồng ở bất kỳ trục nào |
| `guideline_versions` | đối tượng `category`, `impact`, `urgency` | null | Phiên bản hướng dẫn theo trục. Gold bắt buộc có. Tiền tố: `CAT-` cho category, `SEV-` cho impact và urgency |
| `pii_review_status` | enum | `pending` | `pending`, `reviewed`, `flagged` |
| `preprocessing_version` | chuỗi | null | ghi phiên bản `PREPROCESSING_VERSION` đã dùng |
| `bilingual_link_id` | chuỗi | null | liên kết bản gốc và bản dịch |

Đã bỏ cờ `disagreement` (quyết định ngày 2026-11-20). Bất đồng được tính từ `label_a` và `label_b`, nên không thể mâu thuẫn với nhãn gốc.

## 4. Nhãn Impact và Urgency

- Schema chấp nhận `Low`, `Medium`, `High`, `null` (contract v1 cũng có ba mức này).
- Rubric chỉ có quy tắc `High` được duyệt (g1 mục 2). Rubric `Low` và `Medium` là **PROPOSED**.
- Theo quyết định ngày 2026-11-20, **chưa gán nhãn thật `Low` hoặc `Medium`** khi chưa được duyệt. Mẫu cho người gán chỉ cho phép `High` hoặc bỏ trống, theo g2 giữ nguyên. Kiểm tra quy định này nằm ở công cụ nhập nhãn (lượt B), không nằm ở schema.

## 5. Tín hiệu (`signals`, sáu khóa bắt buộc khi đối tượng không null)

| Khóa | Giá trị hợp lệ |
| --- | --- |
| `affected_scope` | `individual`, `group`, `department`, `organization`, `unknown` |
| `service_blocked` | `yes`, `no`, `unknown` |
| `workaround` | `yes`, `no`, `unknown` |
| `deadline` | `none`, `today`, `soon`, `unknown` |
| `sensitive_security` | `true`, `false` (kiểu bool thật, không nhận chuỗi) |
| `infra_domain` | `server`, `network`, `application`, `endpoint`, `none` |

Tín hiệu là bằng chứng hiển thị cho Agent, không phải quyết định. Thiếu tín hiệu thì ghi `unknown`, không suy đoán.

## 6. Quy tắc dùng trường (PROPOSED về feature)

| Trường | Vai trò |
| --- | --- |
| `text_title`, `text_description` | Input dự đoán duy nhất ở P0 |
| `text_normalized` | Tạo từ hai trường trên bằng `ml/text.normalize`. Không thêm nội dung |
| `created_at` | Chia và theo dõi. Không làm feature nếu gây rò rỉ thời gian |
| `category_label`, `impact_label`, `urgency_label` | Nhãn (target) |
| `signals` | Bằng chứng cho người gán và để kiểm tra; không làm feature ở P0 |
| `requester_category` | Chỉ đối chiếu nhiễu nhãn. Không làm feature khi chưa có ADR |
| `agent_final_category`, người xử lý, team, trạng thái, bình luận | **Không** làm feature (rò rỉ nhãn) |

## 7. Luật nhất quán

Lỗi làm bản ghi không hợp lệ (`label_errors`):

1. `source` là `synthetic` hoặc `public_translated` thì `split` phải là `train`.
2. `synthetic` phải có `parent_id`. `public_translated` phải có `text_original` và `bilingual_link_id`.
3. `split` thuộc `validation`, `calibration`, `test`, `challenge` thì `label_status` phải là `gold`.
4. `adjudicated` và `gold` phải có `label_a`, `label_b` và ít nhất hai `annotator_ids` khác nhau.
5. Trục mà `label_a` khác `label_b` (null được tính là một giá trị) thì phải có `adjudication_reason`.
6. Trục mà hai người gán thống nhất thì nhãn cuối (`category_label`, `impact_label`, `urgency_label`) phải bằng giá trị đó. Không cho ghi đè âm thầm.
7. `gold` phải có `category_label`, `pii_review_status = reviewed`, `guideline_versions`, và không mang cờ `needs-context` hoặc `skip`.
8. `guideline_versions.category` phải khớp `guideline_version`. Tiền tố từng trục phải đúng (`CAT-` và `SEV-`).

Cảnh báo cần rà soát, không loại bản ghi (`review_warnings`):

9. `sensitive_security = true` mà `category_label` không phải `SEC`.
10. `infra_domain = server` mà `category_label = NET`. Sự cố server mặc định là `OTHER` (ADR-AI-11).

Lỗi cấp bộ dữ liệu (trùng `ticket_id`, rò rỉ nhóm giữa các split, synthetic có parent trong evaluation, phân bố không đủ) **chưa** nằm trong schema. Thuộc quality gate ở lượt C.

## 8. Giá trị cũ và ánh xạ (`training/data_pipeline/legacy.py`)

Hàm ánh xạ chỉ trả giá trị đã đối chiếu được với tài liệu của dự án. Giá trị khác bị từ chối với lý do, không đoán.

| Giá trị cũ | Trường | Trạng thái | Ghi chú |
| --- | --- | --- | --- |
| `real`, `surveyed`, `synthetic` | source | Đã ánh xạ, cùng ý nghĩa | Tên trùng |
| `train` | split | Đã ánh xạ, cùng ý nghĩa | Tên trùng |
| `public` | source | **Từ chối, chờ quyết định** | g2 mục 7 ghi `public`. Schema mới chỉ có `public_translated`, chỉ dành cho bản đã dịch. Không có bằng chứng bản này đã dịch. |
| `dev` | split | **Từ chối, chờ quyết định** | ml-plan mục 6.3 dùng `dev` là tập không gold, tách 20% từ nhóm huấn luyện+dev. `validation` của schema mới chỉ nhận gold, nên không khớp. |
| `gold` | split | **Từ chối, chờ quyết định** | `DATASET.md` dùng `gold` là tên lọc của runner, không phải split. Không xác định được validation, test hay challenge. |

Với ba giá trị chờ quyết định, cần chủ dự án chọn một trong các hướng:
- `public`: (a) coi là đã dịch và ánh xạ sang `public_translated` (cần xác nhận bản đã dịch); (b) giữ là nguồn khác, thêm giá trị mới vào enum (cần ADR); (c) loại khỏi dữ liệu.
- `dev`: (a) ánh xạ sang `train` nếu là phần huấn luyện; (b) gán lại nhãn để thành gold và ánh xạ sang `validation`; (c) bỏ.
- `gold`: cần split đích cho từng dòng (`validation`, `test`, `challenge`). Không có quy tắc chung.

Không sửa file cũ (`evaluation/DATASET.md`, `evaluation/sample-classification.jsonl`).

## 9. Ánh xạ sang định dạng runner (`evaluation/DATASET.md`)

Runner hiện đọc JSONL với các trường `id`, `title`, `description`, `category`, `impact`, `urgency`, `split`. Schema mới khác tên trường. Bộ chuyển đổi chưa viết; thuộc lượt C khi xuất gold.

| Schema mới | Runner |
| --- | --- |
| `ticket_id` | `id` |
| `text_title`, `text_description` | `title`, `description` |
| `category_label` | `category` (runner cũ đọc `goldCategory`) |
| `impact_label`, `urgency_label` | `impact`, `urgency` |
| `split` | `split` (runner dùng `train`, `dev`, `gold`; xem mục 8) |

## 10. Lưu trữ

- Dữ liệu làm việc và thô nằm trong `data/` ở gốc repo, bị `.gitignore` chặn (`/data/`).
- Bản v1 đã đóng băng, đã che PII, có consent, và đã qua quality gate PASS mới được đưa vào `evaluation/data/v1/`.
- Manifest là `MANIFEST.json` theo runner (`evaluation/DATASET.md`), không tạo `manifest.yaml`. Ghi SHA-256 từng file và số mẫu. Các trường provenance được ghi trong manifest riêng (lượt C).

## 11. Kiểm thử đã chạy (lượt A, sau khi sửa theo quyết định ngày 2026-11-20)

| Lệnh | Mã thoát | Kết quả |
| --- | --- | --- |
| `python -m pytest -o addopts="" -q tests/data` (Python 3.12.16) | 0 | 79 passed |
| `python -m ruff check training tests/data` | 0 | All checks passed! |

Kết quả toàn repo và kiểm tra Python 3.12 trước commit được ghi trong báo cáo bàn giao.
