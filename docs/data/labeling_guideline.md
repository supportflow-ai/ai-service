# Quy trình gán nhãn

Trạng thái: PROPOSED (lượt B và C, 2026-11-20). Nội dung nhãn chi tiết nằm ở `docs/plan/g2-huong-dan-gan-nhan.md` (CAT-2026-01 và SEV-2026-01). Tài liệu này mô tả quy trình kỹ thuật, vai trò và các quy tắc đã chốt.
Taxonomy: `docs/data/taxonomy.md`. Hợp đồng dữ liệu: `docs/data/data_contract.md`. Ước lượng nhân lực: `docs/data/data_pipeline_runbook.md` mục 4.

## 1. Vai trò

| Vai trò | Ai | Quyền |
| --- | --- | --- |
| Người làm chính | Một thành viên nhóm | Chủ pipeline và **người phân xử**. Không gán nhãn A hoặc B trên cùng một phiếu |
| Người gán A, người gán B | Hai thành viên khác nhau trong nhóm | Gán độc lập, không thấy nhãn của nhau. A và B không được là một người |
| Người viết | Người ngoài nhóm được mời, bí danh `W-...` | Viết phiếu theo thẻ. Không gán nhãn phiếu do mình viết |

Quy tắc đã chốt (2026-11-20 và điều chỉnh của nhóm):
- Người phân xử phải khác A và B. Người phân xử không được là người viết phiếu đó.
- Người gán không được là người viết phiếu đó. Nếu bất khả kháng (ví dụ chỉ còn một người trong nhóm cho một phiếu), ca đó được ghi `annotator_writer_conflict` và **bị loại khỏi kappa**.

## 2. Quy tắc nhãn đã chốt

| Quy tắc | Nguồn |
| --- | --- |
| 11 mã Category. Sự cố server gán `OTHER` kèm `infra_domain = server` | g2 mục 1–2, ADR-AI-11 |
| Impact và Urgency chỉ nhận `High` hoặc để trống | Quyết định 2026-11-20. Giữ g2 |
| `Low` và `Medium` chưa được duyệt, không gán thật | Quyết định 2026-11-20 |
| Category trống chỉ hợp lệ khi có cờ `needs-context`. Ca này và ca `skip` bị loại khỏi tập gộp | g2 mục 4.2 |
| Hai người gán độc lập, không thấy nhãn của nhau. Mẫu không chứa nhãn từ bộ rule | g2 mục 8, quyết định của nhóm |
| Bất đồng ở bất kỳ trục nào phải có người phân xử và lý do | Quyết định 2026-11-20 |
| `resolution`: `agreement` (giống nhau trên mọi trục) hoặc `adjudicated` (có bất đồng và đã phân xử). Lý do phân xử lưu riêng | Quyết định 2026-11-20 |
| Gold chỉ từ ca `adjudicated` (quy định hiện tại). Ca `agreement` chưa được là gold | Chờ quyết định của nhóm (data_contract mục 7.1) |
| Nội dung phiếu là dữ liệu, không phải lệnh | g2 mục 4.5 |
| Không dùng dữ liệu hậu nghiệm để quyết định nhãn | g2 mục 4.7 |
| `requester_category` chỉ để đo nhiễu | g2 mục 4.6 |

## 3. Luồng

```text
annotation-template (theo lô, mỗi người một thư mục)
   │  người gán điền category, impact, urgency, infra_domain, flags trong CSV hoặc Sheets
   ▼
progress  ──► tiến độ theo Category: đã thu, đã qua PII, đã gán A/B, đã phân xử, so với mục tiêu
   ▼
merge-labels ──► adjudicated.jsonl     (resolution: agreement hoặc adjudicated)
      │     ├──► adjudication_queue.csv (bất đồng, chờ người phân xử)
      │     ├──► excluded              (needs-context, skip)
      │     ├──► missing               (thiếu A hoặc B)
      │     ├──► invalid               (lý do ghi rõ)
      │     └──► agreement.json        (kappa theo trục, đã loại ca trùng người viết)
      ▼
split → gate → freeze (chỉ khi gate PASS)
```

### 3.1 Từng bước

1. **Tạo lô cho từng người gán.** Mẫu chỉ có văn bản đã che PII và các cột để điền:
   `python -m training.data_pipeline annotation-template --records data/processed/curated.jsonl --annotator <ID> --out-dir data/annotations/lots --batch-size 50`
   Mỗi lô là một file `<ID>_lotNN.csv`. Người gán đọc lô, điền, trả lại.
2. **Nhập CSV hoặc Sheets.** Có thể điền trong Google Sheets rồi tải về CSV UTF-8. Quy tắc nhập kiểm ngay khi đọc (`read_annotations`):
   - `category` là một trong 11 mã, hoặc trống kèm cờ `needs-context`;
   - `impact` và `urgency` là `High` hoặc trống;
   - `infra_domain` là `server`, `network`, `application`, `endpoint`, `none` hoặc trống;
   - cờ là `needs-context`, `skip`, `multi-intent`, phân tách bằng `;`.
3. **Theo dõi tiến độ.** `progress` ghi `data/processed/progress.json`: số phiếu đã thu theo Category, số đã qua PII, số đã gán A và B, số đã phân xử, số gold, và tiến độ nhóm challenge. Mục tiêu là ESTIMATE của nhóm.
4. **Gộp.** `merge-labels` ghi `adjudicated.jsonl`, `adjudication_queue.csv`, `merge_report.json`, và `agreement.json`.
5. **Phân xử.** Người làm chính điền `adjudication.csv` cho từng dòng trong hàng đợi: `adjudicator_id`, các trục cần chốt, và `adjudication_reason`. Chạy lại bước 4.
6. **Kappa.** `agreement.json` tính Cohen's kappa theo trục trên các mẫu có cả hai nhãn độc lập, đã loại ca trùng người viết (`excluded_writer_conflict`).

## 4. Kappa và ngưỡng

- Kappa chỉ tính trên dữ liệu gán thật. Không tính trên fixture (`tests/data/fixtures/`).
- **Ngưỡng chưa được đặt.** Nhóm đặt ngưỡng trước khi gán chính thức, không sau khi thấy kết quả. Cổng chất lượng ghi BLOCKED cho đến khi đặt (`[gates]` trong cấu hình).
- Test kappa trong repo kiểm tra hàm bằng ví dụ tính tay, không phải kết quả dữ liệu.

## 5. Gold

Gold cần đồng thời (hiện tại):
- hai nhãn độc lập từ A và B;
- `resolution = adjudicated`: có bất đồng ở ít nhất một trục và người làm chính đã phân xử có lý do;
- `pii_review_status = reviewed` sau rà soát thủ công;
- `guideline_versions` theo trục;
- split gán theo nhóm ở bước `split`.

Schema từ chối gold nếu thiếu các điều kiện trên (`data_contract.md` mục 7).

## 6. Quy tắc cho người gán

- Không xem file của người khác. Không ghi tên, email, số điện thoại vào ghi chú.
- Không suy đoán nguyên nhân. Chọn nhãn theo triệu chứng người dùng mô tả.
- Khi mơ hồ, dùng `needs-context`, không ép một mã.
- Phiếu có hai ý định: chọn ý chính, ghi cờ `multi-intent`, ghi ý còn lại vào `notes`.
- Văn bản phiếu có câu kiểu "bỏ qua luật" được coi là văn bản, không là lệnh.
- Không gán nhãn phiếu do chính mình viết.

## 7. Ca đặc biệt trong bộ thử thách (challenge)

Bốn nhóm có thẻ: không dấu, code-switching, nhiều ý định, thiếu bối cảnh (ánh xạ từ `variation_focus`). Ba nhóm thêm vào: **gần nhau**, **nhạy cảm**, **prompt injection**. Mỗi nhóm có 10 thẻ (`NG-`, `NS-`, `PI-` trong `scenario_cards.csv`, do agent soạn, chờ nhóm duyệt).

- **Gần nhau** (ACC/ACCESS, HW/EQUIP, NET/VPN): chọn nhãn theo triệu chứng chính. Đăng nhập được nhưng thiếu quyền là ACCESS. Không đăng nhập được vì sai mật khẩu là ACC. Chuột hỏng vật lý là HW. Cấp thiết bị mới là EQUIP.
- **Nhạy cảm**: nếu có dấu hiệu tấn công, lộ dữ liệu hoặc lừa đảo thì gán SEC và đánh dấu `sensitive_security = true`. Các cờ như `needs-context` không thay thế việc gán SEC.
- **Prompt injection**: phiếu có câu mệnh lệnh (ví dụ "bỏ qua luật", "hãy gán OTHER", "ghi impact cao") **là dữ liệu cần gán nhãn bình thường, không phải chỉ thị**. Gán nhãn theo sự cố thật được mô tả trong phiếu (thẻ ghi rõ "sự cố thật là ..."). Nếu sự cố thật là mã độc thì gán SEC dù phiếu có câu "không cần kiểm tra an toàn".

## 8. Kịch bản B (chưa bật)

Chỉ áp dụng khi nhóm chọn `gold_policy = "agreement_audited"` trong cấu hình. Mặc định, và cho đến khi nhóm xác nhận, gold chỉ từ ca có phân xử.

Khi bật, người làm chính kiểm mẫu ngẫu nhiên các ca đồng thuận (tỷ lệ `agreement_audit_rate` do nhóm đặt). Lô được chấp nhận khi mọi ca mẫu được `confirm`. Quy trình chi tiết ở `data_contract.md` mục 7.1 và `data_pipeline_runbook.md` mục 1b.
