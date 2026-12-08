"""Kiểm thử người viết, thống kê, chia tập và cổng chất lượng.

Dữ liệu trong file này là dữ liệu tổng hợp để kiểm tra logic. Không tính vào dataset hay kappa.
Test PASS của cổng thu hẹp danh sách nhóm challenge để đạt PASS trong môi trường test. Điều này
không đổi quy định 7 nhóm challenge trong code thật, nơi thiếu thẻ sẽ cho BLOCKED.
"""

import random
import zlib
from collections import Counter

import pytest

from training.data_pipeline import quality, split, stats, writers
from training.data_pipeline.dedup import Item, cross_near_duplicates
from training.data_pipeline.schema import CATEGORY_CODES

ROSTER = [f"W-R{i:02d}" for i in range(1, 7)]
CHALLENGE_4 = ("Không dấu", "Code-switching", "Nhiều ý định", "Thiếu bối cảnh")


@pytest.fixture
def four_challenge_groups(monkeypatch):
    monkeypatch.setattr(split, "CHALLENGE_GROUPS", CHALLENGE_4)
    monkeypatch.setattr(quality, "CHALLENGE_GROUPS", CHALLENGE_4)


# ---------- người viết ----------


def _cards(n_per_category: int = 3) -> list[dict]:
    return [
        {"card_id": f"{category}-{i:02d}", "category_expected": category}
        for category in CATEGORY_CODES
        for i in range(1, n_per_category + 1)
    ]


def test_each_card_gets_distinct_writers_and_categories_are_spread():
    assignments, report = writers.assign_cards(_cards(), ROSTER, per_card=2, seed=1)
    assert set(Counter(a["card_id"] for a in assignments).values()) == {2}
    for card in {a["card_id"] for a in assignments}:
        on_card = [a["writer_id"] for a in assignments if a["card_id"] == card]
        assert len(set(on_card)) == 2
    assert report["cards_below_required_writers"] == []
    assert report["min_categories_per_writer"] >= 5
    assert report["load_spread"] <= 1


def test_assignment_is_deterministic_for_a_seed():
    first, _ = writers.assign_cards(_cards(), ROSTER, per_card=2, seed=42)
    again, _ = writers.assign_cards(_cards(), ROSTER, per_card=2, seed=42)
    assert first == again


@pytest.mark.parametrize("bad", ["ana@example.com", "W-X", "Nguyễn A"])
def test_roster_rejects_identity_like_aliases(bad):
    with pytest.raises(ValueError, match="không đúng dạng W-xxxx"):
        writers.assign_cards(_cards(1), ROSTER[:2] + [bad], per_card=2, seed=1)


def test_roster_must_be_large_enough_for_required_writers():
    with pytest.raises(ValueError, match="Cần ít nhất"):
        writers.assign_cards(_cards(1), ROSTER[:1], per_card=2, seed=1)


def test_concentration_warns_when_one_writer_dominates():
    records = [{"ticket_id": f"T{i}", "writer_id": "W-AA" if i < 8 else "W-BB"} for i in range(10)]
    assert writers.concentration_warnings(records, max_share=0.5) == ["W-AA chiếm 80.0% > 50.0%"]
    assert writers.concentration_warnings(records, max_share=0.9) == []


# ---------- thống kê ----------


def test_exact_duplicate_clusters_with_conflicting_source_labels_are_counted():
    rows = [
        {"source_id": "s1", "text": "Máy in không in được", "source_label": "Fileservice"},
        {"source_id": "s2", "text": "máy in không in được", "source_label": "Software"},
        {"source_id": "s3", "text": "Máy in không in được", "source_label": "Fileservice"},
        {"source_id": "s4", "text": "Outlook lỗi", "source_label": "O365"},
        {"source_id": "s5", "text": "Outlook lỗi", "source_label": "O365"},
    ]
    result = stats.exact_duplicate_label_conflicts(rows)
    assert result["exact_clusters"] == 2
    assert result["conflicting_clusters"] == 1
    assert result["rows_in_conflicting_clusters"] == 3
    assert result["examples"][0]["source_labels"] == ["Fileservice", "Software"]


def test_progress_report_counts_by_card_category_and_skips_synthetic():
    records = [
        {
            "ticket_id": "A1",
            "source": "surveyed",
            "card_id": "ACC-01",
            "pii_review_status": "reviewed",
            "label_status": "adjudicated",
        },
        {
            "ticket_id": "A2",
            "source": "surveyed",
            "card_id": "ACC-02",
            "pii_review_status": "pending",
            "label_status": "draft",
        },
        {
            "ticket_id": "P1",
            "source": "public_translated",
            "pii_review_status": "pending",
            "label_status": "draft",
        },
        {
            "ticket_id": "SY",
            "source": "synthetic",
            "card_id": "ACC-01",
            "pii_review_status": "reviewed",
            "label_status": "draft",
        },
    ]
    report = stats.progress_report(
        records, {"ACC-01": "ACC", "ACC-02": "ACC"}, {}, annotated_a={"A1"}, annotated_b={"A1"}
    )
    assert report["human_records"] == 3
    assert report["per_category"]["ACC"] == {
        "collected": 2,
        "pii_reviewed": 1,
        "annotated_a": 1,
        "annotated_b": 1,
        "adjudicated": 1,
        "gold": 0,
    }
    assert report["per_category"]["(không có thẻ)"]["collected"] == 1


# ---------- dữ liệu tổng hợp để kiểm tra logic ----------

FOCUS = {
    "Không dấu": "không dấu",
    "Code-switching": "code-switching",
    "Nhiều ý định": "nhiều ý định",
    "Thiếu bối cảnh": "thiếu ngữ cảnh",
}


def _human(
    ticket_id: str,
    category: str,
    group: str,
    *,
    text: str,
    status: str = "gold",
    card: str | None = None,
) -> dict:
    gold = status == "gold"
    return {
        "ticket_id": ticket_id,
        "created_at": "2026-11-20T08:00:00Z",
        "source": "surveyed",
        "text_title": f"tiêu đề {ticket_id}",
        "text_description": text,
        "text_normalized": text,
        "category_label": category,
        "impact_label": None,
        "urgency_label": None,
        "label_status": status,
        "resolution": "adjudicated" if gold or status == "adjudicated" else None,
        "annotator_ids": ["FX-ANN-A", "FX-ANN-B"],
        "label_a": {"category": category, "impact": "High", "urgency": None},
        "label_b": {"category": category, "impact": None, "urgency": None},
        "adjudication_reason": "FIXTURE: hai người gán khác nhau ở trục impact",
        "guideline_version": "CAT-2026-01",
        "guideline_versions": {
            "category": "CAT-2026-01",
            "impact": "SEV-2026-01",
            "urgency": "SEV-2026-01",
        },
        "provenance": {
            "license": "x",
            "consent": "CONSENT-v1",
            "source_revision": "r",
            "checksum": "c" * 64,
        },
        "split_group_id": group,
        "card_id": card,
        "writer_id": f"W-R{zlib.crc32(ticket_id.encode()) % 6 + 1:02d}",
        "split": "train",
        "pii_review_status": "reviewed",
    }


def _synthetic_child(parent: dict, index: int, text: str) -> dict:
    return {
        "ticket_id": f"SY-{parent['ticket_id']}-{index}",
        "created_at": parent["created_at"],
        "source": "synthetic",
        "parent_id": parent["ticket_id"],
        "text_title": text[:20],
        "text_description": text,
        "text_normalized": text,
        "category_label": parent["category_label"],
        "label_status": "draft",
        "guideline_version": "CAT-2026-01",
        "provenance": {
            "license": "x",
            "consent": "CONSENT-v1",
            "source_revision": "s",
            "checksum": "d" * 64,
        },
        "split_group_id": parent["split_group_id"],
        "split": "train",
        "pii_review_status": "reviewed",
    }


def _sentence(rng: random.Random, words: list[str], length: int = 14) -> str:
    return " ".join(rng.choice(words) for _ in range(length))


def _dataset(seed: int = 3):
    """Mỗi Category: một gold cho validation, một gold cho test, một synthetic cho train.
    Thêm bốn thẻ challenge (mỗi nhóm một mẫu gold)."""
    rng = random.Random(seed)
    words = [f"từ{n}" for n in range(400)]
    records: list[dict] = []
    for category in CATEGORY_CODES:
        records.append(
            _human(f"V-{category}", category, f"G-V-{category}", text=_sentence(rng, words))
        )
        records.append(
            _human(f"T-{category}", category, f"G-T-{category}", text=_sentence(rng, words))
        )
        train_text = _sentence(rng, words)
        parent = _human(
            f"TR-{category}", category, f"G-TR-{category}", text=train_text, status="adjudicated"
        )
        records.append(_synthetic_child(parent, 1, train_text))
        # Mẫu train do người viết tạo ra (không phải gold). Mức tối thiểu train chỉ đếm loại này.
        records.append(
            _human(
                f"TRH-{category}",
                category,
                f"G-TRH-{category}",
                text=_sentence(rng, words),
                status="adjudicated",
            )
        )
    card_focus: dict[str, str] = {}
    for g, group in enumerate(CHALLENGE_4):
        card = f"CH-{g:02d}"
        card_focus[card] = FOCUS[group]
        records.append(
            _human(f"CH-{g:02d}", "ACC", f"G-CH-{g:02d}", text=_sentence(rng, words), card=card)
        )
    return records, card_focus


def _quotas() -> dict[str, dict[str, int]]:
    return {"validation": {c: 1 for c in CATEGORY_CODES}, "test": {c: 1 for c in CATEGORY_CODES}}


# ---------- chia tập ----------


def test_split_keeps_groups_together_and_only_gold_goes_to_evaluation(four_challenge_groups):
    records, card_focus = _dataset()
    result = split.assign_splits(
        records, seed=7, card_focus=card_focus, quotas=_quotas(), challenge_target=1
    )
    by_id = {r["ticket_id"]: r for r in records}
    assignment = result["assignment"]
    for ticket_id, target in assignment.items():
        if target in {"validation", "test", "challenge"}:
            assert by_id[ticket_id]["label_status"] == "gold"
            assert by_id[ticket_id]["source"] in {"real", "surveyed"}
    groups: dict[str, set[str]] = {}
    for ticket_id, target in assignment.items():
        groups.setdefault(by_id[ticket_id]["split_group_id"], set()).add(target)
    assert all(len(s) == 1 for s in groups.values())
    assert result["challenge_shortage"] == {}
    assert set(result["shortage"]) == set()


def test_split_is_independent_of_input_order(four_challenge_groups):
    records, card_focus = _dataset()
    forward = split.assign_splits(
        records, seed=7, card_focus=card_focus, quotas=_quotas(), challenge_target=1
    )
    backward = split.assign_splits(
        list(reversed(records)), seed=7, card_focus=card_focus, quotas=_quotas(), challenge_target=1
    )
    assert forward["fingerprint"] == backward["fingerprint"]


def test_synthetic_children_of_evaluation_parents_are_dropped():
    parent = _human("P-EVAL", "VPN", "G-EVAL", text="một mô tả khác biệt hoàn toàn")
    child = _synthetic_child(parent, 1, "biến thể của cha đánh giá")
    other = _human("P-OTHER", "VPN", "G-OTHER", text="mô tả thứ hai khác hẳn")
    # Quota đủ cho cả hai cha để không phụ thuộc thứ tự xử lý nhóm (hash theo seed).
    result = split.assign_splits(
        [parent, child, other], seed=1, card_focus={}, quotas={"test": {"VPN": 2}}
    )
    assert result["assignment"]["P-EVAL"] == "test"
    assert result["dropped"] == [
        {"ticket_id": child["ticket_id"], "reason": "cha thuộc tập đánh giá"}
    ]
    assert child["ticket_id"] not in result["assignment"]


def test_public_translated_and_unlabelled_records_never_enter_evaluation():
    public = _human("PT-1", "VPN", "G-PT", text="dịch từ nguồn công khai mô tả")
    public["source"] = "public_translated"
    public.update({"text_original": "x", "bilingual_link_id": "BL-1", "source_language": "en"})
    draft = _human("D-1", "VPN", "G-D", text="ticket chưa gán nhãn để thử nghiệm", status="draft")
    draft.update({"category_label": None, "resolution": None, "label_a": None, "label_b": None})
    result = split.assign_splits(
        [public, draft], seed=1, card_focus={}, quotas={"test": {"VPN": 5}}
    )
    assert result["assignment"].get("PT-1") == "train"
    assert "D-1" in result["unlabelled"]
    assert "D-1" not in result["assignment"]


# ---------- cổng chất lượng ----------


def _kappa(paired: int = 10, value: float = 0.9) -> dict:
    axis = {"n": paired, "kappa": value, "raw_agreement": 0.95}
    return {
        "paired_samples": paired,
        "excluded_writer_conflict": 0,
        "category": axis,
        "impact": axis,
        "urgency": axis,
    }


def test_gate_is_blocked_with_no_data_and_names_each_missing_piece():
    gate = quality.run_gate(
        [], {}, quality.GateConfig(), card_focus={}, fingerprint_again=None, kappa_report=None
    )
    statuses = {c["id"]: c["status"] for c in gate["checks"]}
    assert gate["overall"] == "BLOCKED"
    assert statuses["schema_taxonomy"] == "BLOCKED"
    assert statuses["kappa"] == "BLOCKED"
    assert statuses["calibration_quota"] == "WARN"
    assert statuses["gold_policy"] == "BLOCKED"
    assert statuses["writer_concentration"] == "BLOCKED"
    assert statuses["manifest_checksum"] == "BLOCKED"


def test_gate_fails_on_group_leakage_across_splits(four_challenge_groups):
    records, _ = _dataset()
    by_id = {r["ticket_id"]: r for r in records}
    by_id["T-VPN"]["split_group_id"] = by_id["V-VPN"]["split_group_id"]
    assignment = {r["ticket_id"]: "train" for r in records}
    assignment["V-VPN"] = "validation"
    assignment["T-VPN"] = "test"
    gate = quality.run_gate(
        list(by_id.values()),
        assignment,
        quality.GateConfig(),
        card_focus={},
        fingerprint_again="x",
        kappa_report=_kappa(),
    )
    statuses = {c["id"]: c["status"] for c in gate["checks"]}
    assert statuses["group_leakage"] == "FAIL"
    assert statuses["synthetic_isolation"] == "PASS"
    assert gate["overall"] == "FAIL"


def test_gate_passes_only_when_every_gating_check_passes(four_challenge_groups, tmp_path):
    records, card_focus = _dataset()
    first = split.assign_splits(
        records, seed=7, card_focus=card_focus, quotas=_quotas(), challenge_target=1
    )
    again = split.assign_splits(
        list(reversed(records)), seed=7, card_focus=card_focus, quotas=_quotas(), challenge_target=1
    )
    config = quality.GateConfig(
        min_per_category={"train": 1, "validation": 1, "test": 1},
        challenge_target=1,
        writer_share_max=0.9,
        kappa_min={"category": 0.0, "impact": 0.0, "urgency": 0.0},
        gold_policy="adjudicated_only",
    )
    gate = quality.run_gate(
        records,
        first["assignment"],
        config,
        card_focus=card_focus,
        fingerprint_again=again["fingerprint"],
        kappa_report=_kappa(),
    )
    gating = {c["id"]: c["status"] for c in gate["checks"] if c["id"] != "manifest_checksum"}
    # Calibration chưa định mức là WARN, không chặn cổng.
    assert gating["calibration_quota"] == "WARN"
    assert all(status in {"PASS", "WARN"} for status in gating.values()), gating
    assert gate["overall"] == "PASS"
    assert gate["warnings"] == ["calibration_quota"]

    split_records = [
        dict(r, split=first["assignment"][r["ticket_id"]])
        for r in records
        if r["ticket_id"] in first["assignment"]
    ]
    manifest = quality.write_dataset(
        split_records, tmp_path / "v1", manifest_meta={"data_version": "v1"}, gate=gate
    )
    assert {"train.jsonl", "test.csv"} <= set(manifest["files"])
    assert quality.verify_manifest(tmp_path / "v1") == []
    (tmp_path / "v1" / "test.jsonl").write_text("tampered\n", encoding="utf-8")
    assert quality.verify_manifest(tmp_path / "v1") == ["SHA lệch test.jsonl"]


def test_cross_split_near_duplicates_are_detected():
    text = "không đăng nhập được sáng nay em nhập sai mật khẩu nhiều lần"
    pairs = cross_near_duplicates([Item("E1", text)], [Item("T1", text + ".")], threshold=0.95)
    assert pairs and pairs[0]["left"] == "E1" and pairs[0]["right"] == "T1"
    assert cross_near_duplicates([Item("E1", text)], [Item("T2", "máy in hỏng")]) == []


def test_rendered_report_says_blocked_is_not_a_data_error():
    gate = quality.run_gate(
        [], {}, quality.GateConfig(), card_focus={}, fingerprint_again=None, kappa_report=None
    )
    text = quality.render_markdown(gate, "Báo cáo thử")
    assert "Kết quả tổng: BLOCKED" in text
    assert "không phải lỗi dữ liệu" in text
