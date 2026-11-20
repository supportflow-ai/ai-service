# Runbook pipeline dữ liệu

Chạy từ gốc `ai-service`, trong venv Python 3.12 có `pip install -r requirements-runtime.lock -e ".[dev]"` (extra `dev` gồm `pyarrow` và `langdetect`). Thư mục `data/` do pipeline tạo và bị `.gitignore` chặn.

## 1. Lệnh theo thứ tự

| Bước | Lệnh | Đầu ra | Ghi chú |
| --- | --- | --- | --- |
| 1 | `python -m training.data_pipeline fetch-tasksource --root data/raw` | `data/raw/tasksource-it-support-tickets/<rev>/`, `provenance.json` | Cần mạng. Bỏ qua file đúng SHA |
| 2 | `python -m training.data_pipeline verify-tasksource --root data/raw` | In SHA đã kiểm | Dừng nếu lệch |
| 3 | `python -m training.data_pipeline stage-tasksource --root data/raw --out data/staging/tasksource.jsonl` | 2.229 dòng và thống kê (nhãn gốc, ngôn ngữ, trùng có nhãn mâu thuẫn) | Không sửa file gốc |
| 4 | `python -m training.data_pipeline select-translation --root data/raw --limit 200 --out data/staging/translation_queue.csv` | Mẫu để người dịch điền | Không gọi dịch vụ ngoài |
| 5 | Người dịch điền `text_vi`. Người kiểm (khác người dịch) đánh dấu `checked` | `data/annotations/translations_checked.csv` | Thủ công |
| 6 | `python -m training.data_pipeline assign-cards --cards training/data_pipeline/templates/scenario_cards.csv --roster <roster> --per-card 2 --out data/planning/assignment.csv` | Phân thẻ cho người viết (bí danh) | Roster là bí danh, ngoài repo |
| 7 | Người viết nộp biểu mẫu (`writer_submissions.csv`) có consent | `data/annotations/writer_submissions.csv` | Thủ công |
| 8 | `python -m training.data_pipeline run --config training/data_pipeline/configs/example.toml` | `data/processed/curated.jsonl`, `pipeline_report.json` | Nhập dịch đã kiểm và biểu mẫu, kiểm schema, khử trùng lặp |
| 9 | `python -m training.data_pipeline annotation-template --records data/processed/curated.jsonl --annotator <ID> --out-dir data/annotations/lots --batch-size 50` | Lô gán nhãn `<ID>_lotNN.csv` | Chạy lại sau bước 8 nếu đầu vào đổi |
| 10 | Người gán A và B điền lô. Người làm chính điền `adjudication.csv` | Thủ công | `labeling_guideline.md` |
| 11 | `python -m training.data_pipeline progress --config <cấu hình> --a <A.csv> --b <B.csv>` | `data/processed/progress.json` | Theo dõi tiến độ so với mục tiêu |
| 12 | `python -m training.data_pipeline merge-labels --records data/processed/curated.jsonl --a <A.csv> --b <B.csv> --adjudication data/annotations/adjudication.csv --out-dir data/processed/labels` | `adjudicated.jsonl`, `adjudication_queue.csv`, `merge_report.json`, `agreement.json` | Không tạo gold |
| 13 | `python -m training.data_pipeline make-variants --config <cấu hình> --adjudicated data/processed/labels/adjudicated.jsonl` | `data/processed/synthetic.jsonl` | Chỉ từ bản đã gộp nhãn |
| 14 | `python -m training.data_pipeline split --config <cấu hình> --report-md docs/data/data_quality_report.md` | `data/processed/splits/` (assignment, gate.json), báo cáo Markdown | Chia tập theo nhóm, kiểm tái lập, chạy cổng |
| 15 | `python -m training.data_pipeline freeze --config <cấu hình>` | `data/v1/` và `MANIFEST.json` | Chỉ khi cổng PASS. Nếu không, thoát mã 2 |

Ghi chú: `split` chạy cổng sau mỗi lần. Báo cáo cổng nằm ở `docs/data/data_quality_report.md` (tạo tự động, không sửa tay). Bước 15 từ chối khi cổng chưa PASS.

## 2. Cấu hình

`training/data_pipeline/configs/example.toml`. Đường dẫn tương đối tính từ thư mục chứa file cấu hình. Ngưỡng `[gates]` để trống nghĩa là **chưa đặt**; cổng ghi BLOCKED cho đến khi nhóm đặt.

```toml
[paths]
work_dir = "../../../data"
translations_checked = "../../../data/annotations/translations_checked.csv"
writer_submissions = "../../../data/annotations/writer_submissions.csv"
scenario_cards = "../templates/scenario_cards.csv"

[params]
dedup_threshold = 0.95          # tham khảo prompt mục 7.4
synthetic_seed = 20261120       # tái lập biến thể
synthetic_kinds = ["no_diacritics", "abbreviation", "typo", "english_term"]
split_seed = 20261120           # tái lập phân chia tập

[gates]
# writer_share_max = 0.2                    # do nhóm đặt trước khi gán chính thức
# kappa_min_category = 0.0                  # do nhóm đặt
# kappa_min_impact = 0.0
# kappa_min_urgency = 0.0
# calibration_quota_per_category = 0        # nhóm chưa định mức calibration
```

## 3. Kiểm tra

```sh
python -m pytest -o addopts="" -q tests/data
python -m ruff check training tests/data
```

Test tích hợp dùng fixture kỹ thuật (`tests/data/fixtures/`, tên file có tiền tố `fixture_`, ID có tiền tố `FX-`). Test cổng PASS dùng dữ liệu tổng hợp để kiểm tra logic và thu hẹp nhóm challenge trong môi trường test. Kết quả fixture và test không đưa vào dataset và không tính vào kappa.

## 4. Ước lượng nhân lực (ESTIMATE)

**Chưa đo** thời gian viết và gán nhãn thật. Các số dưới là ESTIMATE từ mục tiêu của nhóm (prompt mục 9). Tham số:
- Gold: validation 15–20 mỗi Category (11), test ≥30 mỗi Category, challenge ≥10 mỗi nhóm (7). Tổng gold **565–620** phiếu.
- Train người viết: ≥50 mỗi Category (550), trừ tối đa 200 mẫu dịch đã kiểm (giả định). Còn **350** phiếu người viết.
- Pilot 150–200 phiếu cho hướng dẫn và kappa. Tách riêng (nếu dùng lại làm train thì trừ tương ứng).
- 200 mẫu dịch đã kiểm (giả định dùng được).
- Tỷ lệ bất đồng `d` chưa biết. Dùng 20–40% để tính khoảng.

### 4.1 Kịch bản A: gold chỉ từ ca bất đồng (quy định hiện tại)

Gold cần `resolution = adjudicated`, tức phải có bất đồng. Số phiếu cần viết = gold / `d`.

| Tỷ lệ bất đồng `d` | Phiếu người viết cần viết | Lượt gán nhãn (A và B) | Phân xử (~) |
| --- | --- | --- | --- |
| 20% | 3.325–3.650 | 7.050–7.700 | 705–770 |
| 30% | 2.384–2.617 | 5.168–5.634 | 776–846 |
| 40% | 1.913–2.100 | 4.226–4.600 | 846–920 |

Rủi ro chính: mẫu gold chỉ gồm các ca khó (bất đồng), lệch so với phân bố thực. Cần nhóm cân nhắc.

### 4.2 Kịch bản B: gold cho cả ca đồng thuận (nếu nhóm cho phép)

Gold = 565–620 phiếu, không cần bất đồng. Đây là kịch bản đề xuất nếu nhóm đồng ý thay đổi quy định.

| Hạng mục | Giá trị (ESTIMATE) |
| --- | --- |
| Phiếu người viết cần viết | 1.065–1.170 (gold 565–620 + train 350 + pilot 150–200) |
| Phiếu gán nhãn (gồm 200 mẫu dịch) | 1.265–1.370 |
| Lượt gán nhãn (A và B) | 2.530–2.740 |
| Phân xử (tỷ lệ bất đồng 25%) | ~316–343 |

### 4.3 Theo người viết và thẻ

Số người viết phụ thuộc số phiếu mỗi người viết. Số phiếu mỗi thẻ = tổng phiếu / 88 thẻ (mỗi thẻ có ít nhất 2 người viết theo `assign-cards`).

| Số phiếu mỗi người viết | Kịch bản B (1.065–1.170 phiếu) | Kịch bản A với `d` = 30% (2.384–2.617 phiếu) |
| --- | --- | --- |
| 10 | 107–117 người | 239–262 người |
| 20 | 54–59 người | 120–131 người |
| 40 | 27–30 người | 60–66 người |

Phiếu mỗi thẻ: kịch bản B 12–13; kịch bản A (`d` = 30%) 27–30.

Nhóm không giả định số người viết. Con số trên chỉ để lập kế hoạch.

### 4.4 Thời gian

Thời gian viết một phiếu, gán một nhãn và phân xử một ca: **CHƯA ĐO**. Đo trong pilot 150–200 phiếu (bước 9–10). Công thức khi có số đo:
`giờ = phiếu_viết × t_viết + lượt_gán × t_gán + phân_xử × t_phân_xử`.

## 5. Trạng thái cổng hiện tại

Chạy ngày 2026-11-20 trên dữ liệu thật (chưa có phiếu người viết hay gán nhãn): **BLOCKED**. Mọi kiểm tra BLOCKED do thiếu dữ liệu hoặc chờ quyết định nhóm. Không có kiểm tra FAIL. Chi tiết trong `docs/data/data_quality_report.md`.

Những quyết định nhóm cần làm trước khi cổng PASS được:
1. Quy định gold cho ca đồng thuận (kịch bản A hay B).
2. Ngưỡng kappa cho category, impact, urgency.
3. Ngưỡng tỷ lệ người viết trong tập đánh giá (`writer_share_max`).
4. Mức calibration theo Category (hoặc xác nhận không có).
5. Duyệt 88 thẻ do agent soạn, hoặc thay bằng thẻ của nhóm.
6. Văn bản biểu mẫu đồng ý.
7. Đủ người viết và phiếu (mục 4).
8. Nhóm challenge: 3 nhóm (Gần nhau, Nhạy cảm, Prompt injection) chưa có thẻ.

## 6. Giới hạn đã biết

- Heuristic danh xưng chỉ bắt tên có danh xưng. Tên không có danh xưng không được bắt. Người rà soát xác nhận (`pii_review_status`).
- Bộ nhận diện ngôn ngữ (langdetect) đồng thuận 97% với tham chiếu trên phần phủ, nhưng độ chính xác thật CHƯA ĐO. Không dùng để quyết định dịch.
- Khử trùng lặp là O(n²) trên 3-gram. Đo: khoảng 10 giây cho 2.229 dòng. Không mở rộng cho hàng trăm nghìn dòng mà không đo lại.
- `run` không gán split. Split là bước `split`, và mỗi lần chạy `split` ghi đè phân công (đã kiểm tái lập bằng fingerprint).
- Thẻ challenge: `variation_focus` chỉ ánh xạ 4 nhóm. Ba nhóm còn lại chưa có thẻ.
- Python 3.12 là phiên bản chuẩn của CI. Pipeline được kiểm trên 3.12.16 trên máy cục bộ. Chưa chạy CI trên GitHub.
