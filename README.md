# SupportFlow AI Service

Dịch vụ FastAPI không lưu trạng thái cung cấp API nội bộ (S2S) cho SupportFlow IT Service Desk: phân loại phiếu bằng mô hình học máy cục bộ (`ml`), chuẩn bị chỉ mục Knowledge (`local-e5`) và tổng hợp trích xuất RAG. Backend ASP.NET Core sở hữu dữ liệu nghiệp vụ, phân quyền, HITL, persistence và audit.

## Chỉ mục tài liệu

- Kiến trúc và hợp đồng: [kiến trúc AI Service](docs/architecture.md) · [đối chiếu Backend–AI](docs/backend-alignment.md) · [hợp đồng phân loại v1](contracts/ai/v1/README.md) · [bản ghim v1](contract.lock.json)
- Mô hình và đánh giá: [kế hoạch classifier](docs/ml-classifier-plan.md) · [báo cáo so sánh E0/E1/E2](evaluation/reports/comparison-e0-e1-e2.md) · [đặc tả dataset](evaluation/DATASET.md) · [hướng dẫn train E1](training/README.md)
- Knowledge & Embedding: [pipeline Knowledge](docs/knowledge-index-pipeline.md)
- Quy trình làm việc: [cẩm nang chung](docs/team-handbook.md) · [quy tắc của kho](AGENTS.md)

## Trạng thái capability

| Capability | Trạng thái |
| --- | --- |
| Classification contract v1 & FastAPI endpoint | Có (`POST /v1/ticket-classifications`, Bearer S2S, giới hạn body 64 KiB) |
| NoOp provider / controlled 503 | Có (mặc định trong `config.py` để fail-fast khi chưa cấu hình) |
| Rule-based baseline (`rule`) | Category theo từ khóa (`OTHER` cho từ khóa máy chủ/hạ tầng) + rubric E0 (`High`-only cho Impact/Urgency, `score: null`) |
| Model phân loại học máy (`ml`) | Ứng viên `tfidf-lr@v1.1.0` ghim tại [ml-artifact.lock.json](ml-artifact.lock.json) (đóng gói mặc định vào `/opt/ml-model` ở stage `embeddings`). Trên `test` (330 mẫu thật): Macro-F1 `0.9092`, Coverage `93.9%`, Selective Acc `93.9%`, Recall `SEC` `100%`; trên `challenge` (70 mẫu khó): Macro-F1 `0.7832`, Selective Acc `98.4%`; CPU p95 `21.4 ms`, archive `3.96 MB` |
| Pipeline dữ liệu & khử PII | Có trong `training/data_pipeline/` (`pii.py`, dedup, split, quality gate 19 kiểm tra) |
| Embedding CPU E5 & chuẩn bị chỉ mục Knowledge | Có (`POST /v1/knowledge-indexes:prepare`, `GET /health/embedding`, model `intfloat/multilingual-e5-small` 384 chiều); chờ Backend nối (`AI-09`) |
| Truy vấn embedding & tổng hợp RAG | Có (`POST /v1/embeddings:query`, `POST /v1/rag:synthesize`); chờ Backend nối `pgvector` (`AI-09`) |

## Chạy local

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate

python -m pip install -r requirements-runtime.lock -r requirements-ml.txt -e ".[dev]"
cp .env.example .env
# Sinh token riêng (>= 32 ký tự) và đặt vào SUPPORTFLOW_AI_SERVICE_TOKEN trong .env:
python -c "import secrets; print(secrets.token_urlsafe(48))"
# Tải artifact ML đã ghim (nếu chạy với SUPPORTFLOW_AI_CLASSIFIER_PROVIDER=ml):
python scripts/download_ml_artifact.py
uvicorn supportflow_ai.main:create_app --factory --reload --host 127.0.0.1 --port 8000
```

PowerShell: `Copy-Item .env.example .env`.

### Các endpoint nội bộ

```text
POST /v1/ticket-classifications      (S2S, phân loại phiếu v1, body <= 64 KiB)
POST /v1/knowledge-indexes:prepare   (S2S, chuẩn bị chỉ mục Knowledge, body <= 1 MiB)
POST /v1/embeddings:query            (S2S, sinh vector truy vấn theo profileId, body <= 32 KiB)
POST /v1/rag:synthesize              (S2S, tổng hợp trích xuất từ các chunk đã truy hồi, body <= 256 KiB)
GET  /health/live
GET  /health/ready
GET  /health/embedding
```

Request và response minh họa lấy từ [fixture phân loại v1](contracts/ai/v1/fixtures.json) với header `Authorization: Bearer <SUPPORTFLOW_AI_SERVICE_TOKEN>`:

```json
{
  "requestId": "00000000-0000-0000-0000-000000000001",
  "ticketId": "00000000-0000-0000-0000-000000000002",
  "ticketRevision": 1,
  "inputHash": "e737e044b7ef976a6f2f2e97f1f2aaee633a2205cc16d051316bf2139d5dc02c",
  "title": "VPN issue",
  "description": "Cannot connect"
}
```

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

Chi tiết hợp đồng và readiness: [docs/architecture.md#contract-boundary](docs/architecture.md#contract-boundary).

### Cấu hình provider phân loại

| Biến môi trường | Mặc định (`config.py`) | Ghi chú |
| --- | --- | --- |
| `SUPPORTFLOW_AI_CLASSIFIER_PROVIDER` | `noop` *(image mặc định `ml`)* | `noop`, `rule` hoặc `ml` |
| `SUPPORTFLOW_AI_CLASSIFIER_MODEL_DIR` | trống *(image `/opt/ml-model`)* | Bắt buộc khi provider là `ml` |
| `SUPPORTFLOW_AI_ALLOW_DEV_STUB` | `false` | Chỉ cho phép trong `development` và `test` |
| `SUPPORTFLOW_AI_CLASSIFIER_MAX_CONCURRENCY` | `2` | Số suy luận song song, từ 1 đến 16 |
| `SUPPORTFLOW_AI_CLASSIFIER_MAX_QUEUE` | `8` | Số request chờ, từ 0 đến 256 (quá giới hạn trả `503 classifier_busy`) |
| `SUPPORTFLOW_AI_CLASSIFIER_QUEUE_TIMEOUT_S` | `3.0` | Thời gian chờ tối đa trong hàng, trong khoảng `(0, 4]` giây |

## Kiểm thử và đóng gói Docker

```bash
ruff check .
pytest
python scripts/validate_ai_contract.py
python -m evaluation.run_classification
python -m compileall -q src evaluation scripts
```

`evaluation/sample-classification.jsonl` chỉ là smoke data, không phải gold set.

- Tải và xác minh artifact trước khi build: `python scripts/download_ml_artifact.py`
- Build image đầy đủ (`ml` + `local-e5`, stage cuối `embeddings`): `make docker-build`
- Build riêng stage phân loại (`ml`): `docker build --target ml -t ghcr.io/supportflow-ai/ai-service:ml-local .`
- CI trên `staging` tự động build, kiểm thử HTTP trong container (`rule`, `noop`, `ml`, `local-e5`) và publish image bất biến lên GHCR theo digest. Việc triển khai lên môi trường dùng chung thực hiện qua workflow bên `supportflow-ai-infra`.

## Thêm provider mới

1. Triển khai `TicketClassifier` trong `src/supportflow_ai/adapters/classifiers/`;
2. Giữ đầu ra trong domain `ClassificationPrediction`;
3. Đăng ký provider trong `bootstrap.py`;
4. Thêm contract/integration tests và benchmark trên cùng tập đánh giá trước khi chọn làm mặc định.

## Bảo mật

- Không truyền end-user JWT sang AI Service; không cấp credential DB nghiệp vụ; không log `title`/`description`/`content`/vector/token.
- Xác thực S2S mặc định bật và **không có token mặc định**; chỉ `development`/`test` mới cho phép tắt auth. Giới hạn body mặc định 64 KiB.
- Runtime AI dùng chung hỗ trợ thêm `SUPPORTFLOW_AI_ADDITIONAL_SERVICE_TOKEN` (khác token chính, ≥ 32 ký tự, không khoảng trắng đầu/cuối, nạp qua secret ngoài Git). Đặt dịch vụ trong mạng nội bộ, không mở cổng công khai.
