from pathlib import Path

import pytest

from training.data_pipeline import labeling, pipeline, sources
from training.data_pipeline.schema import TicketRecord
from training.data_pipeline.store import read_csv, write_csv

FIXTURE_DIR = Path(__file__).parent / "fixtures"
AT = "2026-11-20T08:00:00Z"


def _curated_from_fixtures() -> list[dict]:
    translated, _ = sources.import_translations(
        FIXTURE_DIR / "fixture_translations_checked.csv", AT
    )
    submitted, _ = sources.import_writer_submissions(
        FIXTURE_DIR / "fixture_writer_submissions.csv",
        FIXTURE_DIR / "fixture_scenario_cards.csv",
        AT,
    )
    return pipeline.build_curated(translated + submitted, dedup_threshold=0.95)["records"]


def _annotations(name: str):
    annotations, errors = labeling.read_annotations(FIXTURE_DIR / name)
    assert errors == []
    return annotations


def _row(**overrides) -> dict:
    base = {
        "annotator_id": "FX-ANN-X",
        "sample_id": "S1",
        "text_title": "t",
        "text_description": "d",
        "category": "",
        "impact": "",
        "urgency": "",
        "infra_domain": "",
        "flags": "",
        "annotator_confidence": "",
        "evidence": "",
        "notes": "",
    }
    base.update(overrides)
    return base


def test_batches_contain_only_text_and_respect_batch_size():
    records = _curated_from_fixtures()
    batches = labeling.annotation_batches(records, "FX-ANN-A", batch_size=4)
    flat = [row for batch in batches for row in batch]
    assert len(batches) == 2 and all(len(b) <= 4 for b in batches)
    assert {row["sample_id"] for row in flat} == {r["ticket_id"] for r in records}
    assert all(row["category"] == "" and row["impact"] == "" for row in flat)
    assert set(flat[0]) == set(labeling.ANNOTATION_COLUMNS)


def test_batch_size_must_be_positive():
    with pytest.raises(ValueError):
        labeling.annotation_batches([], "FX-ANN-A", batch_size=0)


def test_fixture_annotation_files_parse_without_errors():
    assert len(_annotations("fixture_annotations_a.csv")) == 6
    b = _annotations("fixture_annotations_b.csv")
    assert b["SV-00006"].flags == ("needs-context",) and b["SV-00006"].category == ""


@pytest.mark.parametrize(
    ("row", "fragment"),
    [
        ({"category": "VPN", "impact": "Low"}, "impact 'Low'"),
        ({"category": "VPN", "urgency": "Medium"}, "urgency 'Medium'"),
        ({"category": "INFRA"}, "ngoài taxonomy"),
        ({"category": "", "flags": ""}, "thiếu category"),
        ({"category": "VPN", "flags": "bogus"}, "cờ không hợp lệ"),
        ({"category": "VPN", "infra_domain": "cloud"}, "infra_domain"),
    ],
)
def test_annotation_rules_reject_out_of_policy_values(tmp_path, row, fragment):
    path = tmp_path / "a.csv"
    write_csv([_row(**row)], path, labeling.ANNOTATION_COLUMNS)
    annotations, errors = labeling.read_annotations(path)
    assert annotations == {}
    assert fragment in errors[0]["reason"]


def test_merge_sets_resolution_and_keeps_adjudication_reason_separate():
    records = _curated_from_fixtures()
    a = _annotations("fixture_annotations_a.csv")
    b = _annotations("fixture_annotations_b.csv")
    adjudications, errors = labeling.read_adjudications(FIXTURE_DIR / "fixture_adjudication.csv")
    assert errors == []

    result = labeling.merge_labels(records, a, b, adjudications)
    by_id = {r["ticket_id"]: r for r in result["records"]}

    agreed = by_id["SV-00001"]
    assert agreed["resolution"] == "agreement" and agreed["category_label"] == "ACC"
    assert agreed["adjudication_reason"] is None
    assert agreed["annotator_ids"] == ["FX-ANN-A", "FX-ANN-B"]

    impact_fixed = by_id["SV-00002"]
    assert impact_fixed["resolution"] == "adjudicated" and impact_fixed["impact_label"] == "High"
    assert impact_fixed["adjudication_reason"].startswith("FIXTURE")

    urgency_fixed = by_id["PT-FX-T5"]
    assert urgency_fixed["resolution"] == "adjudicated" and urgency_fixed["urgency_label"] == "High"

    assert [row["sample_id"] for row in result["queue"]] == ["PT-FX-T1"]
    assert result["queue"][0]["disagreed_axes"] == "category"
    assert "PT-FX-T1" not in {r["ticket_id"] for r in result["records"]}
    assert result["excluded"] == [{"ticket_id": "SV-00006", "reason": "needs-context"}]
    assert result["missing"] == [] and result["invalid"] == []
    for record in result["records"]:
        TicketRecord.model_validate(record)
        assert record["label_status"] != "gold"


def test_disagreement_without_reason_or_adjudicator_on_annotator_is_invalid():
    records = _curated_from_fixtures()
    a = _annotations("fixture_annotations_a.csv")
    b = _annotations("fixture_annotations_b.csv")
    no_reason = {
        "SV-00002": {
            "sample_id": "SV-00002",
            "adjudicator_id": "FX-ADJ",
            "category": "VPN",
            "impact": "High",
            "urgency": "",
            "adjudication_reason": "",
        },
    }
    result = labeling.merge_labels(records, a, b, no_reason)
    assert {"ticket_id": "SV-00002", "reason": "bất đồng nhưng thiếu lý do phân xử"} in result[
        "invalid"
    ]

    same_person = {
        "SV-00002": {
            "sample_id": "SV-00002",
            "adjudicator_id": "FX-ANN-A",
            "category": "VPN",
            "impact": "High",
            "urgency": "",
            "adjudication_reason": "x",
        },
    }
    result = labeling.merge_labels(records, a, b, same_person)
    reason = "người phân xử trùng người gán hoặc người viết"
    assert {"ticket_id": "SV-00002", "reason": reason} in result["invalid"]


def test_adjudicator_who_wrote_the_ticket_is_rejected():
    records = _curated_from_fixtures()
    a = _annotations("fixture_annotations_a.csv")
    b = _annotations("fixture_annotations_b.csv")
    writer_as_adjudicator = {
        "SV-00002": {
            "sample_id": "SV-00002",
            "adjudicator_id": "W-FX02",
            "category": "VPN",
            "impact": "High",
            "urgency": "",
            "adjudication_reason": "x",
        },
    }
    result = labeling.merge_labels(records, a, b, writer_as_adjudicator)
    assert any(item["ticket_id"] == "SV-00002" for item in result["invalid"])


def test_writer_annotator_conflict_is_recorded_and_excluded_from_kappa(tmp_path):
    records = _curated_from_fixtures()
    # Người gán A trùng người viết của SV-00001 (W-FX01): ghi rõ và loại khỏi kappa.
    a_rows = read_csv(FIXTURE_DIR / "fixture_annotations_a.csv")
    for row in a_rows:
        if row["sample_id"] == "SV-00001":
            row["annotator_id"] = "W-FX01"
    write_csv(a_rows, tmp_path / "a.csv", list(a_rows[0].keys()))
    a, _ = labeling.read_annotations(tmp_path / "a.csv")
    b = _annotations("fixture_annotations_b.csv")
    writer_of = {r["ticket_id"]: r["writer_id"] for r in records if r.get("writer_id")}

    result = labeling.merge_labels(records, a, b, {})
    by_id = {r["ticket_id"]: r for r in result["records"]}
    assert by_id["SV-00001"]["annotator_writer_conflict"] == ["W-FX01"]
    assert "W-FX01" in by_id["SV-00001"]["annotator_ids"]
    assert result["stats"]["writer_conflict"] == 1

    report = labeling.agreement_report(a, b, writer_of)
    assert report["excluded_writer_conflict"] == 1
    assert report["paired_samples"] == 5


def test_missing_annotation_is_reported_not_silently_dropped():
    records = _curated_from_fixtures()
    a = {k: v for k, v in _annotations("fixture_annotations_a.csv").items() if k != "SV-00008"}
    b = _annotations("fixture_annotations_b.csv")
    result = labeling.merge_labels(records, a, b, {})
    assert "SV-00008" in result["missing"]


def test_cohen_kappa_matches_hand_computed_value():
    # Hai người, bốn mẫu: đồng ý 3/4, Pe = 0,5, kappa = (0,75 - 0,5) / 0,5 = 0,5.
    # Đây là kiểm thử hàm, không phải kết quả trên dữ liệu.
    assert labeling.cohen_kappa(["Y", "Y", "N", "N"], ["Y", "N", "N", "N"]) == pytest.approx(0.5)
    assert labeling.cohen_kappa(["A", "B", "C"], ["A", "B", "C"]) == pytest.approx(1.0)


def test_cohen_kappa_is_undefined_for_single_label_and_rejects_bad_input():
    assert labeling.cohen_kappa(["X", "X"], ["X", "X"]) is None
    with pytest.raises(ValueError):
        labeling.cohen_kappa(["A"], ["A", "B"])
    with pytest.raises(ValueError):
        labeling.cohen_kappa([], [])


def test_agreement_report_counts_only_paired_samples():
    report = labeling.agreement_report(
        _annotations("fixture_annotations_a.csv"), _annotations("fixture_annotations_b.csv")
    )
    assert report["paired_samples"] == 6
    assert report["category"]["n"] == 6
    assert report["impact"]["raw_agreement"] is not None
