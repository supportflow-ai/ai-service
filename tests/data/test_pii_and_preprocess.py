import pytest

from supportflow_ai.adapters.classifiers.ml.text import normalize
from training.data_pipeline.dedup import Item, deduplicate
from training.data_pipeline.pii import mask_pii
from training.data_pipeline.preprocess import (
    clean_text,
    derive_title,
    prepare,
    reject_reason,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("liên hệ minh.tran@example.com", "liên hệ [EMAIL]"),
        ("ip 10.20.30.40 bị chặn", "ip [IP] bị chặn"),
        ("gọi 0912 345 678 gấp", "gọi [PHONE] gấp"),
        ("mã nhân viên NV12345 nghỉ", "mã nhân viên [ID] nghỉ"),
        ("anh Trần Văn Minh qua chat", "anh [NAME] qua chat"),
        ("Mr Smith can't login", "Mr [NAME] can't login"),
    ],
)
def test_structured_pii_is_masked(text, expected):
    assert mask_pii(text).text == expected


@pytest.mark.parametrize(
    "text",
    [
        "ngày 2026-11-20 máy chạy",  # ngày không phải số điện thoại
        "INC-2026-000123 lỗi",  # mã ticket không bị che
        "anh lỗi máy in",  # danh xưng không kèm tên viết hoa
        "[PHONE] và [NAME] có sẵn",  # placeholder có sẵn không tính là che mới
    ],
)
def test_non_pii_is_left_unchanged(text):
    result = mask_pii(text)
    assert result.text == text
    assert result.counts == {} and result.flagged is False


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("máy 192.168.1.20 không ping", "máy [IP] không ping"),
        ("kết nối 255.255.255.255 lỗi", "kết nối [IP] lỗi"),
    ],
)
def test_ipv4_with_octets_up_to_255_is_masked(text, expected):
    assert mask_pii(text).text == expected


@pytest.mark.parametrize(
    "text",
    [
        "build 10.0.19045 bị lỗi",  # 19045 > 255: giống số phiên bản
        "phiên bản 1.2.3.4 cài sai",  # có từ chỉ phiên bản
        "v1.2.3.4 cần cập nhật",
        "mã 999.1.1.1 lạ",  # 999 > 255
    ],
)
def test_version_like_numbers_are_kept_and_flagged(text):
    result = mask_pii(text)
    assert "[IP]" not in result.text
    assert result.flagged is True
    assert "version_like_number" in result.review_reasons


def test_name_masking_is_flagged_for_review_and_counted():
    result = mask_pii("minh.tran@example.com và anh Trần Văn Minh")
    assert result.counts == {"EMAIL": 1, "NAME": 1}
    assert result.flagged is True
    assert "Minh" not in result.text


def test_clean_text_normalizes_nfc_and_removes_control_characters():
    assert clean_text("Không\x00 kết nối\x07 được\n\n VPN  ") == "Không kết nối được VPN"
    assert clean_text("é") == "é"


def test_reject_reason_for_empty_and_too_long_inputs():
    assert reject_reason("  \x00 ") == "rỗng sau khi làm sạch"
    assert reject_reason("a" * 4001).startswith("vượt")
    assert reject_reason("hợp lệ") is None


def test_prepare_uses_the_shared_normalizer_and_keeps_diacritics():
    prepared = prepare("VPN Không kết nối được")
    assert prepared.normalized == normalize("VPN Không kết nối được")
    assert "không" in prepared.normalized
    assert "Không" in prepared.text  # bản lưu giữ không bị mất dấu hay hoa


def test_derive_title_takes_first_sentence_and_limits_length():
    assert derive_title("Không kết nối được VPN. Vui lòng kiểm tra lại.") == (
        "Không kết nối được VPN"
    )
    assert len(derive_title("a" * 300)) == 120


def test_exact_duplicates_are_removed_with_reason_and_kept_id():
    result = deduplicate(
        [Item("T2", "abc def"), Item("T1", "abc def"), Item("T3", "xyz")], threshold=0.95
    )
    assert [i.ticket_id for i in result.kept] == ["T1", "T3"]
    assert result.removed == [
        {"ticket_id": "T2", "reason": "exact_duplicate", "kept_ticket_id": "T1"}
    ]


def test_near_duplicates_share_a_group_but_are_not_removed():
    base = "không đăng nhập được sáng nay em nhập sai mật khẩu nhiều lần nên bị khóa tài khoản"
    result = deduplicate(
        [Item("T1", base), Item("T2", base + "."), Item("T3", "máy in không in được")],
        threshold=0.95,
    )
    assert [i.ticket_id for i in result.kept] == ["T1", "T2", "T3"]
    assert result.group_of["T1"] == result.group_of["T2"] == "NG-T1"
    assert result.group_of["T3"] == "T3"
    pair = result.near_duplicate_pairs[0]
    assert {pair["a"], pair["b"]} == {"T1", "T2"} and pair["similarity"] >= 0.95


def test_threshold_controls_near_duplicate_grouping():
    base = "không đăng nhập được sáng nay em nhập sai mật khẩu"
    result = deduplicate([Item("T1", base), Item("T2", base + " lần nữa")], threshold=0.999)
    assert result.near_duplicate_pairs == []
    assert result.group_of == {"T1": "T1", "T2": "T2"}


def test_deduplication_is_deterministic():
    items = [Item("T9", "abc"), Item("T1", "abc def"), Item("T5", "abc def")]
    assert deduplicate(items).removed == deduplicate(list(reversed(items))).removed
