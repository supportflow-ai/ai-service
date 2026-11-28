# Checklist vận hành cho người thật

Dành cho điều phối viên và từng vai. Không có ngày. Mỗi bước có điều kiện xong, và các quy tắc đều trỏ tới chỗ code kiểm tra. Nếu code và checklist mâu thuẫn, code là nguồn chuẩn, và cần sửa checklist.

Mẫu file đầu vào nằm trong `training/data_pipeline/templates/input/` (chỉ có header, không có dữ liệu). Mẫu quyết định và trường quản trị nằm trong `training/data_pipeline/configs/decisions_template.toml`.

## 0. Trước khi bắt đầu

- [ ] Nhóm đã chốt các quyết định D1 đến D14 và ghi vào `decisions_template.toml`.
- [ ] Đã điền đủ 6 trường `[governance]`. Thiếu trường nào thì `export-trainer` từ chối.
- [ ] Đã đặt đủ ngưỡng: `gold_policy`, `writer_share_max`, `kappa_min_category`, `kappa_min_impact`, `kappa_min_urgency`. Nếu chọn chính sách B: thêm `agreement_audit_rate`.
- [ ] Biểu mẫu đồng ý đã được duyệt. Mã biểu mẫu là giá trị của cột `consent_form`.
- [ ] Bộ thẻ đã được duyệt. Đã quyết định ba nhóm challenge mỏng (`code-switching`, `nhiều ý định`, `thiếu ngữ cảnh`).
- [ ] Mỗi người có một mã định danh riêng, và không trùng vai trò với người khác (xem mục 5).

## 1. Người viết phiếu

Đầu vào: thẻ kịch bản được phân công. Đầu ra: một dòng cho mỗi phiếu trong `writer_submissions.csv`.

- [ ] Viết `title` và `description` theo thẻ. Không ghi nhãn Category, Impact hay Urgency. Biểu mẫu không có cột nhãn.
- [ ] Không đưa thông tin cá nhân thật: họ tên, email, số điện thoại, mã nhân viên, địa chỉ, số thiết bị hoặc tài khoản thật.
- [ ] `writer_id` đúng dạng `W-` và 2 đến 12 ký tự chữ hoặc số. Code kiểm bằng `WRITER_ID_RE`.
- [ ] `consent_form` là mã biểu mẫu đã duyệt và không rỗng.
- [ ] `source_kind` và `consent_form` khớp đúng cặp: `surveyed` đi với `CONSENT-2026-01`, `single_author_pilot` đi với `CONSENT-2026-01-SA`. Dòng lệch cặp hoặc giá trị lạ bị từ chối.
- [ ] Phiếu `single_author_pilot` chỉ vào tập `train`. Pipeline chặn ở schema, phân tập, kiểm tra 6b, và các bước xuất.
- [ ] `consent_confirmed = yes` chỉ khi người viết đã đồng ý thật. Code loại mọi dòng khác `yes`.
- [ ] `contains_personal_info` không được là `yes`. Phiếu có thông tin cá nhân bị loại.

## 2. Dịch 200 ca từ tasksource

Đầu vào: `data/staging/translation_queue.csv`. Đầu ra: `data/annotations/translations_checked.csv`.

- [ ] Người dịch và người kiểm là hai người khác nhau. Code loại ca có `checker_id` trùng `translator_id`.
- [ ] Dịch đủ ý. Giữ nguyên mã lỗi, số, tên phần mềm, địa chỉ IP và trình tự sự việc.
- [ ] Giữ thuật ngữ tiếng Anh khi người làm IT Việt Nam thường dùng nguyên gốc (VPN, Outlook, DNS, Wi-Fi, 2FA).
- [ ] Không dùng dịch máy hoặc mô hình AI bên ngoài để tạo `text_vi`. Quyết định D9.
- [ ] `checked_status = checked` chỉ khi người kiểm đã đọc lại và đạt. Mọi trạng thái khác đều bị loại.
- [ ] `text_vi` không được rỗng sau khi làm sạch, và không vượt giới hạn ký tự. Code kiểm bằng `reject_reason`.
- [ ] Ca không đạt: để trạng thái khác `checked`, ghi lý do vào `check_note`. Ca bị loại được ghi lý do trong báo cáo.

## 3. Gán nhãn A và B

Hai người gán độc lập, không xem nhãn của nhau. Đầu vào: lô 50 ca từ `annotation-template`. Đầu ra: `annotations_A.csv` và `annotations_B.csv`.

- [ ] Chỉ đọc `text_title` và `text_description`. Không xem thẻ kịch bản, không xem nhãn của người kia.
- [ ] `annotator_id` của A khác `annotator_id` của B. Code loại nếu hai tệp trùng mã.
- [ ] `annotator_id` không trùng `writer_id` của phiếu đó. Ca trùng bị đếm riêng và loại khỏi kappa.
- [ ] `category` là một trong 11 mã: ACC, NET, VPN, MAIL, SW, HW, PRINT, ACCESS, EQUIP, SEC, OTHER.
- [ ] **`impact` và `urgency` chỉ được là `High` hoặc để trống.** Code `labeling.py` từ chối `Low` và `Medium`, vì rubric hai mức này chưa được duyệt (g1, mục 2.2). Quy tắc chặn `null` khi thiếu bằng chứng vẫn giữ nguyên: để trống, không suy đoán.
- [ ] `infra_domain` là một trong: server, network, application, endpoint, none.
- [ ] `flags` chỉ dùng một trong: `needs-context`, `skip`, `multi-intent`. Ca có `needs-context` hoặc `skip` bị loại khỏi phần so sánh và không thành gold.
- [ ] Sự cố server hoặc hạ tầng mà không nêu rõ lỗi mạng: gán `OTHER`, không gán `NET` (ADR-AI-11).
- [ ] Phishing, mã độc, nghi lộ dữ liệu nhạy cảm: gán `SEC`.

## 4. Phân xử

Chỉ cho ca mà A và B bất đồng trên ít nhất một trục.

- [ ] Người phân xử không phải A, không phải B, và không phải người viết phiếu đó. Code loại nếu vi phạm.
- [ ] Mỗi ca ghi `adjudication_reason` nêu rõ căn cứ theo rubric. Không ghi nhãn mà không có lý do.
- [ ] Ca chưa phân xử đi vào `adjudication_queue.csv`, và không thành gold cho đến khi có phân xử.

## 5. Quy tắc chung về vai trò

- Mỗi người chỉ giữ một vai trong cùng một tập dữ liệu. Ví dụ, người viết phiếu không gán nhãn phiếu của mình.
- Người dịch không kiểm bản dịch của mình. Người gán A không gán lần hai cùng ca.
- Mã định danh là bí danh. Không ghi tên thật trong file dữ liệu.

## 6. Pilot

- [ ] Chạy pilot trên một phần nhỏ trước khi làm đầy đủ. Số mẫu do nhóm quyết định (D11). Code không đặt số mẫu tối thiểu.
- [ ] Đo kappa theo từng trục trên pilot. Nếu dưới ngưỡng, sửa hướng dẫn và tạo **phiên bản mới** của hướng dẫn. Không sửa hướng dẫn đang dùng mà không đổi phiên bản.
- [ ] Ghi lại thời gian viết một phiếu, gán một nhãn và phân xử một ca. Đây là số đo đầu tiên, trước đó là CHƯA ĐO.

## 7. Cổng chất lượng và đóng băng

Chạy theo thứ tự trong runbook. Điều kiện chi tiết của 19 kiểm tra (18 kiểm tra và kiểm tra 6b) nằm trong [quality_gate_criteria.md](quality_gate_criteria.md).

- [ ] `split` xong, báo cáo `data_quality_report.md` được tạo tự động. Không sửa tay.
- [ ] Đọc đủ 19 kiểm tra. Mọi kiểm tra BLOCKED phải có lý do là thiếu dữ liệu hoặc chờ quyết định, không phải lỗi dữ liệu.
- [ ] `freeze` chỉ chạy khi cổng PASS. Nếu không, lệnh thoát mã 2 và không ghi file.
- [ ] Sau `freeze`, chạy `export-trainer` và `export-runner`. Tập `test` không được đưa vào `export-runner`, và lệnh này từ chối.
- [ ] Chỉ mở tập `test` sau khi khóa ứng viên, preprocess, ngưỡng và tiêu chí. Trước đó chỉ đánh giá trên `validation` và `challenge`.

## 8. Những việc không làm

- Không điền giá trị cho các quyết định của nhóm. Chỉ nhóm điền.
- Không tạo dữ liệu thay người thật. Không ghi consent đã duyệt khi chưa duyệt.
- Không dùng dữ liệu tổng hợp hoặc dịch máy làm bằng chứng chất lượng.
- Không gán nhãn thay người gán thật. Agent không đóng vai người gán.
