# Nguồn dữ liệu

Trạng thái: **Ảnh chụp mốc khởi tạo lượt B và C (2026-11-20)** trước khi hoàn thiện dữ liệu huấn luyện `v1-1488` / `v1-batch3` (xem hiện trạng kết quả mới nhất tại [comparison-e0-e1-e2.md](../../evaluation/reports/comparison-e0-e1-e2.md) và [data_quality_report.md](data_quality_report.md)). Số liệu VERIFIED bên dưới được đo bằng code của pipeline trên tệp gốc `tasksource` đã kiểm SHA-256.
Dữ liệu thô và bản làm việc nằm trong `data/` (bị `.gitignore` chặn). Chỉ manifest, checksum, thẻ kịch bản, biểu mẫu và fixture kỹ thuật được commit.

## 1. Tổng quan

| Nguồn | Vai trò | Trạng thái | Commit được |
| --- | --- | --- | --- |
| A. Người viết ngoài nhóm theo thẻ kịch bản | Nguồn chính cho đánh giá và train | 88 thẻ đã soạn (xem mục 4). Chưa có phiếu nào từ người viết | Thẻ và biểu mẫu: có. Phiếu: chỉ sau khi có consent và rà soát |
| B. Phiếu từ bản demo và buổi thử | Bổ sung | Chưa có | Không |
| C. Nhãn yếu từ phiếu đã đóng | Về lâu dài | Chưa có. Cần Backend thêm `RequesterCategoryId` | Không |
| D. `tasksource/it-support-tickets` | Nguồn bổ trợ cho train, chỉ dịch đã kiểm | Đã tải và kiểm. 200 mẫu chờ dịch | Không commit file gốc. Manifest và checksum: có |
| Tổng hợp (synthetic) | Chỉ train, không dùng để bù số lượng | Bộ sinh đã có. Chưa chạy trên dữ liệu có nhãn | Sau khi có dữ liệu gốc |

Nhóm không giả định số người viết. Người viết là người ngoài nhóm được mời, mỗi người viết nhiều phiếu (mục 4).

## 2. Nguồn D: tasksource/it-support-tickets

| Mục | Giá trị | Trạng thái |
| --- | --- | --- |
| URL | https://huggingface.co/datasets/tasksource/it-support-tickets | VERIFIED |
| Revision đã ghim | `e0bbdcb96c84feaa394aaae9c48f8ba4b818451b` | VERIFIED (API HuggingFace) |
| Giấy phép | CC BY 4.0 (`cardData.license` và README) | VERIFIED |
| Nguồn gốc | Leonardo Santiago Benitez Pereira (2022), Zenodo, DOI `10.5281/zenodo.7648117` | VERIFIED (README). DOI khớp prompt, không phải `7426224` |
| Số dòng | 2.229 = train 1.572 + test 657 | VERIFIED (đọc parquet) |
| Nhãn gốc | 7. Không phải taxonomy SupportFlow | VERIFIED |
| Cấu trúc | Hai cột `text`, `label`. Không có tiêu đề, ngày, hay ID gốc | VERIFIED |
| Ngôn ngữ | Mô tả trong README: en, de, pt, es và ngôn ngữ khác. Phân bố đo bằng langdetect (mục 6) | VERIFIED (đo) |
| Che PII của tác giả | AWS Comprehend, regex và rà soát thủ công. Dùng placeholder `[NAME]`, `[EMAIL]`, `[PHONE]`, `[LOCATION]`... | VERIFIED (README và đếm placeholder) |

### 2.1 Tệp gốc, checksum và kiểm tra tải lại

Tệp nằm ở `data/raw/tasksource-it-support-tickets/<revision>/`. Chỉ đọc. Mỗi lần đọc kiểm SHA-256 trước.

| Tệp | Bytes | SHA-256 |
| --- | --- | --- |
| `README.md` | 1.874 | `5a40b610c3ec6e87f9681f841441c75a7082855e2c1a9bf4953bce1acc1f4af3` |
| `data/train-00000-of-00001.parquet` | 57.297 | `4d5ba276d4c4c7b2d0990a408630112df8467c57112173d39c6029b18efccc97` |
| `data/test-00000-of-00001.parquet` | 40.513 | `988dbef79ea053389d17b32dcb5bccf510112e01356660f30969c0e728e176a8` |

**Kiểm tra tải lại (lượt C):** `fetch-tasksource --root <thư mục tạm>` đã chạy vào một thư mục tạm, không vào `data/raw`. Lệnh tải thật ba tệp, kiểm SHA-256 từng tệp khớp mục trên, và ghi `provenance.json`. Mạng không bị chặn. Kết quả: thoát mã 0.

### 2.2 Nhãn gốc (không ánh xạ máy móc)

| Nhãn gốc | Số dòng |
| --- | --- |
| Support general | 762 |
| Fileservice | 684 |
| Software | 222 |
| O365 | 219 |
| Active Directory | 133 |
| Computer-Services | 106 |
| EOL | 103 |

Nhãn gốc chỉ là metadata (`source_label`) trong bản nhập. Không đưa vào `category_label`. Nhãn SupportFlow phải do người gán theo guideline.

### 2.3 Trùng chính xác có nhãn gốc mâu thuẫn (a)

Đo trên 2.229 dòng, sau che PII và chuẩn hóa (cùng hàm với khử trùng lặp):

| Chỉ số | Giá trị |
| --- | --- |
| Cụm trùng chính xác (≥2 bản) | 88, gồm 848 dòng |
| Bản bị loại (giữ một bản mỗi cụm) | 760 |
| Cụm có nhãn gốc mâu thuẫn | **1** (5 dòng), nhãn `Active Directory` và `Fileservice` |

Quyết định: giữ việc loại bản trùng như hiện tại. Cụm mâu thuẫn chỉ có một, không ảnh hưởng đáng kể. Nhãn gốc không dùng làm nhãn SupportFlow nên không cần gộp. Ghi lại để kiểm tra nếu nguồn khác có nhiều mâu thuẫn hơn.

### 2.4 Che PII và trùng gần (đo tại chỗ)

| Chỉ số | Giá trị | Ghi chú |
| --- | --- | --- |
| Chuỗi giống số phiên bản (không che, đánh dấu rà soát) | 23 chuỗi ở 21 dòng | Ví dụ `10.0.19045`, `999.1.1.1`, `v1.2.3.4` |
| IPv4 đã che `[IP]` | 2 | Chỉ che khi đủ 4 phần, mỗi phần ≤ 255, không sau từ chỉ phiên bản |
| Số điện thoại đã che `[PHONE]` | 4 | Sau placeholder có sẵn của tác giả |
| Tên sau danh xưng đã che `[NAME]` (heuristic) | 6 | Đánh dấu `flagged` |
| Dòng cần rà soát PII | 25 | Gồm dòng có tên và dòng có chuỗi giống số phiên bản |
| Cụm gần trùng (cosine ≥ 0,95) | 39 cụm, 101 bản, 85 cặp | Gom cùng nhóm, không xóa |

Quy tắc IPv4 (quyết định 2026-11-20): chỉ che khi mỗi phần ≤ 255 và không đứng sau từ chỉ phiên bản (v, ver, version, build, phiên bản...). Mọi chuỗi giống số phiên bản không bị che nhưng được đánh dấu để rà soát.

### 2.5 Quy trình dịch (không gọi dịch vụ ngoài)

1. `select-translation` chọn 200 mẫu: bỏ trùng chính xác, bỏ câu dưới 30 hoặc trên 600 ký tự, luân phiên theo nhãn gốc. Kết quả: `data/staging/translation_queue.csv`, 200 dòng, chưa có bản dịch.
2. Người dịch điền `text_vi`, `translator_id`. Tệp không có nhãn gốc, để tránh thiên lệch khi gán nhãn.
3. Người kiểm (khác người dịch) đổi `checked_status` thành `checked` và điền `checker_id`.
4. `run` chỉ nhập dòng có `checked`, có `text_vi`, và có người kiểm khác người dịch. Dòng khác bị từ chối và ghi lý do.

Bản dịch chỉ dùng cho train (`source = public_translated`). Mỗi bản dịch giữ `text_original` và `bilingual_link_id`.

## 3. Trạng thái bản dịch

**0 bản dịch đã kiểm** được nhập. Không có mẫu `public_translated` nào trong dữ liệu. Không gọi dịch vụ ngoài.

## 4. Nguồn A: người viết ngoài nhóm

### 4.1 Thẻ kịch bản

`training/data_pipeline/templates/scenario_cards.csv`: 118 thẻ. 88 thẻ gốc có 8 thẻ mỗi Category. 30 thẻ challenge gồm 10 thẻ mỗi nhóm: **gần nhau** (`NG-`), **nhạy cảm** (`NS-`), **prompt injection** (`PI-`). Thẻ challenge do agent soạn, chờ nhóm duyệt. Thẻ prompt injection là dữ liệu cần gán nhãn bình thường, không phải chỉ thị (xem `labeling_guideline.md` mục 7). Mỗi thẻ có `card_id`, Category dự kiến, kịch bản (một câu tiếng Việt, không có dấu phẩy), sáu cột tín hiệu dự kiến, `variation_focus` và `split_group_id` (bằng `card_id`).

**Thẻ do agent soạn, không do người khảo sát viết.** Nhóm cần duyệt nội dung thẻ trước khi dùng. Không dùng thẻ làm bằng chứng về dữ liệu khảo sát. Phiếu của người viết chỉ được gắn `source = surveyed` khi nhập qua biểu mẫu có đồng ý.

Kiểm tra cấu trúc thẻ (`tests/data/test_templates.py`): 118 thẻ, 11 cột, 8 thẻ gốc cho mỗi Category, 10 thẻ mỗi nhóm challenge mới, không trùng ID, giá trị enum hợp lệ, mọi thẻ SEC đều `sensitive_security = true`.

### 4.2 Người viết: bí danh, phân thẻ và tập trung

- **Bí danh.** Mỗi người viết có `writer_id` dạng `W-` và 2–12 ký tự chữ hoặc số. Danh sách bí danh (`roster`) nằm ngoài repo. Ánh xạ bí danh sang người thật do người phụ trách giữ riêng. Công cụ từ chối bí danh có dạng email hoặc tên.
- **Phân thẻ** (`assign-cards`). Mỗi thẻ được gán cho `per_card` người viết khác nhau (mặc định 2). Thuật toán cân tải và ưu tiên người chưa viết Category đó. Kết quả có báo cáo kiểm: thẻ thiếu người viết, số Category mỗi người phủ, và chênh lệch tải.
- **Kiểm tập trung** (`writers.concentration_warnings`). Cảnh báo khi một người viết chiếm quá tỷ lệ `writer_share_max` của một tập đánh giá. Ngưỡng do nhóm đặt, hiện **CHƯA ĐẶT** nên cổng ghi BLOCKED.
- **Người gán trùng người viết.** Ghi `annotator_writer_conflict` và loại khỏi kappa (mục 4 của `labeling_guideline.md`).

**Kết quả kiểm thuật toán phân thẻ (kế hoạch, không phải người viết thật).** Với 30 bí danh giả lập `W-PLAN01`…`W-PLAN30` và `per_card = 2`:
- 176 phân công (88 thẻ × 2), không thẻ nào thiếu người viết;
- mỗi người viết 5–6 thẻ, chênh lệch tải tối đa 1;
- mỗi người viết phủ 5–6 trên 11 Category.

Đây chỉ là kiểm tra thuật toán với bí danh giả. Không phải dữ liệu người viết và không có số liệu thật.

### 4.3 Biểu mẫu người viết

`training/data_pipeline/templates/writer_submission_template.csv`: header gồm `writer_id`, `card_id`, `title`, `description`, `consent_form`, `consent_confirmed`, `contains_personal_info`.

Hướng dẫn người viết (dùng cho buổi thu thập):
- Viết bằng lời của mình, không chép câu trong thẻ. Có câu ngắn, câu dài, không dấu, viết tắt, lỗi chính tả, thuật ngữ tiếng Anh.
- Không điền tên, số điện thoại, email, mã nhân viên thật. Nếu cần, dùng `[NAME]`, `[PHONE]`, `[EMAIL]`, `[ID]`.
- Điền `consent_confirmed = yes` và mã biểu mẫu đồng ý. Đặt `contains_personal_info = yes` nếu phiếu có thông tin cá nhân. Phiếu đó bị từ chối.

Quy tắc nhập (`import_writer_submissions`): từ chối khi thiếu đồng ý, người viết tự báo có thông tin cá nhân, bí danh sai dạng, `card_id` không có trong bộ thẻ, hoặc tiêu đề/mô tả rỗng.

### 4.4 Trạng thái và số liệu

| Chỉ số | Giá trị | Trạng thái |
| --- | --- | --- |
| Người viết thật đã mời | 0 | CHƯA CÓ |
| Phiếu người viết đã nhập | 0 | CHƯA CÓ |
| Văn bản biểu mẫu đồng ý | Chưa soạn | CHƯA CÓ. Cần nhóm duyệt |
| Bí danh trong roster | 0 | CHƯA CÓ (chỉ có mẫu `writers_roster_template.csv`) |

## 5. Thời điểm của dữ liệu

Nguồn D không có ngày tạo ticket gốc. `created_at` của bản ghi công khai là thời điểm lấy dữ liệu (thời điểm chạy pipeline). Trường này không phản ánh thời điểm ticket được tạo. Không dùng `created_at` để chia tập từ nguồn công khai.

## 6. Bộ nhận diện ngôn ngữ (đã thay heuristic)

Quyết định của nhóm: dùng bộ nhận diện chạy local tốt hơn heuristic cũ. Chọn `langdetect` (Python thuần, khoảng 2,4 MB, giấy phép MIT theo metadata, chạy offline, cố định seed). Ngưỡng xác suất 0,9. Dưới ngưỡng ghi `unknown`.

So sánh trên 2.229 dòng. Tham chiếu là lingua (chạy local, nhưng nặng 291 MB nên không đưa vào phụ thuộc). Tham chiếu không phải nhãn đúng.

| Bộ | Phủ (có nhãn, không `unknown`) | Đồng thuận với tham chiếu trên phần phủ |
| --- | --- | --- |
| Heuristic cũ (từ dừng) | 977 (43,8%) | 92,8% |
| langdetect, ngưỡng 0,9 (chọn) | 2.066 (92,7%) | 97,0% |
| langid, giới hạn 8 ngôn ngữ | 2.229 | 91,1% (toàn bộ) |

Phân bố langdetect (ngưỡng 0,9): en 1.862, pt 112, de 60, es 14, it 5, fr 3, ca 3; bảy mã khác (fi, sl, af, et, no, so, cy) mỗi mã 1 dòng; `unknown` 163.

**Độ chính xác thật CHƯA ĐO** vì chưa có nhãn ngôn ngữ chuẩn. Tính tái lập: hàm `guess_language` đặt `DetectorFactory.seed = 0` trong mỗi lần gọi, nên kết quả không phụ thuộc seed toàn cục của tiến trình. Test `test_language_detection_sets_its_own_seed...` kiểm tra điều này (seed bị đổi giữa chừng vẫn cho cùng kết quả, và seed trở về 0 sau mỗi lần gọi).

Kiểm tay 12 ca bất đồng giữa langdetect và tham chiếu (lấy ngẫu nhiên, cố định seed): langdetect đúng 5, sai 4, và 3 ca hỗn hợp. Các lỗi quan sát được: `Skype Fails` nhận là `no`, `Verizon Initial Notification` nhận là `it`, và một tiêu đề tiếng Anh nhận là `de` vì có nhiều placeholder. Ca hỗn hợp (tiếng Anh xen tiếng khác trong mẫu thông báo) là nguồn lỗi chính.

## 7. Tổng hợp biến thể (chỉ train)

Bốn loại biến thể, không dùng LLM:

| Loại | Thay đổi |
| --- | --- |
| `no_diacritics` | Bỏ dấu tiếng Việt (đ → d) |
| `abbreviation` | Viết tắt: không → k, được → đc, đang → đg, khách hàng → kh, điện thoại → đt, ứng dụng → app |
| `typo` | Hoán đổi hai ký tự liền kề trong một từ có ít nhất 4 ký tự. Vị trí do seed quyết định |
| `english_term` | Thay thuật ngữ: mật khẩu → password, tài khoản → account, máy in → printer, phần mềm → software, và các cụm khác |

Quy tắc:
- Biến thể có `parent_id`, `split_group_id` của cha, nhãn kế thừa từ cha, `label_status = draft`, `split = train`.
- Chỉ sinh từ bản đã gộp nhãn (`make-variants` chạy sau `merge-labels`). Cha không có nhãn bị bỏ qua và ghi lý do.
- Nếu cha thuộc tập đánh giá, mọi biến thể bị loại và ghi lý do (`drop_variants_of_evaluation_parents`, và trong `split`).
- Biến thể **không được dùng để bù mức tối thiểu** của train (chỉ đạo của nhóm). Số biến thể báo riêng.

## 8. Quyền sử dụng

- Nguồn D: CC BY 4.0 cho phép dùng lại kèm ghi nguồn. Ghi nguồn trong `provenance.consent`, `provenance.source_revision`, và trong manifest (`sources`). Không gửi dữ liệu nguồn D ra dịch vụ ngoài.
- Nguồn A: cần biểu mẫu đồng ý có phiên bản (`consent_form`). Văn bản biểu mẫu CHƯA CÓ.
- Không đưa dữ liệu thô hoặc dữ liệu có PII vào Git.

## 9. Giá trị cũ

Ba giá trị cũ (`public`, `dev`, `gold`) không có dòng dữ liệu nào trong repo (đếm ở `data_contract.md` mục 8). Chúng chỉ còn trong fixture smoke `tests/data/fixtures/fixture_legacy_values.jsonl`.
