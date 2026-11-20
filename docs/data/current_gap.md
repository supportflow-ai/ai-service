# Hiện trạng và khoảng trống dữ liệu (D0)

Ngày đối chiếu: 2026-11-20. Lượt A. Nguồn: mã nguồn, contract, tài liệu và baseline đã chạy trong repo `ai-service`.
Không có dữ liệu thật nào được dùng hoặc đếm trong tài liệu này. Thẻ trạng thái theo quy ước của dự án (CURRENT, TARGET, PROPOSED, ESTIMATE, VERIFIED, UNVERIFIED, EXAMPLE, CHƯA ĐO).

## 0. Mốc đối chiếu

| Mục | Giá trị | Trạng thái |
| --- | --- | --- |
| Nhánh | `dev` | VERIFIED (`git branch --show-current`) |
| HEAD trước khi sửa | `681ebba8075b85e1c29da8564de7dd76b28080b1` (merge PR #20) | VERIFIED (`git rev-parse HEAD`) |
| Working tree trước khi sửa | Sạch (`git status --porcelain=v1 --branch` chỉ in `## dev`) | VERIFIED |
| Commit sau khi sửa | Không có. Chưa commit, chưa push | VERIFIED |
| Python thực tế | 3.14.7 (`.venv`) | VERIFIED |
| Python theo CI và AGENTS.md | 3.12. Máy không có 3.12 (có 3.11, 3.13, 3.14) | VERIFIED; **khác biệt**, xem mục 5 |
| pydantic | 2.13.5 (pyproject `>=2.11,<3`) | VERIFIED |
| SHA hợp đồng v1 | khớp `contract.lock.json` (validator xác nhận) | VERIFIED |

## 1. Baseline trước khi sửa

Chạy từ gốc `ai-service` bằng `.venv\Scripts\python.exe`. Dòng đầu là lệnh, dòng sau là mã thoát và kết quả.

| Lệnh | Mã thoát | Kết quả |
| --- | --- | --- |
| `python -m ruff check .` | 0 | `All checks passed!` |
| `python -m pytest -o addopts="" -q -p no:warnings -p no:cacheprovider` | 0 | `172 passed in 3.02s` |
| `python scripts/validate_ai_contract.py` | 0 | `OpenAPI 3.1, fixtures and pinned checksum validated.` |
| `python -m evaluation.run_classification` | 0 | Smoke 11 dòng. Ghi đè `evaluation/reports/classification-baseline.json` (file này bị `.gitignore`, không theo dõi trong Git; bản cũ không còn) |
| `python -m compileall -q src evaluation scripts` | 0 | Không lỗi |

Ghi chú: `addopts = "-q"` trong `pyproject.toml` làm lệnh `pytest` thường không in dòng tổng kết; dòng `172 passed` có được khi bỏ `addopts`.

## 2. Thành phần đã có (CURRENT)

| Thành phần | Vị trí | Ghi chú |
| --- | --- | --- |
| Taxonomy 11 mã Category, Impact, Urgency | `src/supportflow_ai/domain/classification.py` | Enum nguồn duy nhất trong mã. Trùng contract v1 |
| Hợp đồng v1 và validator | `contracts/ai/v1/openapi.yaml`, `contract.lock.json`, `scripts/validate_ai_contract.py` | Không đổi trong lượt A |
| Port phân loại | `src/supportflow_ai/ports/classifier.py` (`TicketClassifier`: `name`, `ready`, `model_version`, `classify`) | Đúng với kỳ vọng |
| Provider `rule` | `adapters/classifiers/rule_based.py`, `severity_rules.py` | Từ khóa cho Category. Impact và Urgency chỉ phát `High` theo rubric E0 |
| Provider `noop` | `adapters/classifiers/noop.py` | Trả 503 có kiểm soát. Mặc định khi không cấu hình |
| Khung provider `ml` (chưa đăng ký) | `adapters/classifiers/ml/{text,artifact,inference}.py` | `config.py` chỉ nhận `noop` và `rule`. Chưa có mô hình |
| Chuẩn hóa văn bản dùng chung | `ml/text.py`: `normalize` (NFKC, casefold, gộp khoảng trắng), `strip_diacritics`, `compose_input`, `PREPROCESSING_VERSION = "1"` | Thiết kế để huấn luyện và suy luận gọi cùng hàm (ml-classifier-plan mục 4.2) |
| Runner đánh giá | `evaluation/run_classification.py`, `metrics.py`, `DATASET.md` | Đọc JSONL, kiểm `MANIFEST.json` (SHA-256) nếu có, `--routing-map`, `--robustness` |
| Dữ liệu smoke | `evaluation/sample-classification.jsonl` (11 dòng, mỗi Category một dòng) | **Không phải gold set** (`DATASET.md`) |
| Hướng dẫn gán nhãn | `docs/plan/g2-huong-dan-gan-nhan.md` (CAT-2026-01, SEV-2026-01) | Chưa có dữ liệu gán |
| Enum đối chiếu Backend và PriorityMatrix | `docs/g1-doi-chieu-enum.md` | Impact và Urgency khớp contract |
| Rubric Impact/Urgency E0 | `docs/plan/g1-de-xuat-quyet-dinh.md` (chấp nhận 2026-11-16) | Chỉ có quy tắc High. Low và Medium chưa duyệt |
| Kế hoạch dữ liệu | `docs/ml-classifier-plan.md` mục 6 | Nguồn A, B, C, D; quy mô là `[cần duyệt]` |
| Kiểm thử hiện có | `tests/unit`, `tests/integration`, `tests/contract` (172 test) | Trước khi sửa |
| Ranh giới kiến trúc | `tests/unit/test_architecture_boundaries.py` | `supportflow_ai` không import `training` hay `evaluation`; `training/` được import `supportflow_ai` |
| Knowledge (P2, đóng băng) | `ports/knowledge.py` (`BatchEmbedder`), `adapters/embedders/local_e5.py`, `contracts/ai/knowledge-index/v1` | Không dùng cho dữ liệu huấn luyện |

## 3. Còn thiếu (CURRENT: không có)

| Thiếu | Ghi chú |
| --- | --- |
| Dữ liệu thật và gold | Không có. Chỉ có 11 dòng smoke |
| Schema dữ liệu huấn luyện | Lượt A đã thêm `training/data_pipeline/schema.py` (xem `data_contract.md`) |
| Thư mục `training/`, `docs/data/`, `tests/data/`, `data/` | Không tồn tại trước lượt A. `training/` và `tests/data/` đã thêm ở lượt A; `data/` và `docs/data/` còn lại |
| Nhập liệu, khử PII, chuẩn hóa, khử trùng lặp | Chưa có |
| Adapter tải `tasksource/it-support-tickets` | Chưa có. Cần kiểm tra truy cập và giấy phép ở lượt B |
| Dịch thuật public_translated, synthetic | Chưa có. Dịch bằng dịch vụ ngoài đang `[cần duyệt]` (ml-classifier-plan mục 6.1, 11.2) |
| Scenario cards và template khảo sát | Chưa có |
| Công cụ gộp nhãn, kappa, hàng đợi phân xử | Chưa có. Kappa chỉ tính khi có dữ liệu gán thật |
| Chia tập, quality gate, manifest YAML | Chưa có |
| Mục `data/` trong `.gitignore` | Chưa có |
| Kiểm thử pipeline dữ liệu | Chưa có. Lượt A chỉ có test schema |

## 4. Có thể tái sử dụng (REUSE)

- `domain.classification.Category`, `Impact`, `Urgency`: nguồn enum cho schema dữ liệu. Đã dùng ở lượt A.
- `adapters.classifiers.ml.text`: `normalize`, `strip_diacritics`, `compose_input`. Pipeline D3 phải gọi lại các hàm này để `text_normalized` khớp với suy luận. Không viết bản chuẩn hóa thứ hai.
- `evaluation/run_classification.py` và cơ chế `MANIFEST.json`: dùng cho gold khi xuất sang định dạng runner (lượt C).
- `severity_rules.infer_severity`: chỉ dùng như bằng chứng để người gán đối chiếu. Không dùng làm nhãn.
- `docs/plan/g2-huong-dan-gan-nhan.md`: nguồn của `docs/data/labeling_guideline.md` ở lượt B. Không sao chép thành hai bản.
- Cấu hình ruff và pytest của `pyproject.toml`; pydantic đã có trong dependency runtime.

## 5. Khác biệt giữa mã hiện hành và prompt (DIFF)

| # | Prompt | Repo hiện hành | Xử lý trong lượt A |
| --- | --- | --- | --- |
| 1 | Port `TextEmbedder` | Không còn (đã xóa ở D1 của ml-classifier-plan). Chỉ có `BatchEmbedder` trong `ports/knowledge.py` | Không tạo lại. Ghi nhận |
| 2 | `source` gồm `public_translated` | g2 mục 7 và `DATASET.md` ghi `public`; ml-plan dùng nhãn nguồn A/B/C/D | Theo prompt (`public_translated`). **Cần duyệt** |
| 3 | `split` gồm `calibration`, `challenge` | g2 mục 7: `train/validation/test`; `DATASET.md`: `train/dev/gold` | Theo prompt. Runner cần ánh xạ. **Cần duyệt** |
| 4 | `guideline_version` là một chuỗi | g2 có hai phiên bản: `CAT-2026-01` (Category) và `SEV-2026-01` (Impact, Urgency) | Schema nhận một chuỗi. Cách ghép là quyết định mở |
| 5 | Impact và Urgency có Low, Medium, High, null | g2 chỉ gán High hoặc bỏ trống. Contract v1 không có unknown và có Low, Medium, High | Schema cho Low, Medium, High, null. Rubric Low và Medium là quyết định mở (g1 mục 2.2) |
| 6 | Manifest `manifest.yaml` | Runner đọc `MANIFEST.json` (SHA-256, số mẫu) | Chưa tạo manifest ở lượt A. Quyết định mở |
| 7 | Dữ liệu v1 ở `data/v1/` (CSV), `data/` nằm trong `.gitignore` | ml-plan mục 6 và mục 9 đặt dữ liệu ở `evaluation/data/v1/` (JSONL), nguồn A nằm trong Git | Quyết định mở về vị trí và việc đưa vào Git (lượt B) |
| 8 | Train 800–1.200, ít nhất 50 mỗi Category | ml-plan mục 6.3: train và dev 100–150 mỗi Category, chia 80/20 | ESTIMATE. Cần chốt |
| 9 | Dịch ticket tiếng Anh bằng công cụ | ml-plan mục 6.1 (nguồn D) và 11.2: dịch bằng dịch vụ ngoài `[cần duyệt]`. AGENTS.md mục 5: không gọi API bên ngoài | Chưa làm. Chờ quyết định |
| 10 | Python 3.12 | `.venv` là 3.14.7 | Kiểm thử ở 3.14.7. Chưa kiểm thử ở 3.12 vì máy không có |
| 11 | `data/` trong `.gitignore` | Chưa có | Thêm ở lượt B, khi tạo `data/` |
| 12 | `requester_category` | ml-plan 6.1 (nguồn C): cần Backend thêm `RequesterCategoryId` | Trường có trong schema. Nguồn dữ liệu chưa có |
| 13 | Tier L1, L2, L3 | Backend chưa có `RoutingRule` (ADR-016, đợt B2). Tier không có trong mã | Trường nullable, PROPOSED |
| 14 | Trường `disagreement` cho gold | Không có trong g2 hay ml-plan | Thêm như trường mở rộng (PROPOSED). Lý do ở `data_contract.md` mục 3 |

## 6. Quyết định thiết kế còn mở (snapshot ngày 2026-11-20, trước khi xác nhận; xem mục 8)

1. Vị trí dữ liệu v1: `data/` (không commit dữ liệu, chỉ manifest, checksum và fixture) hay `evaluation/data/v1/` (JSONL, nguồn A nằm trong Git như ml-plan). Ảnh hưởng lượt B và C.
2. Định dạng dữ liệu: CSV (prompt) hay JSONL (runner). Đề xuất: lưu JSONL theo schema mới và xuất CSV khi cần.
3. Manifest: `manifest.yaml` (prompt) hay `MANIFEST.json` (runner). Đề xuất: giữ `MANIFEST.json` cho runner.
4. Tên `source` (`public_translated` hay `public`) và tập `split` (có `calibration`, `challenge` hay không).
5. Rubric Low và Medium cho Impact và Urgency (g1 mục 2.2, ml-plan 6.4). Hiện chỉ có High.
6. Cách ghi `guideline_version` khi có hai phiên bản (CAT và SEV).
7. Cột `disagreement`: đề xuất đưa vào schema mở rộng. Cần nhóm xác nhận.
8. Tier L1, L2, L3 (PROPOSED, ngoài P0).
9. Quy mô mẫu và ngưỡng kappa. Ngưỡng do nhóm đặt trước khi gán chính thức.
10. Dịch thuật và synthetic bằng dịch vụ ngoài (ml-plan 11.2). Chưa được phép.
11. Retention ticket thật (ADR-AI-05). Chưa chốt.
12. Nguồn `requester_category` và bảng routing từ Backend. Chưa có.
13. Cập nhật `AGENTS.md` mục 1 và `docs/architecture.md` khi có `training/`. AGENTS.md mục 4 chỉ cho sửa khi nhiệm vụ yêu cầu, nên lượt A chưa sửa. Cần người dùng quyết định.

## 7. Điều kiện xuất phát cho lượt B

- Schema và taxonomy đã có, có test (xem `data_contract.md`).
- Chưa có dữ liệu thật. Lượt B chỉ dựng công cụ, template và fixture kỹ thuật. Không có số liệu dataset nào được báo cáo.
- Cần người dùng chốt các mục 6.1 đến 6.4 trước khi xuất dữ liệu chính thức ở lượt C.

## 8. Kết quả xác nhận ngày 2026-11-20

| Mục | Quyết định | Nơi thực thi |
| --- | --- | --- |
| 6.1 Vị trí dữ liệu | Làm việc trong `data/` (gitignore). Bản v1 sau quality gate PASS mới vào `evaluation/data/v1/` | `.gitignore` (`/data/`), `data_contract.md` mục 10 |
| 6.2 Manifest | Giữ `MANIFEST.json`. Không tạo `manifest.yaml` | `data_contract.md` mục 10 |
| 6.3 Định dạng cũ | Schema mới theo prompt. Hàm ánh xạ có test. `public`, `dev`, `gold` bị từ chối vì chưa xác nhận ngữ nghĩa. Không sửa file cũ | `legacy.py`, `test_legacy_mapping.py`, `data_contract.md` mục 8 |
| 6.4 Rubric Low, Medium | PROPOSED. Schema cho phép cả ba mức. Không gán nhãn Low, Medium thật. Giữ g2 | `data_contract.md` mục 4 |
| 6.5 Disagreement | Bỏ cờ `disagreement`. Lưu `label_a`, `label_b` theo trục, kèm `adjudication_reason`. Gold có bất đồng bắt buộc có lý do | `schema.py`, `data_contract.md` mục 3, 7 |
| 6.6 Phiên bản hướng dẫn | Giữ `guideline_version` ở lõi. Thêm `guideline_versions` theo trục. Validator kiểm khớp và tiền tố | `schema.py`, `data_contract.md` mục 7 |
| 6.7 Dịch thuật | Lượt B không dịch. Chỉ adapter, template, pipeline nhập bản dịch đã kiểm. Không gọi dịch vụ ngoài | Lượt B |
| AGENTS.md | Được sửa tối thiểu (thêm `training/`, `docs/data/`). Diff trình duyệt trước, commit riêng | Chờ duyệt |
| Python 3.12 | Baseline chạy trên Python 3.12.16 trước commit lượt A, nhánh `feat/data-foundation-a` từ `dev` | Xem báo cáo bàn giao |

Câu hỏi về "nguồn A" trong ml-plan mục 6.1 được trả lời trong báo cáo bàn giao, không ghi vào tài liệu này.
