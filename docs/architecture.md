# Kiến trúc AI Service

`ai-service` là dịch vụ FastAPI không lưu trạng thái (stateless), cung cấp năng lực suy luận cục bộ cho SupportFlow AI. Backend ASP.NET Core (`ai-it-service-desk`) là system of record và sở hữu dữ liệu nghiệp vụ, xác thực người dùng, phân quyền, vòng đời phiếu, Priority, HITL và audit.

## 1. Hướng phụ thuộc (Ports & Adapters)

```text
api (routes: classification, health, knowledge, rag; schemas, auth, middleware, errors)
  -> application (ClassifyTicket, PrepareKnowledgeIndex)
    -> ports (TicketClassifier, BatchEmbedder, MarkdownChunker, TextTokenizer)
         ^
       adapters (classifiers/rule_based, noop, ml/*; embedders/local_e5; markdown_chunker)
    domain (Category/Impact/Urgency, Suggestion, ClassificationPrediction, Knowledge/RAG)

bootstrap.py  chọn và dựng mọi provider theo cấu hình
main.py       create_app: gọi bootstrap, gắn middleware, handler lỗi, router
```

`domain`, `application`, `ports` không import FastAPI, Starlette, torch, transformers, `api`, `adapters` hay `config`; gói `supportflow_ai` không import `evaluation` hay `training`. Ranh giới này được cưỡng chế bởi `tests/unit/test_architecture_boundaries.py`.

## 2. Ranh giới hợp đồng và API nội bộ

Mọi POST dưới đây dùng Bearer dịch vụ (S2S, không nhận end-user JWT) và có giới hạn kích thước body ở tầng ASGI (`LimitRequestBodyMiddleware`):

| Endpoint | Mục đích & Hợp đồng | Giới hạn body |
| --- | --- | --- |
| `POST /v1/ticket-classifications` | Phân loại phiếu theo [hợp đồng v1](../contracts/ai/v1/README.md) (Backend sở hữu, ghim SHA-256 trong `contract.lock.json`) | 64 KiB (mặc định) |
| `POST /v1/knowledge-indexes:prepare` | Chia khối Markdown và tạo vector 384 chiều (`local-e5`) cho snapshot bài viết Knowledge | 1 MiB |
| `POST /v1/embeddings:query` | Sinh vector truy vấn 384 chiều theo `profileId` (dùng chung khóa đồng thời `_capacity`) | 32 KiB |
| `POST /v1/rag:synthesize` | Tổng hợp trích xuất câu trả lời kèm trích dẫn từ các chunk Backend đã truy hồi | 256 KiB |

Nguyên tắc hợp đồng phân loại v1:
- `requestId` và `ticketId` là UUID, `ticketRevision` là số nguyên không âm, `inputHash` là 64 ký tự hex thường do Backend tính; AI Service chỉ kiểm định dạng và echo nguyên trạng.
- `suggestions` có tối đa một phần tử `field/value/score` cho mỗi `category`, `impact`, `urgency` (có thể rỗng khi thiếu tín hiệu). Không trả `priority`, `status`, `assignment`, quyền hay hành động nghiệp vụ.

## 3. Kiểm tra sức khỏe

| Endpoint | Phạm vi kiểm tra |
| --- | --- |
| `GET /health/live` | Tiến trình phản hồi `200` |
| `GET /health/ready` | Readiness phân loại: `rule` trả `200`, `noop` trả `503`, `ml` trả `200` khi nạp thành công artifact đã kiểm SHA-256 (lỗi trả `503`) |
| `GET /health/embedding` | Readiness embedding (`local-e5`): `200` khi sẵn sàng, `503` khi tắt (`noop`) hoặc lỗi |

Các route sức khỏe không yêu cầu Bearer dịch vụ. Dịch vụ không cung cấp `/api/v1/info`; probe vận hành dùng `/health/live`, `/health/ready` và `/health/embedding`. Xem [routes/health.py](../src/supportflow_ai/api/routes/health.py).

## 4. Provider phân loại (`SUPPORTFLOW_AI_CLASSIFIER_PROVIDER`)

Port `TicketClassifier` (`ports/classifier.py`) cung cấp `name`, `ready`, `model_version` và `async classify(title, description)`.

| Provider | `ready` | `score` | Ghi chú |
| --- | --- | --- | --- |
| `noop` *(mặc định trong `config.py`)* | `False` | — | Trả `503 provider_unavailable` có kiểm soát |
| `rule` | `True` | `null` | Baseline từ khóa cho Category + rubric E0 (`High`-only) cho Impact/Urgency |
| `ml` *(mặc định trong Docker image)* | Theo kiểm tra artifact | Đã hiệu chỉnh (`candidate`) hoặc `null` (`dev-stub`) | Nạp artifact ghim SHA-256 trong [ml-artifact.lock.json](../ml-artifact.lock.json) (`tfidf-lr@v1.1.0`) |

Các thành phần trong `adapters/classifiers/ml/`:
- `provider.py`: `MlClassifier` nạp artifact lúc khởi động; lỗi artifact làm `ready = False` (`/health/ready` trả `503`). Impact/Urgency mức `High` lấy từ rubric E0 độc lập với mô hình Category.
- `contract_pin.py`: khóa SHA-256 hợp đồng v1; manifest lệch `classificationContractSha256` bị từ chối.
- `text.py`: tiền xử lý dùng chung cho huấn luyện và suy luận (`PREPROCESSING_VERSION`).
- `artifact.py`: kiểm SHA-256 từng file, chặn path traversal/symlink, áp ngưỡng abstain theo từng trường.
- `inference.py`: `BoundedInference` chạy suy luận CPU trong executor riêng, giới hạn đồng thời và hàng chờ, quá hạn trả `503 classifier_busy`.

Log `classification_completed` ghi `provider`, `model_version` và `hybrid_active` thực tế theo từng request, không ghi nội dung phiếu hay PII. Chi tiết kế hoạch mô hình: [ml-classifier-plan.md](ml-classifier-plan.md).

## 5. Embedding, Knowledge và RAG

- `SUPPORTFLOW_AI_EMBEDDING_PROVIDER` độc lập với phân loại (`noop` hoặc `local-e5`). Adapter `LocalE5Embedder` (`intfloat/multilingual-e5-small`, 384 chiều, chạy CPU ngoại tuyến từ `/opt/models`) được import muộn chỉ trong image `embeddings`.
- Ranh giới RAG: AI Service **không bao giờ** truy cập trực tiếp PostgreSQL của Service Desk. Luồng chuẩn là:
  ```text
  Backend lọc quyền & truy hồi pgvector -> AI Service (/v1/embeddings:query, /v1/rag:synthesize) -> Backend kiểm & trả UI
  ```
- Chi tiết pipeline chuẩn bị chỉ mục: [knowledge-index-pipeline.md](knowledge-index-pipeline.md) · [Đối chiếu Backend](backend-alignment.md).
