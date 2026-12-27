# Huấn luyện ứng viên phân loại (E1)

Mã trong thư mục này không đóng gói vào image runtime (AGENTS.md mục 1). Trainer dùng chung hàm
`model_input` với provider `ml` (`supportflow_ai.adapters.classifiers.ml.text`), nên huấn luyện và suy
luận không lệch tiền xử lý. Chiều ngược lại không được phép: gói `supportflow_ai` không import `training`.

## Môi trường

Python 3.12, cài như README mục "Chạy local" (có `requirements-ml.txt` cho scikit-learn, joblib, numpy).
Artifact ghi phiên bản thư viện đang chạy; provider từ chối nạp nếu môi trường khác.

## Lệnh

Chạy từ gốc repo:

```sh
python -m training.classifier.train --dataset <thư mục có MANIFEST.json> --out <thư mục artifact trống>
```

| Tham số | Mặc định | Ghi chú |
| --- | --- | --- |
| `--status` | `dev-stub` | `candidate` cần phê duyệt AI-06, chi phí AI-07 và cây làm việc sạch |
| `--cost-wrong`, `--cost-triage` | `0.0` cho dev-stub | Bắt buộc khi `candidate`. Dùng để chọn ngưỡng $\tau$ tối thiểu hóa chi phí kỳ vọng trên OOF |
| `--seed` | `20261120` | Cùng seed và cùng dữ liệu cho cùng dự đoán |
| `--artifact-version` | `dev-0` | Theo quy tắc định danh của artifact: chữ thường, số, `.`, `_`, `-` |

Thoát với mã 2 và thông báo `training rejected: <mã>` khi dữ liệu không đạt kiểm tra. Thông báo chỉ là
mã lỗi, không chứa nội dung phiếu.

## Kiểm tra trước khi huấn luyện

- Mọi tệp `.jsonl` trong thư mục phải được liệt kê trong `MANIFEST.json`, và SHA-256 phải khớp. Số mẫu
  (`samples`) cũng phải khớp nếu có.
- Trường quản trị của manifest đều có giá trị không rỗng (xem `evaluation/DATASET.md`).
- Mỗi `split_group_id` thuộc đúng một split. `synthetic` và `public_translated` chỉ ở `train`.
- Category thuộc 11 mã v1. Impact và Urgency nếu có thì là `Low`, `Medium`, `High`.
- Có `train` và `validation`, và `train` có ít nhất hai lớp.
- `candidate` cần `approvalAI06` trong manifest, `--cost-wrong` và `--cost-triage`.
- `--out` phải trống.

`test` và `challenge` chỉ được đọc để kiểm rò rỉ nhóm. Trainer không dùng chúng để fit hay chọn
mô hình.

## Huấn luyện và chọn cấu hình

- Đầu vào: `model_input(title, description)` (có bản bỏ dấu).
- Mô hình: `FeatureUnion` (TF-IDF từ và TF-IDF ký tự `char_wb`) rồi `LogisticRegression` hoặc `LinearSVC`.
- Fit trên `train`. Chọn trong lưới 48 cấu hình (2 estimator × 2 n-gram từ × 2 n-gram ký tự × 3 `C` × 2 `class_weight`) theo macro-F1 trên `validation`. Khi hòa, lấy cấu hình đứng trước trong lưới.
- Hiệu chuẩn: fit trên `train + validation` và hiệu chuẩn `sigmoid` bằng `CalibratedClassifierCV` theo `GroupKFold` trên `split_group_id` (tối đa 5 fold). Dùng xác suất out-of-fold (OOF) để báo ECE và chọn ngưỡng $\tau$ tối thiểu hóa chi phí kỳ vọng cho `candidate` (`dev-stub` giữ $\tau = 0.0$ và provider không phát điểm).

## Đầu ra

- `model.joblib`: pipeline sklearn đã hiệu chuẩn (`CalibratedClassifierCV`). Provider nạp qua `joblib.load` trên các byte đã kiểm SHA.
- `folds.json`: sơ đồ phân chia `groupToFold` của `GroupKFold` để tái lập (được ghi và kiểm SHA trong `manifest.json`).
- `manifest.json` schemaVersion 2:
  - `dataset.sha256` là SHA-256 của chính `MANIFEST.json` của dữ liệu. Vì manifest ghi SHA từng tệp,
    hash này khóa toàn bộ dữ liệu.
  - `splitSha256` là SHA-256 của JSON gọn `[[split_group_id, split], ...]` sắp theo nhóm.
  - `evaluation.sealed` luôn là `CHƯA ĐO`. Kết quả test và challenge do bước đánh giá riêng ghi.

Lượt này không ghi cờ bẩn của cây làm việc vào manifest, vì schema v2 không có khóa cho việc đó.
Khi `--status dev-stub` và cây làm việc có thay đổi, trainer chỉ in cảnh báo ra stderr.

## Huấn luyện ứng viên Hybrid E3b-Cal (`TF-IDF + local-e5`)

`training/classifier/train_hybrid.py` mở rộng quy trình trên bằng cách tái sử dụng bộ nhúng ngoại
tuyến `intfloat/multilingual-e5-small` (revision ghim trong `domain/knowledge.py`) đã có sẵn trong
image `embeddings` cho luồng RAG. Mọi bước chọn prefix (`query:` / `passage:`), trọng số trộn
`w_tfidf`, nhiệt độ hiệu chuẩn `T` và ngưỡng `tau` đều thực hiện hoàn toàn trên `train + validation`
/ OOF theo cùng sơ đồ `GroupKFold(5)`.

```sh
python -m training.classifier.train_hybrid \
    --dataset data/trainer/v1_batch3 \
    --out outputs/ml-hybrid-v1.2.0 \
    --embedding-cache-dir ./models \
    --status candidate \
    --artifact-name tfidf-e5-hybrid \
    --artifact-version v1.2.0 \
    --cost-wrong 3.0 --cost-triage 1.0
```

Đầu ra vẫn giữ `manifest.json` `schemaVersion: 2` (tương thích `scripts/download_ml_artifact.py`),
bổ sung `e5_head.joblib` vào `files` và khối `hybrid` (`headFile`, `embeddingModel`,
`embeddingRevision`, `embeddingDimension`, `textPrefix`, `blendMethod`, `tfidfWeight`,
`temperature`, `fallbackThreshold`). Khi chạy trong `ai-service`, `create_app` tự gắn cùng 1
instance `LocalE5Embedder` dùng chung với RAG; nếu `local-e5` tắt (`noop`) hoặc tạm bận, provider tự
động lùi về nhánh TF-IDF (`model.joblib`) với `fallbackThreshold`.

Đánh giá lại artifact hybrid qua runner chính thức:

```sh
python -m evaluation.run_classification --provider ml \
    --model-dir outputs/ml-hybrid-v1.2.0 \
    --embedding-cache-dir ./models \
    --dataset data/trainer/v1_batch3/test.jsonl --split test --robustness \
    --output evaluation/reports/ml-hybrid-v1.2.0-test.json
```
