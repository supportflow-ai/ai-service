# Đối chiếu Backend – AI Service

Tài liệu tóm tắt ranh giới trách nhiệm, hợp đồng v1 và điểm đồng bộ giữa `ai-service` và Backend (`supportflow-ai/ai-it-service-desk`).

## 1. Hợp đồng phân loại v1 (đã ghim byte)

- Nguồn chuẩn: `ai-it-service-desk/contracts/ai/v1/openapi.yaml` (SHA-256: `ad1d93230158b9ee66c6e3d0843edafcadde97b01bd2adef62265e4cf7f16428`, khớp [contract.lock.json](../contract.lock.json)).
- Danh mục cố định (11 mã): `ACC`, `NET`, `VPN`, `MAIL`, `SW`, `HW`, `PRINT`, `ACCESS`, `EQUIP`, `SEC`, `OTHER`.
- `Impact` / `Urgency`: `Low`, `Medium`, `High`.
- AI Service **không tính lại `inputHash`**, chỉ kiểm định dạng (64 hex thường) và echo nguyên trạng 4 trường tương quan (`requestId`, `ticketId`, `ticketRevision`, `inputHash`).
- AI Service không tính `Priority`, không trả action đặc quyền và không thay đổi dữ liệu nghiệp vụ. `SEC` luôn qua triage thủ công ở Backend.

### PriorityMatrix (Backend sở hữu, AI chỉ dùng bản sao ngoại tuyến khi đánh giá)

| Impact \ Urgency | High | Medium | Low |
| --- | --- | --- | --- |
| **High** | P1 | P2 | P3 |
| **Medium** | P2 | P3 | P4 |
| **Low** | P3 | P4 | P4 |

*(Bản ghi đối chiếu enum lịch sử ngày 16/11/2026: [archive/g1-doi-chieu-enum.md](archive/g1-doi-chieu-enum.md)).*

## 2. Trạng thái tích hợp các luồng

| Luồng | Phía AI Service | Phía Backend & Infra |
| --- | --- | --- |
| **Phân loại phiếu** (`POST /v1/ticket-classifications`) | Đã có provider `ml` (`tfidf-lr@v1.1.0` trong `ml-artifact.lock.json`, mặc định trong image `embeddings`), `rule` và `noop`. | Backend đã có `HttpTicketClassificationService`, `ClassificationCircuit` và luồng HITL (`DecideAiTriageUseCase`). Infra cần bật `AI_CLASSIFIER_PROVIDER=ml` để chạy mô hình thật thay `rule`. |
| **Chuẩn bị chỉ mục Knowledge** (`POST /v1/knowledge-indexes:prepare`) | Đã có chunker Markdown + `local-e5` (384 chiều) + `/health/embedding`. | Chờ Backend nối consumer, job Worker và lưu `pgvector` (`AI-09`). |
| **Truy hồi & RAG** (`POST /v1/embeddings:query`, `POST /v1/rag:synthesize`) | Đã có cả hai endpoint S2S với giới hạn body và khóa đồng thời. | Chờ Backend thay `NoOpEmbeddingService` và nhánh `"NoEvidence"` của `GetTicketRagSuggestionsUseCase` (`AI-09`). |

## 3. Đối chiếu mã lỗi HTTP phân loại

| Mã HTTP | Hành vi runtime tại AI Service | Ghi chú đồng bộ |
| --- | --- | --- |
| `400` | Sai schema, trường lạ (`extra="forbid"`) hoặc `ticketRevision` không phải số nguyên | Khớp hợp đồng v1 |
| `401` | Thiếu hoặc sai Bearer dịch vụ | [api/auth.py](../src/supportflow_ai/api/auth.py) |
| `413` | Vượt giới hạn kích thước body ở tầng ASGI (`detail.code=payload_too_large`) | [api/middleware.py](../src/supportflow_ai/api/middleware.py) |
| `503` | Provider chưa sẵn sàng (`provider_unavailable`), quá tải (`classifier_busy`) hoặc đầu ra lỗi | Backend retry có giới hạn và mở circuit breaker |

## 4. Các điểm mở còn chờ phối hợp liên kho

1. **Bật `ml` trên hạ tầng**: Chuyển `SUPPORTFLOW_AI_CLASSIFIER_PROVIDER` từ `rule` sang `ml` trong `supportflow-ai-infra` và rà `MAX_CONCURRENCY`/`MAX_QUEUE` cho khớp 2 replica API.
2. **Nối Knowledge & RAG (`AI-09`)**: Backend công bố bản chuẩn hợp đồng Knowledge để ghim checksum giống hợp đồng phân loại v1.
3. **Header truy vết phiên bản mô hình (`X-SupportFlow-Model`)**: Giữ nguyên body v1; chỉ thêm response header khi Backend đồng ý (xem [ml-classifier-plan.md](ml-classifier-plan.md) mục 4.3).
