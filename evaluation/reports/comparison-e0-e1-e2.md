# Báo cáo so sánh thực nghiệm mô hình phân loại phiếu IT: E0 vs E1 vs E2 vs E3b-Cal

- **Tập dữ liệu**:
  - `v1-1488` (`MANIFEST.json` SHA-256 `3e6da29e020b...`, 0 rò rỉ `split_group_id`): `train`: 923 | `validation`: 165 | `test`: 330 | `challenge`: 70 (11 danh mục).
  - `v1-batch3-2038` (`MANIFEST.json` SHA-256 `7647e465f941...`, 0 rò rỉ `split_group_id`, +550 mẫu `synthetic` chỉ ở `train`): `train`: 1473 | `validation`: 165 | `test`: 330 | `challenge`: 70 (giữ nguyên bộ `validation`/`test`/`challenge`).
- **Quy ước đánh giá**: khớp `evaluation/metrics.py` (abstain trung tính với nhãn `OTHER`).
- **Tái lập**: E1 tại `training/classifier/train.py`, E2 tại `training/classifier/e2_phobert_colab.ipynb` (Colab Tesla T4, PyTorch `2.14.1+cu130`, Transformers `5.24.1`, `seed = 20261120`), E3b-Cal tại `training/classifier/train_hybrid.py` (dùng chung `intfloat/multilingual-e5-small@614241f6...` ngoại tuyến trên CPU).

---

## 1. Bảng tổng hợp kết quả (`test` 330 mẫu & `challenge` 70 mẫu)

| Mô hình | Phiên bản / Cấu hình | Test Macro-F1 | Challenge Macro-F1 | Recall SEC (`test` / `chal`) | Coverage (`test`) | Selective Acc (`test` / `chal`) | ECE (`dev/val` · `test`) | CPU p50 / p95 | RAM (RSS) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **E0 · Rule-based** | `rule` | `0.6211` | `0.4501` | `50.0%` / `53.3%` | `66.7%` | `80.9%` / — | — | `0.6 / 1.0 ms` | — |
| **E1 · TF-IDF + Linear (`v1.0.1`)** | `tfidf-lr@v1.0.1` (`LinearSVC` + sigmoid, `tau=0.500`, `train=923`) | `0.8490` | `0.7532` | **`100.0%`** / `86.7%` | `82.7%` | `94.9%` / `93.4%` | `0.122` (OOF) | **`14.7 / 17.3 ms`** | **`155 MB`** |
| **E1 · TF-IDF + Linear (`v1.1.0`)** | `tfidf-lr@v1.1.0` (`LogReg` + sigmoid, `tau=0.428`, `train=1473`) | `0.9092` | `0.7832` | **`100.0%`** / `86.7%` | `93.9%` | `93.9%` / `98.4%` | `0.142` · `0.171` | `16.4 / 21.4 ms` | **`~155 MB`** |
| **E2a · PhoBERT Frozen (`v1`)** | `vinai/phobert-base-v2` frozen + `LogReg`, `tau=0.500`, `train=923` | `0.7431` | `0.5354` | `90.0%` / `100.0%` | `61.8%` | `95.6%` / `95.7%` | `0.188` (OOF) | — | — |
| **E2a · PhoBERT Frozen (`v1.1.0`)** | `vinai/phobert-base-v2` frozen + `LinearSVC`, `tau=0.533`, `train=1473` | `0.8205` | `0.7172` | **`100.0%` / `100.0%`** | `78.8%` | `92.7%` / **`100.0%`** | `0.134` (OOF) | — | — |
| **E2b · PhoBERT Fine-tuned (`v1`)** | `vinai/phobert-base-v2` fine-tune (ep 5, `T=0.730`, `tau=0.500`, `train=923`) | `0.8861` | `0.7393` | **`100.0%` / `100.0%`** | `93.3%` | `89.9%` / `88.9%` | `0.112` (val) | `156.6 / 172.5 ms` | `3168 MB`* |
| **E2b · PhoBERT Fine-tuned (`v1.1.0`)** | `vinai/phobert-base-v2` fine-tune (ep 3, `T=0.675`, `tau=0.451`, `train=1473`) | `0.8666` | `0.7643` | **`100.0%` / `100.0%`** | **`94.2%`** | `89.7%` / `93.7%` | `0.056` (val) | `180.9 / 237.0 ms` | `3187 MB`* |
| **E3b-Cal · Hybrid TF-IDF + E5 (`v1.2.0`)** | `tfidf-e5-hybrid@v1.2.0` (`0.6·E1 + 0.4·E5-SVC`, `T=0.530`, `tau=0.592`, `train=1473`) | **`0.9211`** | **`0.8016`** | **`100.0%`** / `93.3%` | `91.2%` | **`96.3%` / `100.0%`** | **`0.024` · `0.044`** | `77.7 / 96.6 ms`** | **`~0 MB thêm`*** |

*\*`~3.19 GB` là RSS tiến trình Colab có CUDA; suy luận CPU độc lập của PhoBERT cần `0.9–1.3 GB` RAM.*
*\*\*Đo trong tiến trình `evaluation.run_classification` trên CPU Windows phát triển; 95% CI bootstrap theo nhóm trên `test`: `[0.8327, 0.9647]`; độ bền bỏ dấu `test`: `0.8753` (`Δ = -0.0458`).*
*\*\*\*`E3b-Cal` tái sử dụng trực tiếp `LocalE5Embedder` (`intfloat/multilingual-e5-small`) đã nạp sẵn trong RAM của Docker image `embeddings` cho luồng Knowledge/RAG; gói artifact trên GitHub Release chỉ `4.14 MB` (`model.joblib` + `e5_head.joblib` + `folds.json` + `manifest.json`).*

---

## 2. Nhận xét và đánh đổi kỹ thuật

1. **So sánh E1 (`v1.1.0`) vs E2 (`v1.1.0`) trên cùng tập bổ sung `v1-batch3-2038` (`train=1473`)**:
   - Thêm `+550` mẫu `synthetic` (nâng tỷ lệ `synthetic` lên 61.4% tập `train`) giúp **E1** tăng mạnh (`0.8490 → 0.9092` trên `test`, `0.7532 → 0.7832` trên `challenge`) và **E2a** tăng vọt (`0.7431 → 0.8205` / `0.5354 → 0.7172`), nhưng **E2b Fine-tune** hội tụ sớm ở epoch 3 và giảm nhẹ trên `test` (`0.8861 → 0.8666`, dù `challenge` tăng `0.7393 → 0.7643` và `SEC` giữ `100% / 100%`).
   - E1 vẫn bộc lộ hạn chế tự nhiên của đặc trưng bề mặt: bỏ sót hoặc giảm điểm mạnh với câu **không chứa từ khóa đã học** (vd. 5 phiếu `SAP GUI` trên `challenge`, 2 phiếu `SEC` dò mật khẩu cổng quản trị, hoặc phiếu diễn đạt đời thường không có chữ *"mật khẩu"* / *"tài khoản"*).
2. **E3b-Cal (`tfidf-e5-hybrid@v1.2.0`) khắc phục điểm yếu câu không từ khóa và dẫn đầu toàn diện**:
   - **Chất lượng cao nhất cả 2 tập giữ kín**: vượt E1 `v1.1.0` trên `test` (`0.9211` vs `0.9092`, `+0.0119`) và `challenge` (`0.8016` vs `0.7832`, `+0.0184`), nâng Recall `SEC` trên `challenge` từ `86.7% → 93.3%`, và đạt `HW = 1.000`, `VPN = 1.000`, `OTHER = 0.926` (`+0.064`), `NET = 0.760` (`+0.040`), `SW = 0.868` (`+0.022`).
   - **Độ tin cậy & hiệu chuẩn vượt trội cho HITL (`ConfidencePolicy`)**: `Test ECE` giảm gần 4 lần (`0.171 → 0.044`), `Selective Accuracy` đạt **`96.3%`** trên `test` và **`100.0%`** trên `challenge`.
   - **Tối ưu tài nguyên & có fallback an toàn**: dùng chung 1 instance `LocalE5Embedder` với RAG (`~0 MB` RAM thêm, p95 `96.6 ms` ≪ timeout 5 s của Backend), tự động lùi về nhánh E1 (`fallbackThreshold = 0.428`) nếu `local-e5` tắt (`embedding_provider=noop`) hoặc tạm bận index bài tri thức dài.

---

## 3. Khuyến nghị

- **Đề xuất nâng ứng viên vận hành sang `E3b-Cal` (`tfidf-e5-hybrid@v1.2.0`)** sau khi đăng tải `outputs/ml-hybrid-v1.2.0.tar.gz` lên GitHub Release `model-v1.2.0` và cập nhật `ml-artifact.lock.json` — vừa dẫn đầu về Macro-F1, Selective Accuracy và ECE, vừa không tăng dấu chân RAM trên AI VM 4 GB.
- **Giữ tương thích ngược với `E1` (`tfidf-lr@v1.1.0`)**: `MlClassifier` tiếp tục nạp tốt mọi artifact E1 không có khối `hybrid` và tự lùi về nhánh TF-IDF khi chạy image stage `ml` nhẹ không kèm `local-e5`.
