# Hướng dẫn dịch ticket (BẢN NHÁP)

> **Bản nháp, chờ nhóm duyệt.** Áp dụng cho 200 mẫu trong `data/staging/translation_queue.csv`. Khi dịch xong, lưu vào `data/annotations/translations_checked.csv` (pipeline bước 5).

## 1. Việc cần làm

- Đọc cột `text_original` (tiếng Anh) và điền `text_vi` (tiếng Việt).
- Điền `translator_id` là mã của bạn.
- Người kiểm đọc lại, điền `checker_id` và đặt `checked_status = checked`.
- Ca không đạt: để `checked_status` khác `checked` và ghi lý do vào `check_note`. Pipeline sẽ loại ca này và ghi lý do.

**Người kiểm phải khác người dịch.** Pipeline từ chối ca có `checker_id` trùng `translator_id`.

## 2. Nguyên tắc dịch

1. **Đủ ý, không thêm, không bớt.** Giữ nguyên mã lỗi, số, tên phần mềm, địa chỉ IP và trình tự sự việc.
2. **Giữ thuật ngữ kỹ thuật tiếng Anh** khi người Việt làm IT thường dùng nguyên gốc: VPN, Outlook, Active Directory, SSO, Wi-Fi, ticket.
3. **Viết như nhân viên Việt viết phiếu.** Câu ngắn, rõ, tự nhiên. Không dịch word-by-word.
4. **Giữ nguyên ký hiệu trong ngoặc vuông** như `[TICKET ID]`. Không thay bằng mã thật.
5. **Không dịch thông tin cá nhân.** Nếu văn bản có tên người, email, số điện thoại thật thì không đưa phần đó vào `text_vi`. Ghi `check_note = PII` và để ca ở trạng thái khác `checked`.
6. **Không dùng công cụ dịch tự động hoặc mô hình AI bên ngoài** để tạo `text_vi`. Việc này chưa được nhóm cho phép (kế hoạch ML, mục 6.1 và 11.2).

## 3. Kiểm tra (người kiểm)

- So ý với `text_original`: không thiếu, không thừa, không đổi nghĩa kỹ thuật.
- Tiếng Việt tự nhiên, dấu đầy đủ.
- Không còn thông tin cá nhân.
- Ghi `checked` khi đạt. Ghi lý do ngắn vào `check_note` khi trả lại.

## 4. Cột trong file

| Cột | Ai điền | Ghi chú |
| --- | --- | --- |
| `bilingual_link_id`, `source_id`, `source_language_guess`, `text_original` | Sẵn có | Không sửa |
| `text_vi` | Người dịch | Bản dịch |
| `translator_id` | Người dịch | Mã người dịch |
| `checker_id` | Người kiểm | Phải khác `translator_id` |
| `checked_status` | Người kiểm | `checked` khi đạt, còn lại thì ghi trạng thái khác |
| `check_note` | Người kiểm | Lý do trả lại hoặc `PII` |

## 5. Mục tiêu

- Có 200 ca `checked` để đưa vào bước `run`. Ca không đạt được loại và ghi lý do trong `pipeline_report.json`.
- Số ca dịch thực tế đạt, và số ca bị loại theo từng lý do, được ghi trong báo cáo pipeline. Không ước lượng trước.
