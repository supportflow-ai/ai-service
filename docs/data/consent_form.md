# Văn bản đồng ý viết tình huống

Biểu mẫu có hai phần với hai mã riêng. Mã biểu mẫu là giá trị của cột `consent_form`. Cột `source_kind` của cùng dòng phải khớp với mã đó (D15, phương án b). Pipeline từ chối mọi dòng lệch cặp. Chỉ phiếu có `consent_confirmed = yes` mới được nhập.

| Mã biểu mẫu | Dành cho | `source_kind` | Tập được dùng |
| --- | --- | --- | --- |
| `CONSENT-2026-01` | Người tham gia khảo sát độc lập (phần A) | `surveyed` | Mọi tập, gồm `validation`, `test`, `challenge` |
| `CONSENT-2026-01-SA` | Người viết tự khai, một người viết toàn bộ đợt pilot (phần B) | `single_author_pilot` | Chỉ `train` |

Trạng thái: chưa có chữ ký nào. Chữ ký để trống để người ký tự điền.

---

## Phần A. Người tham gia khảo sát độc lập: `CONSENT-2026-01`

### A.1 Mục đích

Bạn được mời viết các phiếu hỗ trợ IT giả định, dựa trên một thẻ kịch bản. Nhóm dùng các phiếu này để xây dựng và đánh giá mô hình phân loại Category, Impact và Urgency cho hệ thống hỗ trợ IT nội bộ.

### A.2 Bạn sẽ làm gì

- Đọc thẻ kịch bản và viết tiêu đề, mô tả phiếu theo đúng kịch bản.
- Không đưa thông tin cá nhân thật vào phiếu: họ tên, email, số điện thoại, mã nhân viên, địa chỉ, số thiết bị hoặc tài khoản thật, tên người khác hoặc khách hàng.
- Bạn dùng một mã bí danh (`writer_id`). Trong bộ dữ liệu, nhóm không ghi tên thật của bạn.

### A.3 Dữ liệu được dùng thế nào

- Phiếu của bạn dùng để huấn luyện và đánh giá. Người khác sẽ gán nhãn cho phiếu, và phiếu có thể được biến thể hóa (đổi cách viết, viết tắt, thêm lỗi chính tả) để kiểm tra mô hình.
- Trước khi đưa vào tập dữ liệu, mỗi phiếu được rà soát thông tin cá nhân. Phiếu còn thông tin cá nhân sẽ bị loại.
- Dữ liệu chỉ lưu với mã bí danh, không kèm tên hay thông tin liên lạc.

### A.4 Lưu trữ và thời hạn

Thời hạn giữ: 180 ngày kể từ khi đóng băng v1. Cách xóa sau thời hạn: [CHỜ NHÓM GHI].

### A.5 Quyền của bạn

- Bạn đồng ý hoặc từ chối tham gia. Từ chối không ảnh hưởng đến bất kỳ việc nào khác của bạn.
- Bạn có thể rút lại sự đồng ý bất cứ lúc nào trước khi dữ liệu được đóng băng. Sau khi đóng băng, [CHỜ NHÓM QUYẾT ĐỊNH cách xử lý].
- Bạn có thể yêu cầu xóa phiếu của mình trước khi đóng băng, qua [CHỜ NHÓM ĐIỀN đầu mối liên hệ].

### A.6 Thù lao

[CHỜ NHÓM QUYẾT ĐỊNH. Nếu không có thù lao, ghi rõ là không có.]

### A.7 Xác nhận

- [ ] Tôi là người tham gia độc lập. Tôi đã đọc phần A, đồng ý tham gia, và đồng ý để phiếu của tôi được dùng theo mục A.3.

Họ tên: ____________  Mã bí danh: ____________  Chữ ký: ____________  Ngày ký: ____________

---

## Phần B. Người viết tự khai đợt pilot: `CONSENT-2026-01-SA`

### B.1 Phạm vi

Phần này dành cho một người duy nhất viết toàn bộ phiếu của đợt pilot. Người đó làm hai lượt viết độc lập (`W-01`, `W-02`), gán nhãn mù hai lượt (`A-01`, `A-02`), và phân xử nếu có (`ADJ-01`). Người viết tự khai rằng mình là một người duy nhất. Phần này không dùng cho người tham gia độc lập.

### B.2 Giới hạn sử dụng (bắt buộc)

- Phiếu có `source_kind = single_author_pilot` chỉ được dùng cho tập `train`. Pipeline từ chối đưa chúng vào `validation`, `test` hoặc `challenge`.
- Phiếu này không được ghi là khảo sát nhiều người, và không dùng làm bằng chứng độc lập để đánh giá mô hình.
- Kiểm tra số 13 (tập trung người viết) và 14 (người gán trùng người viết) chỉ đếm mã định danh. Đạt các kiểm tra này không chứng minh dữ liệu độc lập.
- Cần rà soát độc lập bởi người thứ hai trước nghiệm thu cuối.

### B.3 Dữ liệu được dùng thế nào

- Phiếu dùng để huấn luyện mô hình ở tập `train`, không dùng để đánh giá.
- Mỗi phiếu được rà soát thông tin cá nhân trước khi đưa vào tập dữ liệu.
- Dữ liệu chỉ lưu với mã bí danh, không kèm tên hay thông tin liên lạc.

### B.4 Lưu trữ và thời hạn

Thời hạn giữ: 180 ngày kể từ khi đóng băng v1. Cách xóa sau thời hạn: [CHỜ CHỦ DỰ ÁN GHI].

### B.5 Quyền của người viết tự khai

- Người viết có thể rút lại sự đồng ý trước khi dữ liệu được đóng băng. Sau khi đóng băng, [CHỜ CHỦ DỰ ÁN QUYẾT ĐỊNH cách xử lý].

### B.6 Xác nhận tự khai

- [ ] Tôi là người duy nhất viết các phiếu của đợt pilot này. Tôi hiểu phiếu chỉ được dùng cho tập `train`, được ghi nguồn `single_author_pilot`, và không được coi là khảo sát nhiều người.

Họ tên: ____________  Mã bí danh: ____________  Chữ ký: ____________  Ngày ký: ____________

Bản xác nhận có chữ ký được lưu ngoài repo và không đưa vào bộ dữ liệu.
