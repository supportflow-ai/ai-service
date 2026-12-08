"""Gold, kịch bản B (chưa bật), kiểm mẫu ca đồng thuận, rà PII, và tỷ lệ resolution theo split.

Dữ liệu là fixture kỹ thuật hoặc bản ghi tổng hợp để kiểm tra logic.
Không tính vào dataset hay kappa.
"""

from pathlib import Path

import pytest
from pydantic import ValidationError

from training.data_pipeline import __main__ as cli
from training.data_pipeline import gold, pipeline, quality
from training.data_pipeline.schema import (
    GOLD_ALLOWED_RESOLUTIONS,
    GOLD_RESOLUTIONS_AUDITED,
    TicketRecord,
)
from training.data_pipeline.store import read_jsonl, write_csv

FIXTURE_DIR = Path(__file__).parent / "fixtures"
AT = "2026-11-20T08:00:00Z"
AUDITED = {"gold_resolutions": GOLD_RESOLUTIONS_AUDITED}
ADJUDICATED_ONLY = {"gold_resolutions": GOLD_ALLOWED_RESOLUTIONS}


def _labels(category: str, impact: str | None = None) -> dict:
    return {"category": category, "impact": impact, "urgency": None}


def _agreement_gold(**overrides) -> dict:
    base = {
        "ticket_id": "G-1",
        "created_at": "2026-11-20T08:00:00Z",
        "source": "surveyed",
        "text_title": "t",
        "text_description": "d",
        "text_normalized": "d",
        "category_label": "VPN",
        "label_status": "gold",
        "annotator_ids": ["FX-ANN-A", "FX-ANN-B"],
        "label_a": _labels("VPN"),
        "label_b": _labels("VPN"),
        "resolution": "agreement",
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
        "split_group_id": "G-1",
        "split": "test",
        "pii_review_status": "reviewed",
        "audit_batch_id": "AUD-abc",
    }
    base.update(overrides)
    return base


# ---------- schema theo chính sách ----------


def test_agreement_gold_is_refused_under_policy_a_even_with_audit_batch():
    with pytest.raises(ValidationError, match="chưa được phép"):
        TicketRecord.model_validate(_agreement_gold(), context=ADJUDICATED_ONLY)


def test_agreement_gold_needs_an_accepted_audit_batch_under_policy_b():
    assert TicketRecord.model_validate(_agreement_gold(), context=AUDITED)
    with pytest.raises(ValidationError, match="cần audit_batch_id"):
        TicketRecord.model_validate(_agreement_gold(audit_batch_id=None), context=AUDITED)


def test_policy_context_defaults_to_strict_when_no_context_is_given():
    with pytest.raises(ValidationError, match="chưa được phép"):
        TicketRecord.model_validate(_agreement_gold())


# ---------- lấy mẫu và chấp nhận lô ----------


def _candidate(ticket_id: str, *, writer: str = "W-R01", pii: str = "reviewed") -> dict:
    return {
        "ticket_id": ticket_id,
        "created_at": "2026-11-20T08:00:00Z",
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
        "source": "surveyed",
        "text_title": f"tiêu đề {ticket_id}",
        "text_description": f"mô tả {ticket_id}",
        "text_normalized": f"mô tả {ticket_id}",
        "category_label": "ACC",
        "impact_label": None,
        "urgency_label": None,
        "label_status": "adjudicated",
        "resolution": "agreement",
        "annotator_ids": ["FX-ANN-A", "FX-ANN-B"],
        "label_a": _labels("ACC"),
        "label_b": _labels("ACC"),
        "flags": [],
        "writer_id": writer,
        "pii_review_status": pii,
        "split_group_id": ticket_id,
        "split": "train",
    }


def _pool(n: int = 6) -> list[dict]:
    return [_candidate(f"C-{i:02d}") for i in range(n)]


def test_audit_sample_is_deterministic_and_sized_by_rate():
    records = _pool(8)
    state = gold.audit_state(records, rate=0.25, seed=1)
    assert len(state["sample_ids"]) == 2  # ceil(0,25 × 8)
    assert gold.audit_state(records, rate=0.25, seed=1)["sample_ids"] == state["sample_ids"]
    assert set(state["sample_ids"]) <= set(state["candidate_ids"])


def test_audit_requires_a_rate_in_range():
    with pytest.raises(ValueError):
        gold.audit_state(_pool(3), rate=None, seed=1)
    with pytest.raises(ValueError):
        gold.audit_state(_pool(3), rate=0, seed=1)


def _review(ticket_id: str, decision: str, reviewer: str = "FX-LEAD") -> dict:
    return {"ticket_id": ticket_id, "reviewer_id": reviewer, "decision": decision, "note": ""}


def test_batch_is_accepted_only_when_every_sample_is_confirmed():
    records = _pool(4)
    state = gold.audit_state(records, rate=1.0, seed=1)
    accepted = gold.audit_decision(
        records, state, [_review(t, "confirm") for t in state["sample_ids"]]
    )
    assert accepted["accepted"] and accepted["batch_id"].startswith("AUD-")
    overturned = gold.audit_decision(
        records,
        state,
        [_review(t, "overturn") for t in state["sample_ids"][:1]]
        + [_review(t, "confirm") for t in state["sample_ids"][1:]],
    )
    assert not overturned["accepted"] and overturned["overturned"]
    missing = gold.audit_decision(records, state, [_review(state["sample_ids"][0], "confirm")])
    assert not missing["accepted"] and missing["missing"]


def test_reviewer_who_annotated_or_wrote_the_ticket_is_rejected():
    records = _pool(2)
    state = gold.audit_state(records, rate=1.0, seed=1)
    as_annotator = gold.audit_decision(
        records, state, [_review(t, "confirm", "FX-ANN-A") for t in state["sample_ids"]]
    )
    assert not as_annotator["accepted"] and as_annotator["invalid"]
    records[0]["writer_id"] = "W-LEAD"
    as_writer = gold.audit_decision(
        records, state, [_review(t, "confirm", "W-LEAD") for t in state["sample_ids"]]
    )
    assert not as_writer["accepted"]


def test_changed_candidate_set_makes_the_batch_stale():
    records = _pool(3)
    state = gold.audit_state(records, rate=1.0, seed=1)
    records.append(_candidate("C-NEW"))  # thêm ca mới sau khi lấy mẫu
    decision = gold.audit_decision(
        records, state, [_review(t, "confirm") for t in state["sample_ids"]]
    )
    assert decision["stale"] and not decision["accepted"]


# ---------- gán gold ----------


def test_policy_a_promotes_only_adjudicated_resolution():
    records = [
        _candidate("A-1"),
        dict(
            _candidate("A-2"),
            resolution="adjudicated",
            label_b=_labels("ACC", "High"),
            label_a=_labels("ACC"),
            adjudication_reason="FIXTURE: phân xử theo mục 3",
        ),
    ]
    result = gold.promote_gold(records, policy="adjudicated_only", audit=None)
    assert result["promoted_ids"] == ["A-2"]
    assert {s["ticket_id"] for s in result["skipped"]} == {"A-1"}
    assert "adjudicated_only" in result["skipped"][0]["reason"]


def test_policy_b_promotes_agreement_only_with_an_accepted_batch():
    records = _pool(2)
    state = gold.audit_state(records, rate=1.0, seed=1)
    no_audit = gold.promote_gold(records, policy="agreement_audited", audit=None)
    assert no_audit["promoted"] == 0
    assert all("chưa được chấp nhận" in s["reason"] for s in no_audit["skipped"])
    decision = gold.audit_decision(
        records, state, [_review(t, "confirm") for t in state["sample_ids"]]
    )
    result = gold.promote_gold(records, policy="agreement_audited", audit=decision)
    assert result["promoted"] == 2 and result["promoted_agreement"] == 2
    assert all(
        r["label_status"] == "gold" and r["audit_batch_id"] == decision["batch_id"]
        for r in result["records"]
    )


def test_unreviewed_pii_blocks_promotion_under_both_policies():
    records = [_candidate("P-1", pii="flagged")]
    result = gold.promote_gold(records, policy="adjudicated_only", audit=None)
    assert result["promoted"] == 0 and result["skipped"][0]["reason"] == "chưa rà soát PII"


def test_promotion_requires_an_explicit_policy():
    with pytest.raises(ValueError, match="gold_policy chưa được nhóm chọn"):
        gold.promote_gold(_pool(1), policy=None, audit=None)


def test_pii_review_applies_decisions_and_queue_skips_reviewed_records():
    records = [_candidate("R-1", pii="pending"), _candidate("R-2", pii="reviewed")]
    assert [row["ticket_id"] for row in gold.pii_queue_rows(records)] == ["R-1"]
    updated = gold.apply_pii_review(records, {"R-1": "reviewed"})
    assert (
        updated[0]["pii_review_status"] == "reviewed"
        and records[0]["pii_review_status"] == "pending"
    )


# ---------- thống kê tỷ lệ theo split và cổng ----------


def test_gate_reports_resolution_share_by_split():
    records = [
        dict(_candidate("S-1"), split="train"),
        dict(_candidate("S-2"), split="train"),
        dict(
            _candidate("S-3"),
            split="train",
            resolution="adjudicated",
            label_a=_labels("ACC"),
            label_b=_labels("ACC", "High"),
        ),
    ]
    assignment = {r["ticket_id"]: "train" for r in records}
    gate_out = quality.run_gate(
        records,
        assignment,
        quality.GateConfig(),
        card_focus={},
        fingerprint_again=None,
        kappa_report=None,
    )
    row = gate_out["stats"]["by_split_resolution"]["train"]
    assert (row["agreement"], row["adjudicated"]) == (2, 1)
    assert row["share_agreement"] == pytest.approx(0.6667, abs=1e-4)


def test_policy_b_gate_states_blocked_without_rate_and_fails_on_overturn():
    no_rate = quality.run_gate(
        [],
        {},
        quality.GateConfig(gold_policy="agreement_audited"),
        card_focus={},
        fingerprint_again=None,
        kappa_report=None,
    )
    assert {c["id"]: c["status"] for c in no_rate["checks"]}["agreement_audit"] == "BLOCKED"
    overturned = {"accepted": False, "overturned": ["X"], "stale": False, "sampled": 1}
    failed = quality.run_gate(
        [],
        {},
        quality.GateConfig(gold_policy="agreement_audited", agreement_audit_rate=0.2),
        card_focus={},
        fingerprint_again=None,
        kappa_report=None,
        audit=overturned,
    )
    assert {c["id"]: c["status"] for c in failed["checks"]}["agreement_audit"] == "FAIL"


def test_policy_a_gate_marks_agreement_audit_not_applicable():
    out = quality.run_gate(
        [],
        {},
        quality.GateConfig(gold_policy="adjudicated_only"),
        card_focus={},
        fingerprint_again=None,
        kappa_report=None,
    )
    assert {c["id"]: c["status"] for c in out["checks"]}["agreement_audit"] == "PASS"


# ---------- luồng tích hợp trên fixture ----------


def _config(tmp_path: Path, policy: str, rate: float = 1.0) -> Path:
    cfg = tmp_path / f"pipeline_{policy}.toml"
    cfg.write_text(
        "[paths]\n"
        "work_dir = 'out'\n"
        f"translations_checked = '{FIXTURE_DIR / 'fixture_translations_checked.csv'}'\n"
        f"writer_submissions = '{FIXTURE_DIR / 'fixture_writer_submissions.csv'}'\n"
        f"scenario_cards = '{FIXTURE_DIR / 'fixture_scenario_cards.csv'}'\n"
        "[params]\n"
        "split_seed = 7\n"
        "[gates]\n"
        f"gold_policy = '{policy}'\n"
        f"agreement_audit_rate = {rate}\n",
        encoding="utf-8",
    )
    return cfg


def _prepare_labels(cfg: Path, tmp_path: Path) -> Path:
    """Chạy đến bước gộp nhãn và rà PII (tất cả ca đã gộp nhãn đều đã rà)."""
    pipeline.run(pipeline.load_config(cfg), at=AT)
    processed = tmp_path / "out" / "processed"
    assert (
        cli.main(
            [
                "merge-labels",
                "--records",
                str(processed / "curated.jsonl"),
                "--a",
                str(FIXTURE_DIR / "fixture_annotations_a.csv"),
                "--b",
                str(FIXTURE_DIR / "fixture_annotations_b.csv"),
                "--adjudication",
                str(FIXTURE_DIR / "fixture_adjudication.csv"),
                "--out-dir",
                str(processed / "labels"),
            ]
        )
        == 0
    )
    adjudicated = read_jsonl(processed / "labels" / "adjudicated.jsonl")
    write_csv(
        [
            {
                "ticket_id": r["ticket_id"],
                "reviewer_id": "FX-LEAD",
                "decision": "reviewed",
                "note": "",
            }
            for r in adjudicated
        ],
        processed / "labels" / "pii_review.csv",
        ["ticket_id", "reviewer_id", "decision", "note"],
    )
    return processed


def test_policy_b_end_to_end_promotes_agreement_after_accepted_audit(tmp_path):
    cfg = _config(tmp_path, "agreement_audited")
    processed = _prepare_labels(cfg, tmp_path)
    assert cli.main(["audit-agreement", "--config", str(cfg)]) == 0
    sample = (processed / "labels" / "audit_queue.csv").read_text(encoding="utf-8")
    assert "SV-00001" in sample and "SV-00008" in sample
    review = processed / "labels" / "audit_review.csv"
    write_csv(
        [_review("SV-00001", "confirm"), _review("SV-00008", "confirm")],
        review,
        ["ticket_id", "reviewer_id", "decision", "note"],
    )
    assert cli.main(["promote-gold", "--config", str(cfg), "--audit-review", str(review)]) == 0
    gold_rows = [
        r
        for r in read_jsonl(processed / "labels" / "gold_stage.jsonl")
        if r["label_status"] == "gold"
    ]
    assert {r["ticket_id"] for r in gold_rows} == {"SV-00001", "SV-00002", "SV-00008"}
    for row in gold_rows:
        TicketRecord.model_validate(row, context=AUDITED)
    agreement = [r for r in gold_rows if r["resolution"] == "agreement"]
    assert len(agreement) == 2 and all(r["audit_batch_id"].startswith("AUD-") for r in agreement)


def test_policy_b_refuses_promotion_when_the_reviewer_is_an_annotator(tmp_path):
    cfg = _config(tmp_path, "agreement_audited")
    processed = _prepare_labels(cfg, tmp_path)
    assert cli.main(["audit-agreement", "--config", str(cfg)]) == 0
    review = processed / "labels" / "audit_review.csv"
    write_csv(
        [_review("SV-00001", "confirm", "FX-ANN-A"), _review("SV-00008", "confirm", "FX-ANN-A")],
        review,
        ["ticket_id", "reviewer_id", "decision", "note"],
    )
    assert cli.main(["promote-gold", "--config", str(cfg), "--audit-review", str(review)]) == 0
    gold_ids = {
        r["ticket_id"]
        for r in read_jsonl(processed / "labels" / "gold_stage.jsonl")
        if r["label_status"] == "gold"
    }
    assert "SV-00001" not in gold_ids and "SV-00008" not in gold_ids
    assert "SV-00002" in gold_ids  # ca adjudicated vẫn được gán gold


def test_policy_a_end_to_end_promotes_only_adjudicated_cases(tmp_path):
    cfg = _config(tmp_path, "adjudicated_only")
    processed = _prepare_labels(cfg, tmp_path)
    assert cli.main(["promote-gold", "--config", str(cfg)]) == 0
    rows = read_jsonl(processed / "labels" / "gold_stage.jsonl")
    gold_ids = {r["ticket_id"] for r in rows if r["label_status"] == "gold"}
    assert gold_ids == {"SV-00002"}
    report = (processed / "labels" / "promotion_report.json").read_text(encoding="utf-8")
    assert "adjudicated_only" in report


def test_audit_refuses_to_run_under_policy_a(tmp_path):
    cfg = _config(tmp_path, "adjudicated_only")
    _prepare_labels(cfg, tmp_path)
    assert cli.main(["audit-agreement", "--config", str(cfg)]) == 2


def test_unknown_policy_is_rejected_at_load_time(tmp_path):
    cfg = _config(tmp_path, "bogus")
    with pytest.raises(ValueError, match="gold_policy phải là"):
        pipeline.load_config(cfg)
