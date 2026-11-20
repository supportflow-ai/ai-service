from training.data_pipeline.schema import TicketRecord
from training.data_pipeline.synthetic import (
    VARIANT_KINDS,
    drop_variants_of_evaluation_parents,
    make_variants,
)


def _parent(**overrides):
    base = {
        "ticket_id": "SV-00001",
        "created_at": "2026-11-20T08:00:00Z",
        "source": "surveyed",
        "text_title": "Không kết nối được VPN",
        "text_description": "Từ nhà không kết nối được VPN, máy in ở văn phòng cũng không in được",
        "text_normalized": "không kết nối được vpn từ nhà không kết nối được vpn",
        "category_label": "VPN",
        "impact_label": None,
        "urgency_label": None,
        "label_status": "adjudicated",
        "annotator_ids": ["FX-ANN-A", "FX-ANN-B"],
        "label_a": {"category": "VPN", "impact": None, "urgency": None},
        "label_b": {"category": "VPN", "impact": None, "urgency": None},
        "guideline_version": "CAT-2026-01",
        "guideline_versions": {
            "category": "CAT-2026-01",
            "impact": "SEV-2026-01",
            "urgency": "SEV-2026-01",
        },
        "provenance": {
            "license": "nội bộ",
            "consent": "CONSENT-v1",
            "source_revision": "writer-template-v1",
            "checksum": "b" * 64,
        },
        "split_group_id": "FX-VPN-01",
        "split": "train",
        "pii_review_status": "pending",
    }
    base.update(overrides)
    return base


def test_each_kind_produces_a_valid_variant_that_inherits_labels_and_group():
    variants, skipped = make_variants(_parent(), VARIANT_KINDS, seed=1)
    assert skipped == []
    assert {v["ticket_id"].rsplit("-", 1)[-1] for v in variants} == set(VARIANT_KINDS)
    for variant in variants:
        model = TicketRecord.model_validate(variant)
        assert model.source == "synthetic" and model.split == "train"
        assert model.parent_id == "SV-00001"
        assert model.category_label == "VPN"
        assert model.split_group_id == "FX-VPN-01"
        assert model.label_status == "draft" and model.label_a is None


def test_variant_text_changes_in_the_expected_way():
    by_kind = {
        v["provenance"]["source_revision"]: v
        for v in make_variants(_parent(), VARIANT_KINDS, seed=1)[0]
    }
    assert "khong ket noi" in by_kind["synthetic-no_diacritics-v1"]["text_title"].lower()
    assert "đc" in by_kind["synthetic-abbreviation-v1"]["text_description"]
    assert "printer" in by_kind["synthetic-english_term-v1"]["text_description"]


def test_same_seed_gives_same_variants_and_typo_is_a_swap_of_two_letters():
    first = make_variants(_parent(), ("typo",), seed=42)[0]
    again = make_variants(_parent(), ("typo",), seed=42)[0]
    assert first == again
    original = _parent()["text_description"]
    changed = first[0]["text_description"]
    assert sorted(changed.replace(" ", "")) == sorted(original.replace(" ", ""))


def test_parent_in_evaluation_split_yields_no_variants():
    variants, skipped = make_variants(_parent(split="test", label_status="gold"), seed=1)
    assert variants == []
    assert skipped[0]["reason"] == "cha không ở train"


def test_unlabelled_or_synthetic_parent_is_skipped_with_reason():
    variants, skipped = make_variants(_parent(category_label=None), seed=1)
    assert variants == [] and skipped[0]["reason"] == "cha chưa có nhãn để kế thừa"
    variants, skipped = make_variants(_parent(source="synthetic"), seed=1)
    assert variants == [] and skipped[0]["reason"] == "nguồn cha không được tổng hợp"


def test_variants_of_evaluation_parents_are_dropped_and_reported():
    records = [
        {"ticket_id": "P-TEST", "source": "surveyed", "split": "test"},
        {
            "ticket_id": "SY-P-TEST-typo",
            "source": "synthetic",
            "parent_id": "P-TEST",
            "split": "train",
        },
        {"ticket_id": "P-TRAIN", "source": "real", "split": "train"},
        {
            "ticket_id": "SY-P-TRAIN-typo",
            "source": "synthetic",
            "parent_id": "P-TRAIN",
            "split": "train",
        },
    ]
    kept, dropped = drop_variants_of_evaluation_parents(records)
    assert [r["ticket_id"] for r in kept] == ["P-TEST", "P-TRAIN", "SY-P-TRAIN-typo"]
    assert dropped == [{"ticket_id": "SY-P-TEST-typo", "reason": "cha thuộc tập đánh giá"}]
