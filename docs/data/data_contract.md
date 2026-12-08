# Hợp đồng dữ liệu huấn luyện và đánh giá

Trạng thái: CURRENT trong code (`training/data_pipeline/schema.py`). Các quyết định đã chốt ngày 2026-11-20 được ghi ở mục 3 và 7. Mục đánh dấu **[cần duyệt]** chưa được nhóm xác nhận.
Kiểm thử: `tests/data/test_data_schema.py`, `tests/data/test_legacy_fixture.py`, `tests/data/test_writers_stats_split.py`.
Hợp đồng này là dữ liệu nội bộ của AI Service. Không thay đổi `contracts/ai/v1/openapi.yaml`.

## 1. Nguyên tắc

- Mỗi bản ghi là một phiếu đã khử định danh, có `ticket_id` giả. Không dùng ID gốc của hệ thống.
- Thời điểm dùng UTC có múi giờ (offset 0). Thời điểm khác UTC bị từ chối.
- Schema từ chối trường lạ (`extra="forbid"`). Không có Priority, người xử lý, nhóm xử lý hay trạng thái phiếu.
- Priority không phải nhãn dự đoán. Backend tính Priority bằng `PriorityMatrix`.
- Impact và Urgency có thể là `null`. Không suy ra `High` khi thiếu tín hiệu.
- Category, Impact, Urgency lấy từ `domain/classification.py`, trùng `contracts/ai/v1`. Không định nghĩa lại enum.
- Người viết ngoài nhóm được nhận diện bằng bí danh `writer_id` (dạng `W-` và 2–12 ký tự chữ, số). Không lưu tên, email, số điện thoại. Ánh xạ bí danh sang người thật nằm ngoài repo.

## 2. Schema lõi

| Trường | Kiểu | Null | Ràng buộc |
| --- | --- | --- | --- |
| `ticket_id` | chuỗi | không | không rỗng; ID giả |
| `created_at` | thời điểm | không | UTC, offset 0. Với nguồn công khai là thời điểm lấy dữ liệu |
| `source` | enum | không | `real`, `surveyed`, `public_translated`, `synthetic`, `single_author_pilot` |
| `text_title` | chuỗi | không | không rỗng; đã che PII |
| `text_description` | chuỗi | không | không rỗng; đã che PII, giữ dấu |
| `text_normalized` | chuỗi | không | tạo bằng `ml/text.normalize` (NFKC, casefold). Cùng hàm với suy luận |
| `text_segmented` | chuỗi | có | chưa dùng (PhoBERT, tương lai). Khi có: lấy từ văn bản NFC **chưa casefold**, không lấy từ `text_normalized` |
| `category_label` | enum 11 mã | có | `ACC NET VPN MAIL SW HW PRINT ACCESS EQUIP SEC OTHER` |
| `impact_label` | enum | có | `Low`, `Medium`, `High`, `null`. Schema cho cả ba mức; mẫu gán chỉ nhận `High` hoặc trống (mục 4) |
| `urgency_label` | enum | có | như `impact_label` |
| `tier_label` | enum | có | `L1`, `L2`, `L3`, `null`. PROPOSED, chỉ để mở rộng |
| `signals` | đối tượng | có | sáu khóa ở mục 5 |
| `requester_category` | enum 11 mã | có | nhãn yếu do người gửi chọn. Không làm feature |
| `agent_final_category` | enum 11 mã | có | chỉ dùng sau rà soát. Không làm feature |
| `label_status` | enum | không | `draft`, `adjudicated`, `gold` |
| `annotator_ids` | danh sách chuỗi | không (có thể rỗng) | ID người gán ẩn danh |
| `guideline_version` | chuỗi | không | phiên bản hướng dẫn của Category, ví dụ `CAT-2026-01` |
| `provenance` | đối tượng | không | `license`, `consent`, `source_revision` không rỗng; `checksum` là SHA-256 hex 64 ký tự của văn bản gốc |
| `split_group_id` | chuỗi | không | nhóm (thẻ, hoặc cụm gần trùng). Một nhóm nằm ở đúng một tập |
| `split` | enum | không | `train`, `validation`, `calibration`, `test`, `challenge` |

## 3. Schema mở rộng (không đổi schema lõi)

| Trường | Kiểu | Mặc định | Ghi chú |
| --- | --- | --- | --- |
| `parent_id` | chuỗi | null | bắt buộc với `synthetic` |
| `source_language` | chuỗi | null | mã ISO 639-1 từ langdetect, hoặc `unknown` (mục 8) |
| `text_original` | chuỗi | null | bản gốc của `public_translated`; bắt buộc với nguồn đó |
| `flags` | danh sách | rỗng | `needs-context`, `skip`, `multi-intent` |
| `label_a`, `label_b` | đối tượng `category`, `impact`, `urgency` | null | nhãn của hai người gán độc lập theo trục. Adjudicated và gold bắt buộc có cả hai |
| `resolution` | enum | null | **Thêm mới (2026-11-20).** `agreement`: hai người gán giống nhau trên mọi trục. `adjudicated`: có bất đồng ở ít nhất một trục và người phân xử đã chốt. Draft không có |
| `adjudication_reason` | chuỗi | null | lý do phân xử, tách khỏi `resolution`. Bắt buộc khi `resolution = adjudicated`. Không được có khi `agreement` |
| `guideline_versions` | đối tượng `category`, `impact`, `urgency` | null | phiên bản theo trục. Gold bắt buộc có. Tiền tố: `CAT-` cho category, `SEV-` cho impact và urgency. `category` phải khớp `guideline_version` |
| `audit_batch_id` | chuỗi | null | **Thêm mới (kịch bản B).** Mã lô đã được người làm chính kiểm mẫu chấp nhận. Gold ca `agreement` bắt buộc có |
| `writer_id` | chuỗi | null | **Thêm mới.** Bí danh người viết (`W-...`). Chỉ có với phiếu người viết |
| `card_id` | chuỗi | null | **Thêm mới.** Thẻ kịch bản của phiếu người viết. Dùng để tra Category dự kiến và nhóm challenge |
| `annotator_writer_conflict` | danh sách chuỗi | rỗng | **Thêm mới.** Các người gán trùng `writer_id` của cùng phiếu. Phải là tập con của `annotator_ids`. Các ca này bị loại khỏi kappa |
| `pii_review_status` | enum | `pending` | `pending`, `reviewed`, `flagged` |
| `preprocessing_version` | chuỗi | null | phiên bản `PREPROCESSING_VERSION` đã dùng |
| `bilingual_link_id` | chuỗi | null | liên kết bản gốc và bản dịch |

Đã bỏ cờ `disagreement` (quyết định 2026-11-20). Bất đồng được suy ra từ `label_a` và `label_b`.

### 3.1 Vì sao có `resolution`

Trước đây lý do phân xử và việc có phân xử bị gộp. Từ 2026-11-20 tách hai thứ: `resolution` cho biết ca được chốt bằng đồng thuận hay bằng phân xử; `adjudication_reason` chỉ là lý do.

## 4. Nhãn Impact và Urgency

- Schema chấp nhận `Low`, `Medium`, `High`, `null`. Contract v1 cũng có ba mức này.
- Rubric chỉ có quy tắc `High` được duyệt (g1 mục 2). Rubric `Low` và `Medium` là **PROPOSED**.
- Chưa gán nhãn thật `Low` hoặc `Medium`. Mẫu gán chỉ nhận `High` hoặc trống, theo g2 giữ nguyên. Kiểm tra này nằm trong công cụ gán nhãn (`labeling.read_annotations`), không nằm trong schema.

## 5. Tín hiệu (`signals`)

Sáu khóa bắt buộc khi đối tượng không null:

| Khóa | Giá trị hợp lệ |
| --- | --- |
| `affected_scope` | `individual`, `group`, `department`, `organization`, `unknown` |
| `service_blocked` | `yes`, `no`, `unknown` |
| `workaround` | `yes`, `no`, `unknown` |
| `deadline` | `none`, `today`, `soon`, `unknown` |
| `sensitive_security` | `true`, `false` (kiểu bool thật, không nhận chuỗi) |
| `infra_domain` | `server`, `network`, `application`, `endpoint`, `none` |

Tín hiệu là bằng chứng hiển thị cho Agent, không phải quyết định. Thiếu tín hiệu thì ghi `unknown`.

## 6. Quy tắc dùng trường (PROPOSED về feature)

| Trường | Vai trò |
| --- | --- |
| `text_title`, `text_description` | Input dự đoán duy nhất ở P0 |
| `text_normalized` | Tạo từ hai trường trên bằng `ml/text.normalize`. Không thêm nội dung |
| `created_at` | Theo dõi. Không dùng để chia tập từ nguồn công khai |
| `category_label`, `impact_label`, `urgency_label` | Nhãn (target) |
| `signals` | Bằng chứng cho người gán và để kiểm tra; không làm feature ở P0 |
| `requester_category` | Chỉ đối chiếu nhiễu nhãn. Không làm feature khi chưa có ADR |
| `writer_id`, `card_id` | Chỉ để chia nhóm, kiểm tập trung và theo dõi tiến độ. Không làm feature |
| `agent_final_category`, người xử lý, team, trạng thái, bình luận | **Không** làm feature (rò rỉ nhãn) |

## 7. Luật nhất quán

Lỗi làm bản ghi không hợp lệ (`label_errors`):

1. `source` là `synthetic`, `public_translated` hoặc `single_author_pilot` thì `split` phải là `train`. `single_author_pilot` không bao giờ vào `validation`, `test`, `challenge` (D15, phương án b).
2. `synthetic` phải có `parent_id`. `public_translated` phải có `text_original` và `bilingual_link_id`.
3. `split` thuộc `validation`, `calibration`, `test`, `challenge` thì `label_status` phải là `gold`.
4. Draft không có `resolution`.
5. `adjudicated` và `gold` phải có `label_a`, `label_b`, và ít nhất hai `annotator_ids` khác nhau.
6. `resolution = agreement` không được có trục bất đồng và không được có `adjudication_reason`.
7. `resolution = adjudicated` phải có ít nhất một trục bất đồng và phải có `adjudication_reason`.
8. Trục mà hai người gán thống nhất thì nhãn cuối phải bằng giá trị đó. Không cho ghi đè âm thầm.
9. `gold` phải có `resolution = adjudicated` (**quy định hiện tại, xem 7.1**), `category_label`, `pii_review_status = reviewed`, `guideline_versions`, và không mang cờ `needs-context` hoặc `skip`.
10. `guideline_versions.category` phải khớp `guideline_version`. Tiền tố từng trục phải đúng.
11. `annotator_writer_conflict` phải là tập con của `annotator_ids`.
12. `writer_id` phải đúng dạng bí danh. Email hoặc tên thật bị từ chối.

Cảnh báo cần rà soát, không loại bản ghi (`review_warnings`):

13. `sensitive_security = true` mà `category_label` không phải `SEC`.
14. `infra_domain = server` mà `category_label = NET`. Sự cố server mặc định là `OTHER` (ADR-AI-11).

Kiểm cấp bộ dữ liệu nằm ở `quality.py` (mục 10).

### 7.1 Gold và ca đồng thuận (chờ quyết định của nhóm)

Quy định hiện tại: **gold chỉ được gán cho ca có bất đồng đã phân xử** (`resolution = adjudicated`). Ca hai người gán giống nhau (`agreement`) không được là gold. Đây là chỉ đạo ngày 2026-11-20, chờ nhóm quyết định.

Hệ quả cần biết trước khi nhóm quyết định: nếu chỉ lấy gold từ ca bất đồng, mẫu gold lệch về các ca khó, và số phiếu cần viết tăng lớn (xem `data_pipeline_runbook.md` mục 4).

**Chính sách được chọn trong cấu hình** (`[gates] gold_policy`). Chưa đặt thì cổng ghi BLOCKED và không tạo gold:
- `adjudicated_only` (kịch bản A): gold chỉ từ ca `adjudicated`.
- `agreement_audited` (kịch bản B, chưa bật): gold cũng gồm ca `agreement`, nhưng chỉ khi lô kiểm mẫu được chấp nhận. Mỗi ca gold `agreement` mang `audit_batch_id` của lô đó.

Schema mặc định là kịch bản A. Pipeline truyền chính sách qua ngữ cảnh validation (`context={"gold_resolutions": ...}`), không đổi hằng số. Quy định gold cho ca đồng thuận chỉ đổi khi nhóm xác nhận bằng cấu hình.

**Quy trình kịch bản B** (`agreement_audit_rate` do nhóm đặt, trong (0, 1]):
1. `audit-agreement` lấy mẫu ngẫu nhiên có tái lập theo seed trong các ca đồng thuận đủ điều kiện, và ghi trạng thái lô (`audit_state.json`, `audit_queue.csv`).
2. Người làm chính điền `confirm` hoặc `overturn` cho từng ca mẫu. Người rà soát không được là người gán hay người viết của ca đó.
3. `promote-gold` chấp nhận lô khi mọi ca mẫu có `confirm`, không có `overturn`, và tập ứng viên không đổi từ lúc lấy mẫu. Khi đó các ca đồng thuận đủ điều kiện thành gold kèm `audit_batch_id`.

Rà soát PII (`pii-queue`, `labels/pii_review.csv`) là điều kiện chung của mọi gold.

## 8. Giá trị cũ và ánh xạ

### 8.1 Ánh xạ (`training/data_pipeline/legacy.py`)

Chỉ ánh xạ giá trị đã đối chiếu được với tài liệu của dự án. Giá trị khác bị từ chối kèm lý do, không đoán.

| Giá trị cũ | Trường | Trạng thái | Lý do |
| --- | --- | --- | --- |
| `real`, `surveyed`, `synthetic` | source | Ánh xạ, cùng ý nghĩa | Tên trùng |
| `train` | split | Ánh xạ, cùng ý nghĩa | Tên trùng |
| `public` | source | **Từ chối** | g2 mục 7 ghi `public`. Schema mới chỉ có `public_translated`, chỉ dành cho bản đã dịch. Không có bằng chứng nào cho thấy bản này là bản dịch |
| `dev` | split | **Từ chối** | `validation` của schema mới chỉ nhận gold. `dev` trong ml-plan mục 6.3 là tập không gold tách từ nhóm huấn luyện+dev |
| `gold` | split | **Từ chối** | `gold` trong `DATASET.md` là tên lọc của runner, không phải split |

### 8.2 Quyết định 2026-11-20 về ba giá trị cũ

- Loại khỏi dataset chính thức. Chỉ giữ làm fixture smoke: `tests/data/fixtures/fixture_legacy_values.jsonl` (3 dòng, có tiền tố `FIXTURE`).
- Không gán lại thành gold nếu không có bằng chứng gán độc lập và phân xử.

**Số dòng mỗi loại (đếm ngày 2026-11-20):**

| Giá trị | Số dòng dữ liệu trong repo | Ghi chú |
| --- | --- | --- |
| `public` (là giá trị `source`) | 0 | Không có tệp dữ liệu nào dùng giá trị này |
| `dev` (là giá trị `split`) | 0 | Không có |
| `gold` (là giá trị `split`) | 0 | 3 chỗ xuất hiện trong `evaluation/DATASET.md` và `tests/unit/test_evaluation_runner.py` đều là ví dụ, không phải dòng dữ liệu |

Tệp `evaluation/sample-classification.jsonl` (11 dòng) dùng khóa `goldCategory` và không có trường `source` hay `split`. Tệp này không thuộc dataset chính thức (`DATASET.md`).

**`public` có phải bản dịch từ tasksource không?** Không có bằng chứng. Tasksource là dữ liệu gốc chưa dịch (văn bản tiếng Anh, Đức, Bồ Đào Nha, Tây Ban Nha). Không có bản dịch nào được nhập. Tên `public` trong g2 không gắn với tasksource. Vì vậy không ánh xạ `public` sang `public_translated`.

## 9. Ánh xạ sang định dạng runner (`evaluation/DATASET.md`)

Runner đọc JSONL với các trường `id`, `title`, `description`, `category`, `impact`, `urgency`, `split`. Schema mới khác tên trường.

- Trainer (`training/classifier/train.py`) đã dùng cùng tên trường này. Bộ chuyển đổi là `export-trainer` (`training/data_pipeline/trainer_export.py`, bước 16 của runbook). Trường quản trị của MANIFEST lấy từ `[governance]`, và lệnh từ chối nếu thiếu.
- Runner (`evaluation/run_classification.py`) cho gold: bộ chuyển đổi chưa viết, thuộc khi xuất gold sau khi có gold.

| Schema mới | Runner |
| --- | --- |
| `ticket_id` | `id` |
| `text_title`, `text_description` | `title`, `description` |
| `category_label` | `category` (runner cũ đọc `goldCategory`) |
| `impact_label`, `urgency_label` | `impact`, `urgency` |
| `split` | `split` (runner dùng `train`, `dev`, `gold`) **[cần duyệt]** |

## 10. Lưu trữ, chia tập và đóng băng

- Dữ liệu làm việc và thô nằm trong `data/` ở gốc repo, bị `.gitignore` chặn (`/data/`).
- Chia tập chạy được khi có dữ liệu; kết quả nằm trong `data/processed/splits/`. Phân công `assignment.json` có fingerprint để kiểm tái lập.
- Đóng băng v1 vào `data/v1/` chỉ khi toàn bộ kiểm tra của cổng chất lượng (trừ manifest) đều PASS. Lệnh `freeze` từ chối và thoát mã 2 nếu không đạt.
- Mỗi tập ghi `train|validation|calibration|test|challenge` ở dạng JSONL (đầy đủ schema) và CSV (phẳng, để đọc bằng bảng tính).
- `MANIFEST.json` (theo runner, không tạo `manifest.yaml`): `data_version`, `taxonomy_version`, `guideline_version` theo trục, nguồn (revision, giấy phép, DOI), tóm tắt consent, `preprocessing_version`, `split_seed`, cấu hình cổng, `created_at`, kết quả cổng theo kiểm tra, và SHA-256 cùng số dòng của từng file.
- Sửa nhãn sau khi đóng băng phải tạo phiên bản mới (v2), không sửa âm thầm. `verify_manifest` phát hiện sửa đổi.

### 10.1 Chia tập (`split.py`)

- Nhóm (`split_group_id`) đi nguyên khối. Thứ tự xử lý nhóm theo hash(seed, nhóm), không theo thứ tự đầu vào. Kết quả tái lập và độc lập thứ tự.
- Tập đánh giá chỉ nhận gold từ nguồn thật hoặc khảo sát, cùng một Category trong nhóm. Thứ tự ưu tiên: challenge (nếu nhóm có thẻ tag), test, validation, calibration.
- `public_translated` và `synthetic` không vào tập đánh giá. Biến thể của cha đánh giá bị loại và ghi lý do.
- Mẫu chưa gán nhãn (draft không có Category) không vào train và được ghi là `unlabelled`.
- Mục tiêu số lượng (`TARGETS`, ESTIMATE của nhóm): train ≥50, validation ≥15 (tối đa 20), test ≥30 mỗi Category; challenge ≥10 mỗi nhóm lỗi. Thiếu hụt được ghi theo tập và Category.
- Mức tối thiểu train chỉ đếm mẫu do người viết hoặc nguồn thật tạo ra. Biến thể tổng hợp không được dùng để bù số lượng (chỉ đạo của nhóm).
- Calibration không có mục tiêu mặc định. Nhóm chưa định mức thì cổng ghi **WARN** (không chặn). Không tự tạo dữ liệu. Khi tập calibration nhỏ, lượt ML dùng **GroupKFold out-of-fold** để đánh giá (không tách thêm dữ liệu).

### 10.2 Trạng thái cổng và tỷ lệ resolution

- Mỗi kiểm tra có trạng thái PASS, WARN, FAIL hoặc BLOCKED. WARN không chặn cổng và không ngăn đóng băng.
- Tỷ lệ `agreement` và `adjudicated` theo từng tập được ghi trong báo cáo (`by_split_resolution`) và trong manifest (`resolution_by_split`).

## 11. Kiểm thử đã chạy

Trên Python 3.12.16, máy cục bộ, ngày 2026-11-20 (lần chạy cuối):

| Lệnh | Kết quả |
| --- | --- |
| `python -m ruff check .` | All checks passed! |
| `python -m pytest -o addopts="" -q tests/data` | 199 passed |
| `python -m pytest -o addopts="" -q` (toàn repo) | 371 passed |
| `python scripts/validate_ai_contract.py` | Hợp đồng v1 và checksum khớp |

Chưa chạy CI trên GitHub.
