import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from training.data_pipeline import sources
from training.data_pipeline.schema import TicketRecord
from training.data_pipeline.store import sha256_file

FIXTURES = Path(__file__).parent / "fixtures"
AT = "2026-11-20T08:00:00Z"
LABELS = ["Active Directory", "Software", "O365"]


def _parquet(path: Path, texts: list[str], labels: list[int]) -> None:
    table = pa.table({"text": texts, "label": labels})
    meta = {"info": {"features": {"label": {"names": LABELS}}}}
    table = table.replace_schema_metadata({b"huggingface": json.dumps(meta).encode("utf-8")})
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, path)


def _tasksource_tree(root: Path) -> Path:
    _parquet(
        root / "data/train-00000-of-00001.parquet",
        ["Outlook không gửi được mail", "Cài Office 365 lỗi"],
        [2, 0],
    )
    _parquet(root / "data/test-00000-of-00001.parquet", ["Phần mềm treo máy"], [1])
    return root


def test_verify_detects_checksum_mismatch(tmp_path, monkeypatch):
    root = _tasksource_tree(tmp_path)
    pinned = {
        "data/train-00000-of-00001.parquet": sha256_file(
            root / "data/train-00000-of-00001.parquet"
        ),
        "data/test-00000-of-00001.parquet": sha256_file(root / "data/test-00000-of-00001.parquet"),
    }
    monkeypatch.setattr(sources, "TASKSOURCE_FILES", pinned)
    assert set(sources.verify_tasksource(root)) == set(pinned)

    (root / "data/test-00000-of-00001.parquet").write_bytes(b"changed")
    with pytest.raises(ValueError, match="SHA-256 lệch"):
        sources.verify_tasksource(root)


def test_read_tasksource_keeps_original_text_and_source_labels(tmp_path, monkeypatch):
    root = _tasksource_tree(tmp_path)
    pinned = {
        rel: sha256_file(root / rel)
        for rel in ("data/train-00000-of-00001.parquet", "data/test-00000-of-00001.parquet")
    }
    monkeypatch.setattr(sources, "TASKSOURCE_FILES", pinned)
    monkeypatch.setattr(sources, "TASKSOURCE_EXPECTED_ROWS", 3)
    monkeypatch.setattr(sources, "TASKSOURCE_EXPECTED_LABELS", 3)

    rows = sources.read_tasksource(root)
    assert [r.source_id for r in rows] == [
        "tasksource-train-00000",
        "tasksource-train-00001",
        "tasksource-test-00000",
    ]
    assert rows[0].text == "Outlook không gửi được mail" and rows[0].source_label == "O365"
    assert rows[2].split_origin == "test" and rows[2].source_label == "Software"


def test_read_tasksource_rejects_unexpected_row_count(tmp_path, monkeypatch):
    root = _tasksource_tree(tmp_path)
    pinned = {
        rel: sha256_file(root / rel)
        for rel in ("data/train-00000-of-00001.parquet", "data/test-00000-of-00001.parquet")
    }
    monkeypatch.setattr(sources, "TASKSOURCE_FILES", pinned)
    with pytest.raises(ValueError, match="khác giá trị đã xác minh"):
        sources.read_tasksource(root)


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("I cannot connect to the VPN from my home", "en"),
        ("Ich kann nicht mit der VPN verbinden, bitte helfen", "de"),
        ("Não consigo acessar o email da empresa, não funciona", "pt"),
        ("No puedo acceder, mi cuenta está bloqueada con gracias", "es"),
        ("Tôi không kết nối được VPN và máy in", "vi"),
        ("123 456", "unknown"),
    ],
)
def test_language_heuristic(text, language):
    assert sources.guess_language(text) == language


def _row(index: int, text: str, label: str) -> sources.SourceRow:
    return sources.SourceRow(f"tasksource-train-{index:05d}", "train", text, label)


def test_language_detection_sets_its_own_seed_so_results_do_not_depend_on_global_state():
    from langdetect import DetectorFactory

    texts = [
        "I cannot connect to the VPN from my home",
        "Ich kann nicht mit der VPN verbinden, bitte helfen",
        "Tôi không kết nối được VPN và máy in",
    ]
    DetectorFactory.seed = 12345
    first = [sources.guess_language(text) for text in texts]
    assert DetectorFactory.seed == 0  # hàm đặt seed cố định sau mỗi lần gọi
    DetectorFactory.seed = 999  # một đoạn mã khác đổi seed toàn cục
    second = [sources.guess_language(text) for text in texts]
    assert first == second == ["en", "de", "vi"]
    assert [sources.guess_language(text) for text in texts] == first


def test_selection_skips_duplicates_and_length_outliers_and_balances_labels():
    rows = [
        _row(0, "Máy in không in được từ sáng nay", "Fileservice"),
        _row(1, "Máy in không in được từ sáng nay", "Fileservice"),  # trùng chính xác
        _row(2, "ngắn", "Fileservice"),  # quá ngắn
        _row(3, "Outlook không đồng bộ được lịch họp", "O365"),
        _row(4, "Phần mềm kế toán báo lỗi khi xuất file", "Software"),
    ]
    selected = sources.select_for_translation(rows, limit=3)
    assert [r.source_id for r in selected] == [
        "tasksource-train-00000",
        "tasksource-train-00003",
        "tasksource-train-00004",
    ]


def test_translation_import_accepts_only_checked_rows_with_independent_checker():
    records, rejected = sources.import_translations(
        FIXTURES / "fixture_translations_checked.csv", AT
    )
    assert [r["ticket_id"] for r in records] == ["PT-FX-T1", "PT-FX-T5"]
    reasons = {r["source_id"]: r["reason"] for r in rejected}
    assert reasons["FX-T2"].startswith("checked_status")
    assert reasons["FX-T3"] == "người kiểm trùng người dịch"
    assert reasons["FX-T4"] == "thiếu text_vi"

    for record in records:
        model = TicketRecord.model_validate(record)
        assert model.source == "public_translated" and model.split == "train"
        assert model.label_status == "draft" and model.category_label is None
        assert model.bilingual_link_id.startswith("BL-") and model.text_original


def test_writer_import_checks_consent_personal_info_and_cards_and_masks_text():
    records, rejected = sources.import_writer_submissions(
        FIXTURES / "fixture_writer_submissions.csv",
        FIXTURES / "fixture_scenario_cards.csv",
        AT,
    )
    accepted = {r["ticket_id"]: r for r in records}
    assert set(accepted) == {"SV-00001", "SV-00002", "SV-00006", "SV-00007", "SV-00008"}
    reasons = {r["row"]: r["reason"] for r in rejected}
    assert reasons == {
        "3": "thiếu đồng ý hoặc biểu mẫu đồng ý",
        "4": "người viết tự báo có thông tin cá nhân",
        "5": "card_id 'FX-UNKNOWN-99' không có trong bộ thẻ",
    }
    masked = accepted["SV-00002"]
    assert "[NAME]" in masked["text_description"] and "[EMAIL]" in masked["text_description"]
    assert "Minh" not in json.dumps(masked, ensure_ascii=False)
    assert masked["pii_review_status"] == "flagged"
    assert accepted["SV-00001"]["split_group_id"] == "FX-ACC-01"
    for record in accepted.values():
        TicketRecord.model_validate(record)
