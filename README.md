# SupportFlow AI Service

Dịch vụ suy luận AI nội bộ (FastAPI, không lưu trạng thái) cho hệ thống **SupportFlow IT Service Desk**. Toàn bộ mô hình phân loại phiếu tiếng Việt (`TF-IDF + Linear` kết hợp ngữ nghĩa `local-e5` ở bản hybrid) và nhúng tri thức (`intfloat/multilingual-e5-small`) chạy **100% cục bộ trên CPU**, không gửi dữ liệu phiếu ra dịch vụ LLM bên ngoài.

- **Phân loại phiếu IT (11 danh mục + mức `High` Impact/Urgency)**: ứng viên hybrid `tfidf-e5-hybrid@v1.2.0` (E3b-Cal) ghim SHA-256 tại [ml-artifact.lock.json](ml-artifact.lock.json) — Test Macro-F1 `0.9211`, Recall `SEC` `100%`, Coverage `91.2%`, Selective Acc `96.3%`, ECE `0.044`, Challenge Macro-F1 `0.8016` (Selective Acc `100%`), CPU p95 `96.6 ms`, gói nén `4.14 MB`. Tái sử dụng `local-e5` có sẵn trong RAM và tự động hạ cấp về nhánh E1 khi `local-e5` tắt hoặc bận.
- **Chuẩn bị chỉ mục tri thức & RAG**: chia khối Markdown, tạo vector 384 chiều (`local-e5`) và tổng hợp trích dẫn phục vụ luồng `pgvector` ở Backend.
- **Tách biệt an toàn (Stateless)**: không truy cập DB nghiệp vụ, không nhận JWT người dùng cuối, không ghi log nội dung phiếu hay token; xác thực qua S2S Bearer token.

---

## Kiến trúc & cấu trúc thư mục

Backend ASP.NET Core (`ai-it-service-desk`) sở hữu dữ liệu nghiệp vụ, phân quyền, vòng đời phiếu, Priority, HITL và audit. `ai-service` chỉ nhận request S2S và trả gợi ý/vector:

```mermaid
flowchart LR
    BE["Backend ASP.NET Core\n(ai-it-service-desk)"] -->|"S2S Bearer (HTTP)"| API["FastAPI API\nsrc/supportflow_ai/api"]
    API --> APP["Application Use Cases\napplication/"]
    APP --> PORTS["Ports\nports/"]
    ADAPT["Adapters (adapters/)\n• ml (tfidf-e5-hybrid@v1.2.0)\n• rule / noop\n• local-e5 + chunker"] --> PORTS
    APP --> DOM["Domain\ndomain/"]
```

```text
ai-service/
├── src/supportflow_ai/   # Mã nguồn runtime (api, application, domain, ports, adapters)
├── contracts/ai/         # Hợp đồng phân loại v1 (ghim từ Backend) & hợp đồng Knowledge
├── training/             # Pipeline dữ liệu (PII, dedup, split, quality gate) & trainer E1/E3b
├── evaluation/           # Runner đánh giá, metrics, fixture smoke & báo cáo so sánh
├── scripts/              # Tải artifact/model, kiểm tra hợp đồng, smoke test & benchmark
├── tests/                # Kiểm thử unit, integration, contract & data pipeline
└── docs/                 # Kiến trúc, đối chiếu Backend, kế hoạch ML & tài liệu dữ liệu
```

### Trạng thái capability

| Capability | Trạng thái | Ghi chú |
| --- | --- | --- |
| Phân loại phiếu (`POST /v1/ticket-classifications`) | **Sẵn sàng** | Hợp đồng v1, Bearer S2S, body ≤ 64 KiB, hỗ trợ `ml` / `rule` / `noop` |
| Mô hình ML cục bộ (`ml`) | **Sẵn sàng (`v1.2.0`)** | Bản hybrid `tfidf-e5-hybrid@v1.2.0` đóng gói mặc định vào `/opt/ml-model` ở Docker stage `embeddings` (tự fallback E1 nếu tắt `local-e5`) |
| Baseline luật (`rule`) & `noop` | **Sẵn sàng** | `rule` dùng từ khóa + rubric E0 (`High`-only, `score: null`); `noop` trả `503` |
| Pipeline dữ liệu & khử PII | **Sẵn sàng** | `training/data_pipeline/` (`pii.py`, dedup, split, 19 cổng chất lượng) |
| Chuẩn bị chỉ mục Knowledge (`local-e5`) | **Sẵn sàng phía AI** | `POST /v1/knowledge-indexes:prepare`, `GET /health/embedding`; chờ Backend nối (`AI-09`) |
| Truy vấn embedding & tổng hợp RAG | **Sẵn sàng phía AI** | `POST /v1/embeddings:query`, `POST /v1/rag:synthesize`; chờ Backend nối `pgvector` (`AI-09`) |

---

## Bắt đầu nhanh (Quickstart)

### Yêu cầu môi trường (Prerequisites)

- **Python `>= 3.12`** (CI chạy trên Python `3.12`)
- **Docker** *(chỉ cần khi build/chạy container hoặc kiểm thử `local-e5` đóng gói sẵn)*
- **`GITHUB_TOKEN`** có quyền đọc Release *(chỉ cần khi tải artifact ML từ kho private)*

### 1. Cài đặt & cấu hình `.env`

```bash
git clone https://github.com/supportflow-ai/ai-service.git
cd ai-service

python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# Linux/macOS:        source .venv/bin/activate

python -m pip install -r requirements-runtime.lock -r requirements-ml.txt -e ".[dev]"
cp .env.example .env   # PowerShell: Copy-Item .env.example .env
```

Sinh token dịch vụ (≥ 32 ký tự) và điền vào `SUPPORTFLOW_AI_SERVICE_TOKEN` trong `.env`:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

### 2. Chạy với mô hình `ml` (khuyến nghị) hoặc `rule`

- **Chế độ `rule` (nhanh, không cần tải model)**: `.env.example` đã để sẵn `SUPPORTFLOW_AI_CLASSIFIER_PROVIDER=rule`.
- **Chế độ `ml` (`tfidf-e5-hybrid@v1.2.0`)**: tải artifact đã ghim SHA-256 vào `./ml-artifact` (chạy đầy đủ nhánh hybrid khi bật `local-e5`, hoặc tự động hạ cấp an toàn về E1 nếu không bật embedding):

```bash
# Đặt biến môi trường GITHUB_TOKEN trước nếu repo ở chế độ private
python scripts/download_ml_artifact.py
```

Sau đó cập nhật 2 dòng trong `.env`:

```dotenv
SUPPORTFLOW_AI_CLASSIFIER_PROVIDER=ml
SUPPORTFLOW_AI_CLASSIFIER_MODEL_DIR=./ml-artifact
```

- *(Tùy chọn)* **Bật `local-e5` ngoài Docker**: cài thêm PyTorch CPU và phụ thuộc embedding giống `Dockerfile`, rồi tải cache model về `./models`:

```bash
python -m pip install --index-url https://download.pytorch.org/whl/cpu torch==2.9.0
python -m pip install -r requirements-embeddings.txt
python scripts/download_embedding_model.py --cache-dir ./models
```

Đặt `SUPPORTFLOW_AI_EMBEDDING_PROVIDER=local-e5` và `SUPPORTFLOW_AI_EMBEDDING_CACHE_DIR=./models` trong `.env`.

### 3. Khởi động & kiểm tra hoạt động

```bash
uvicorn supportflow_ai.main:create_app --factory --reload --host 127.0.0.1 --port 8000
```

Kiểm tra readiness (kỳ vọng HTTP `200`) và gọi thử phân loại:

```bash
curl -s http://127.0.0.1:8000/health/ready

curl -s -X POST http://127.0.0.1:8000/v1/ticket-classifications \
  -H "Authorization: Bearer <SUPPORTFLOW_AI_SERVICE_TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{
    "requestId": "00000000-0000-0000-0000-000000000001",
    "ticketId": "00000000-0000-0000-0000-000000000002",
    "ticketRevision": 1,
    "inputHash": "e737e044b7ef976a6f2f2e97f1f2aaee633a2205cc16d051316bf2139d5dc02c",
    "title": "VPN issue",
    "description": "Cannot connect"
  }'
```

Phản hồi minh họa từ [contracts/ai/v1/fixtures.json](contracts/ai/v1/fixtures.json) (`rule` trả `"score": null`; `ml` trả xác suất đã hiệu chuẩn trong `[0, 1]`):

```json
{
  "requestId": "00000000-0000-0000-0000-000000000001",
  "ticketId": "00000000-0000-0000-0000-000000000002",
  "ticketRevision": 1,
  "inputHash": "e737e044b7ef976a6f2f2e97f1f2aaee633a2205cc16d051316bf2139d5dc02c",
  "suggestions": [
    {
      "field": "category",
      "value": "VPN",
      "score": null
    }
  ]
}
```

---

## API nội bộ & cấu hình môi trường

### Danh sách endpoint

| Method & Path | Xác thực | Giới hạn body | Hợp đồng / Đặc tả |
| --- | --- | --- | --- |
| `POST /v1/ticket-classifications` | Bearer S2S | 64 KiB *(cấu hình)* | [contracts/ai/v1/README.md](contracts/ai/v1/README.md) · [fixtures.json](contracts/ai/v1/fixtures.json) |
| `POST /v1/knowledge-indexes:prepare` | Bearer S2S | 1 MiB | [contracts/ai/knowledge-index/v1/openapi.json](contracts/ai/knowledge-index/v1/openapi.json) · [fixtures.json](contracts/ai/knowledge-index/v1/fixtures.json) |
| `POST /v1/embeddings:query` | Bearer S2S | 32 KiB | [docs/architecture.md](docs/architecture.md) |
| `POST /v1/rag:synthesize` | Bearer S2S | 256 KiB | [docs/architecture.md](docs/architecture.md) |
| `GET /health/live` · `/health/ready` · `/health/embedding` | Không | — | Kiểm tra tiến trình, phân loại và embedding độc lập |

### Bảng biến môi trường đầy đủ (`.env.example`)

| Biến môi trường | Mặc định (`config.py`) | Mô tả |
| --- | --- | --- |
| `SUPPORTFLOW_AI_ENVIRONMENT` | `development` | `development`, `test`, `staging`, `production` |
| `SUPPORTFLOW_AI_AUTH_ENABLED` | `true` | Chỉ cho phép `false` ở `development` và `test` |
| `SUPPORTFLOW_AI_SERVICE_TOKEN` | **bắt buộc** | Bearer S2S chính (≥ 32 ký tự, không khoảng trắng đầu/cuối, cấm placeholder) |
| `SUPPORTFLOW_AI_ADDITIONAL_SERVICE_TOKEN` | trống | Token thứ hai khi 1 runtime AI phục vụ chung nhiều môi trường Backend |
| `SUPPORTFLOW_AI_CLASSIFIER_PROVIDER` | `noop` *(image: `ml`)* | `noop`, `rule` hoặc `ml` |
| `SUPPORTFLOW_AI_CLASSIFIER_MODEL_DIR` | trống *(image: `/opt/ml-model`)* | Bắt buộc khi provider là `ml` |
| `SUPPORTFLOW_AI_ALLOW_DEV_STUB` | `false` | Cho nạp artifact `dev-stub` (chỉ `development`/`test`) |
| `SUPPORTFLOW_AI_CLASSIFIER_MAX_CONCURRENCY` | `2` | Số suy luận ML song song (`1..16`) |
| `SUPPORTFLOW_AI_CLASSIFIER_MAX_QUEUE` | `16` | Độ sâu hàng chờ (`0..256`; quá tải trả `503 classifier_busy`) |
| `SUPPORTFLOW_AI_CLASSIFIER_QUEUE_TIMEOUT_S` | `3.0` | Thời gian chờ tối đa trong hàng (`(0, 4]` giây) |
| `SUPPORTFLOW_AI_EMBEDDING_PROVIDER` | `noop` | `noop` hoặc `local-e5` |
| `SUPPORTFLOW_AI_EMBEDDING_CACHE_DIR` | trống *(image: `/opt/models`)* | Thư mục cache offline của `multilingual-e5-small` |
| `SUPPORTFLOW_AI_LOG_LEVEL` | `INFO` | Mức log JSON có cấu trúc |
| `SUPPORTFLOW_AI_MAX_REQUEST_BYTES` | `65536` | Giới hạn body phân loại (`1024..1048576` byte) |

---

## Kiểm thử & đóng gói Docker

Chạy bộ kiểm tra giống CI:

```bash
ruff check .
pytest
python scripts/validate_ai_contract.py
python -m evaluation.run_classification
python -m compileall -q src evaluation scripts
```

*(Lưu ý: `evaluation/sample-classification.jsonl` chỉ là 11 mẫu smoke, không phải gold set).*

Build image Docker cục bộ (tải artifact vào `ml-artifact/` trước khi build):

```bash
python scripts/download_ml_artifact.py

# Image đầy đủ (stage cuối `embeddings`: có sẵn ml-artifact + local-e5, mặc định provider=ml)
docker build -t ghcr.io/supportflow-ai/ai-service:local .

# Hoặc chỉ build stage phân loại nhẹ (`ml`, không kèm torch/embeddings)
docker build --target ml -t ghcr.io/supportflow-ai/ai-service:ml-local .
```

CI trên nhánh `staging` tự động chạy smoke HTTP trong container (`rule`, `noop`, `ml` và `ml` + `local-e5`) và phát hành image bất biến theo digest lên GHCR. Việc bật/triển khai lên server dùng chung thực hiện qua repo `supportflow-ai-infra`.

---

## Bảo mật & đóng góp

### Nguyên tắc bảo mật
- Không truyền end-user JWT sang AI Service; không cấp credential database nghiệp vụ.
- Không ghi log `title`, `description`, `content`, vector hoặc token.
- Xác thực mặc định bật, không có secret mặc định; luôn đặt dịch vụ trong mạng nội bộ (không mở cổng công khai).

### Quy trình đóng góp & mở rộng provider
- Luồng nhánh chuẩn: tạo nhánh từ `dev` → mở PR vào `dev` → ghép `dev → staging → main` (chi tiết quy ước commit, PR và ranh giới liên kho xem tại [AGENTS.md](AGENTS.md) và [docs/team-handbook.md](docs/team-handbook.md)).
- Thêm provider phân loại mới: triển khai `TicketClassifier` trong `src/supportflow_ai/adapters/classifiers/`, giữ đầu ra trong `ClassificationPrediction`, đăng ký tại `bootstrap.py`, bổ sung test và benchmark trên cùng tập đánh giá.

---

## Tài liệu chuyên sâu

- **Kiến trúc & tích hợp**: [docs/architecture.md](docs/architecture.md) · [docs/backend-alignment.md](docs/backend-alignment.md) · [contract.lock.json](contract.lock.json)
- **Huấn luyện & đánh giá ML**: [docs/ml-classifier-plan.md](docs/ml-classifier-plan.md) · [evaluation/reports/comparison-e0-e1-e2.md](evaluation/reports/comparison-e0-e1-e2.md) · [evaluation/DATASET.md](evaluation/DATASET.md) · [training/README.md](training/README.md)
- **Knowledge & dữ liệu**: [docs/knowledge-index-pipeline.md](docs/knowledge-index-pipeline.md) · [docs/data/taxonomy.md](docs/data/taxonomy.md) · [docs/data/data_pipeline_runbook.md](docs/data/data_pipeline_runbook.md)

## Giấy phép (License)

Dự án nội bộ thuộc tổ chức **SupportFlow AI** — hiện chưa phát hành tệp `LICENSE` công khai (`[CẦN BỔ SUNG]` nếu mở mã nguồn).
