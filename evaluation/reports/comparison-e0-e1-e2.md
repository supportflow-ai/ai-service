# Báo cáo so sánh thực nghiệm mô hình phân loại phiếu IT: E0 vs E1 vs E2

- **Tập dữ liệu**: `v1-1488` (`MANIFEST.json` SHA-256 `3e6da29e020b...`, 0 rò rỉ `split_group_id`)
  - `train`: 923 mẫu | `validation`: 165 mẫu | `test`: 330 mẫu | `challenge`: 70 mẫu (11 danh mục)
- **Quy ước đánh giá**: khớp `evaluation/metrics.py` (abstain trung tính với nhãn `OTHER`, ngưỡng phát gợi ý `tau = 0.500` cho cả E1, E2a và E2b).
- **Notebook tái lập E2**: `training/classifier/e2_phobert_colab.ipynb` (chạy trên Google Colab Tesla T4 14.6 GB VRAM, PyTorch `2.14.1+cu130`, Transformers `5.24.1`, `seed = 20261120`).

---

## 1. Bảng tổng hợp kết quả (`test` 330 mẫu & `challenge` 70 mẫu)

| Mô hình | Phiên bản / Cấu hình | Test Macro-F1 | Challenge Macro-F1 | Recall SEC (`test` / `chal`) | Coverage (`test`) | Selective Acc (`test`) | ECE (dev/val) | CPU p50 / p95 | RAM (RSS) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **E0 · Rule-based** | `rule` | `0.6211` | `0.4501` | `50.0%` / — | `66.7%` | `80.9%` | — | `0.6 / 1.0 ms` | — |
| **E1 · TF-IDF + Linear (v1.0.1)** | `tfidf-lr@v1.0.1` (`LinearSVC` + sigmoid, `tau=0.500`, `train=923`) | `0.8490` | `0.7532` | **`100.0%`** / `86.7%` | `82.7%` | **`94.9%`** | `0.122` (OOF) | **`14.7 / 17.3 ms`** | **`155 MB`** |
| **E1 · TF-IDF + Linear (v1.1.0)** | `tfidf-lr@v1.1.0` (`LogReg` + sigmoid, `tau=0.428`, `train=1473` +550 `synthetic`) | **`0.9092`** | **`0.7832`** | **`100.0%`** / `86.7%` | **`93.9%`** | `93.9%` *(chal `98.4%`)* | `0.142` (OOF) | `16.4 / 21.4 ms` | **`~155 MB`** |
| **E2a · PhoBERT Frozen** | `vinai/phobert-base-v2` frozen + `LogReg(C=0.5, balanced)` + sigmoid | `0.7431` | `0.5354` | `90.0%` / `100.0%` | `61.8%` | `95.6%` | `0.188` (OOF) | — | — |
| **E2b · PhoBERT Fine-tuned** | `vinai/phobert-base-v2` fine-tune (`lr=3e-5`, best epoch 5, Temp=`0.730`) | `0.8861` | `0.7393` | **`100.0%` / `100.0%`** | `93.3%` | `89.9%` | **`0.112`** (val) | `156.6 / 172.5 ms` | `3168 MB`* |

*\*`3168 MB` là RSS của tiến trình Colab đã tải cả ngữ cảnh huấn luyện CUDA; trong tiến trình suy luận thuần CPU độc lập, PhoBERT dùng khoảng `0.9–1.3 GB` RAM (vẫn cao hơn ~6–8 lần so với E1).*

---

## 2. Nhận xét và đánh đổi kỹ thuật

1. **E2a (Frozen PhoBERT) kém hơn E1 rõ rệt (`0.7431` vs `0.8490` trên `test`, `0.5354` vs `0.7532` trên `challenge`)**:
   - Biểu diễn gốc của `phobert-base-v2` chưa thích nghi với thuật ngữ và cách diễn đạt ngắn của phiếu IT Support. Đóng băng encoder không đủ để vượt qua TF-IDF.
2. **E2b (Fine-tuned PhoBERT) vượt E1 trên tập `test` và Recall `SEC` trên `challenge`**:
   - **Test Macro-F1**: `+0.0371` (`0.8861` vs `0.8490`).
   - **Coverage**: `+10.6%` (`93.3%` vs `82.7%`) tại cùng ngưỡng `tau = 0.500`.
   - **Recall `SEC`**: đạt `100.0%` trên cả `test` lẫn `challenge` (E1 đạt `86.7%` trên `challenge`).
3. **E1 (TF-IDF + LinearSVC) giữ lợi thế trên `challenge`, độ cẩn trọng và chi phí vận hành CPU**:
   - **Challenge Macro-F1**: nhỉnh hơn `+0.0139` (`0.7532` vs `0.7393`) nhờ n-gram ký tự kèm bản bỏ dấu (`strip_diacritics`) xử lý tốt phiếu không dấu, viết tắt.
   - **Selective Accuracy**: cao hơn (`94.9%` vs `89.9%` ở `tau = 0.500`; với E2b, ngưỡng tối ưu theo chi phí trên `validation` là `tau_opt = 0.648`).
   - **Hiệu năng CPU & đóng gói**: nhanh hơn **10 lần** (`17.3 ms` vs `172.5 ms`), artifact nhỏ hơn **~55 lần** (`9.6 MB` vs `~540 MB`), phù hợp với AI VM 4 GB RAM đang chạy song song `local-e5`.

---

## 3. Khuyến nghị

- **Giữ E1 (`ml-e1-v1.0.1`) làm ứng viên vận hành mặc định** khi AI VM bị giới hạn 4 GB RAM và chạy đồng thời dịch vụ embedding `local-e5`.
- **Cân nhắc nâng lên E2b (`phobert-finetuned`)** ở giai đoạn sau nếu cần tối đa hóa độ phủ (`93.3%`), Test Macro-F1 (`0.8861`) và Recall `SEC` `100%` trên lát khó (và có thể nâng ngưỡng lên `tau ≈ 0.65` để tăng Selective Accuracy, với điều kiện cấp đủ RAM riêng cho PhoBERT CPU).
