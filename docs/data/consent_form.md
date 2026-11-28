# Văn bản đồng ý viết tình huống (CONSENT-2026-01)

> **Bản chính thức.** Mã `CONSENT-2026-01` là giá trị của cột `consent_form` trong biểu mẫu nộp phiếu. Chỉ phiếu có `consent_confirmed = yes` mới được nhập.
>
> **Phạm vi.** Biểu mẫu này dành cho người viết độc lập. Phiếu chỉ được ghi nhận là `source = surveyed` khi người viết độc lập nộp qua biểu mẫu này. Phiếu do một người viết cả hai lượt không thuộc phạm vi này.
>
> **Trạng thái ký.** Chưa có người viết nào ký.

## 1. Mục đích

Bạn được mời viết các phiếu hỗ trợ IT giả định, dựa trên một thẻ kịch bản. Nhóm dùng các phiếu này để xây dựng và đánh giá mô hình phân loại Category, Impact và Urgency cho hệ thống hỗ trợ IT nội bộ.

## 2. Bạn sẽ làm gì

- Đọc thẻ kịch bản và viết tiêu đề, mô tả phiếu theo đúng kịch bản.
- Không đưa thông tin cá nhân thật vào phiếu: họ tên, email, số điện thoại, mã nhân viên, địa chỉ, số thiết bị hoặc tài khoản thật, tên người khác hoặc khách hàng.
- Bạn dùng một mã bí danh (`writer_id`). Trong bộ dữ liệu, nhóm không ghi tên thật của bạn.

## 3. Dữ liệu được dùng thế nào

- Phiếu của bạn dùng để huấn luyện và đánh giá. Người khác sẽ gán nhãn cho phiếu, và phiếu có thể được biến thể hóa (đổi cách viết, viết tắt, thêm lỗi chính tả) để kiểm tra mô hình.
- Trước khi đưa vào tập dữ liệu, mỗi phiếu được rà soát thông tin cá nhân. Phiếu còn thông tin cá nhân sẽ bị loại.
- Dữ liệu chỉ lưu với mã bí danh, không kèm tên hay thông tin liên lạc.

## 4. Lưu trữ và thời hạn

Thời hạn giữ: 180 ngày kể từ khi đóng băng v1. Cách xóa sau thời hạn: [CHỜ NHÓM GHI].

## 5. Quyền của bạn

- Bạn đồng ý hoặc từ chối tham gia. Từ chối không ảnh hưởng đến bất kỳ việc nào khác của bạn.
- Bạn có thể rút lại sự đồng ý bất cứ lúc nào trước khi dữ liệu được đóng băng. Sau khi đóng băng, [CHỜ NHÓM QUYẾT ĐỊNH cách xử lý].
- Bạn có thể yêu cầu xóa phiếu của mình trước khi đóng băng, qua [CHỜ NHÓM ĐIỀN đầu mối liên hệ].

## 6. Thù lao

[CHỜ NHÓM QUYẾT ĐỊNH. Nếu không có thù lao, ghi rõ là không có.]

## 7. Xác nhận

Đánh dấu ô dưới đây để đồng ý. Khi đồng ý, cột `consent_confirmed` nhận giá trị `yes`.

- [ ] Tôi đã đọc văn bản này, đồng ý tham gia, và đồng ý để phiếu của tôi được dùng theo mục 3.

Mã bí danh: ____________  Họ tên (lưu ngoài repo): ____________  Chữ ký: ____________

Bản xác nhận có chữ ký được lưu ngoài repo và không đưa vào bộ dữ liệu.
