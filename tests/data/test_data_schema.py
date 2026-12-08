import copy
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from training.data_pipeline.schema import (
    CATEGORY_CODES,
    TicketRecord,
    disagreed_axes,
    review_warnings,
)

CONTRACT = Path(__file__).resolve().parents[2] / "contracts/ai/v1/openapi.yaml"

SIGNALS = {
    "affected_scope": "individual",
    "service_blocked": "yes",
    "workaround": "no",
    "deadline": "none",
    "sensitive_security": False,
    "infra_domain": "endpoint",
}
PROVENANCE = {
    "license": "internal-scenario-card",
    "consent": "written-consent",
    "source_revision": "cards-2026-11-20",
    "checksum": "a" * 64,
}
GUIDE_VERSIONS = {
    "category": "CAT-2026-01",
    "impact": "SEV-2026-01",
    "urgency": "SEV-2026-01",
}


def _record(**overrides):
    base = {
        "ticket_id": "T-0001",
        "created_at": "2026-11-20T08:00:00Z",
        "source": "surveyed",
        "text_title": "Không vào được VPN",
        "text_description": "Từ nhà không kết nối được VPN công ty",
        "text_normalized": "không vào được vpn từ nhà không kết nối được vpn công ty",
        "category_label": "VPN",
        "signals": SIGNALS,
        "label_status": "draft",
        "guideline_version": "CAT-2026-01",
        "provenance": PROVENANCE,
        "split_group_id": "G-VPN-07",
        "split": "train",
    }
    base.update(overrides)
    return base


def _labels(**overrides):
    base = {"category": "VPN", "impact": None, "urgency": None}
    base.update(overrides)
    return base


def _gold(**overrides):
    """Gold hợp lệ: hai nhãn khác nhau ở trục category, có phân xử và lý do."""
    base = {
        "split": "test",
        "label_status": "gold",
        "annotator_ids": ["a1", "a2"],
        "label_a": _labels(),
        "label_b": _labels(category="ACC"),
        "resolution": "adjudicated",
        "adjudication_reason": "Lỗi đăng nhập VPN theo mục 4.2 của hướng dẫn",
        "guideline_versions": GUIDE_VERSIONS,
        "pii_review_status": "reviewed",
    }
    base.update(overrides)
    return _record(**base)


def _synthetic(**overrides):
    base = {"source": "synthetic", "parent_id": "T-0001"}
    base.update(overrides)
    return _record(**base)


def _translated(**overrides):
    base = {
        "source": "public_translated",
        "text_original": "Cannot connect to VPN",
        "bilingual_link_id": "BL-0001",
        "source_language": "en",
    }
    base.update(overrides)
    return _record(**base)


def test_draft_record_is_valid_without_labels():
    record = TicketRecord.model_validate(_record())
    assert record.category_label == "VPN" and record.label_a is None


def test_gold_record_is_valid_when_adjudicated_with_reason():
    assert TicketRecord.model_validate(_gold()).resolution == "adjudicated"


def test_nullable_labels_accept_none():
    record = TicketRecord.model_validate(
        _record(
            category_label=None,
            impact_label=None,
            urgency_label=None,
            tier_label=None,
            signals=None,
            requester_category=None,
            agent_final_category=None,
            text_segmented=None,
        )
    )
    assert record.impact_label is None and record.signals is None


@pytest.mark.parametrize(
    "field",
    [
        "ticket_id",
        "created_at",
        "source",
        "text_title",
        "text_description",
        "text_normalized",
        "label_status",
        "guideline_version",
        "provenance",
        "split_group_id",
        "split",
    ],
)
def test_required_core_field_is_enforced(field):
    payload = _record()
    del payload[field]
    with pytest.raises(ValidationError):
        TicketRecord.model_validate(payload)


@pytest.mark.parametrize("value", ["INFRA", "acc", "", "P1"])
def test_category_rejects_values_outside_taxonomy(value):
    with pytest.raises(ValidationError):
        TicketRecord.model_validate(_record(category_label=value))


def test_category_codes_match_backend_contract():
    spec = json.loads(CONTRACT.read_text(encoding="utf-8"))
    suggestion_category = spec["components"]["schemas"]["ClassificationResponse"]["properties"][
        "suggestions"
    ]["items"]["oneOf"][0]["properties"]["value"]
    assert list(CATEGORY_CODES) == suggestion_category["enum"]


@pytest.mark.parametrize("value", ["Unknown", "P1", "high", "Critical"])
def test_impact_and_urgency_reject_values_outside_enum(value):
    with pytest.raises(ValidationError):
        TicketRecord.model_validate(_record(impact_label=value))
    with pytest.raises(ValidationError):
        TicketRecord.model_validate(_record(urgency_label=value))


def test_impact_and_urgency_accept_low_medium_high():
    for value in ("Low", "Medium", "High"):
        record = TicketRecord.model_validate(_record(impact_label=value, urgency_label=value))
        assert record.impact_label == value


@pytest.mark.parametrize(
    "extra",
    [{"priority": "P1"}, {"assignee": "a1"}, {"team": "NET-L1"}, {"disagreement": False}],
)
def test_priority_assignment_team_and_removed_disagreement_flag_are_rejected(extra):
    payload = _gold()
    payload.update(extra)
    with pytest.raises(ValidationError):
        TicketRecord.model_validate(payload)


def test_signals_require_all_six_keys_and_known_values():
    for key in SIGNALS:
        signals = copy.deepcopy(SIGNALS)
        del signals[key]
        with pytest.raises(ValidationError):
            TicketRecord.model_validate(_record(signals=signals))
    with pytest.raises(ValidationError):
        TicketRecord.model_validate(_record(signals={**SIGNALS, "deadline": "tomorrow"}))
    with pytest.raises(ValidationError):
        TicketRecord.model_validate(_record(signals={**SIGNALS, "infra_domain": "cloud"}))


def test_sensitive_security_must_be_real_boolean():
    with pytest.raises(ValidationError):
        TicketRecord.model_validate(_record(signals={**SIGNALS, "sensitive_security": "true"}))


@pytest.mark.parametrize(
    "created_at", ["2026-11-20T08:00:00", "2026-11-20T15:00:00+07:00"], ids=["naive", "not-utc"]
)
def test_created_at_must_be_utc(created_at):
    with pytest.raises(ValidationError):
        TicketRecord.model_validate(_record(created_at=created_at))


@pytest.mark.parametrize("source", ["scraped", "public", "gold"])
def test_source_enum_is_closed(source):
    with pytest.raises(ValidationError):
        TicketRecord.model_validate(_record(source=source))


def test_provenance_requires_license_consent_revision_and_sha256_checksum():
    for key in PROVENANCE:
        provenance = {k: v for k, v in PROVENANCE.items() if k != key}
        with pytest.raises(ValidationError):
            TicketRecord.model_validate(_record(provenance=provenance))
    with pytest.raises(ValidationError):
        TicketRecord.model_validate(_record(provenance={**PROVENANCE, "checksum": "abc"}))


@pytest.mark.parametrize("split", ["validation", "calibration", "test", "challenge"])
def test_synthetic_and_translated_data_stay_in_train(split):
    with pytest.raises(ValidationError, match="chỉ được ở split train"):
        TicketRecord.model_validate(_synthetic(split=split))
    with pytest.raises(ValidationError, match="chỉ được ở split train"):
        TicketRecord.model_validate(_translated(split=split))


def test_synthetic_needs_parent_and_translated_needs_original_and_link():
    assert TicketRecord.model_validate(_synthetic()).parent_id == "T-0001"
    with pytest.raises(ValidationError, match="synthetic cần parent_id"):
        TicketRecord.model_validate(_record(source="synthetic"))
    assert TicketRecord.model_validate(_translated()).bilingual_link_id == "BL-0001"
    with pytest.raises(ValidationError, match="public_translated cần"):
        TicketRecord.model_validate(_translated(text_original=None))


@pytest.mark.parametrize("split", ["validation", "calibration", "test", "challenge"])
@pytest.mark.parametrize("status", ["draft", "adjudicated"])
def test_evaluation_split_accepts_only_gold(split, status):
    with pytest.raises(ValidationError, match="split đánh giá chỉ nhận label_status=gold"):
        TicketRecord.model_validate(_record(split=split, label_status=status))


def test_gold_is_valid_in_evaluation_split():
    assert TicketRecord.model_validate(_gold(split="challenge")).split == "challenge"


def test_draft_cannot_carry_resolution():
    with pytest.raises(ValidationError, match="draft không được có resolution"):
        TicketRecord.model_validate(_record(resolution="agreement"))


@pytest.mark.parametrize("annotators", [[], ["a1"], ["a1", "a1"]])
def test_adjudicated_and_gold_need_two_distinct_annotators(annotators):
    with pytest.raises(ValidationError, match="ít nhất 2 annotator_ids"):
        TicketRecord.model_validate(_gold(annotator_ids=annotators))


def test_gold_needs_category_and_reviewed_pii():
    with pytest.raises(ValidationError, match="gold cần category_label"):
        TicketRecord.model_validate(_gold(category_label=None))
    with pytest.raises(ValidationError, match="gold cần pii_review_status=reviewed"):
        TicketRecord.model_validate(_gold(pii_review_status="pending"))


def test_adjudicated_and_gold_need_both_annotator_labels():
    with pytest.raises(ValidationError, match="cần label_a và label_b"):
        TicketRecord.model_validate(
            _record(label_status="adjudicated", annotator_ids=["a1", "a2"], resolution="agreement")
        )
    with pytest.raises(ValidationError, match="cần label_a và label_b"):
        TicketRecord.model_validate(_gold(label_b=None))


def test_final_label_must_match_axis_both_annotators_agreed_on():
    with pytest.raises(ValidationError, match="trục impact khác nhãn"):
        TicketRecord.model_validate(
            _record(
                label_status="adjudicated",
                split="train",
                annotator_ids=["a1", "a2"],
                resolution="agreement",
                label_a=_labels(impact="High"),
                label_b=_labels(impact="High"),
                impact_label=None,
            )
        )
    assert TicketRecord.model_validate(
        _record(
            label_status="adjudicated",
            split="train",
            annotator_ids=["a1", "a2"],
            resolution="agreement",
            label_a=_labels(impact="High"),
            label_b=_labels(impact="High"),
            impact_label="High",
        )
    )


def test_resolution_agreement_is_rejected_when_annotators_disagree():
    with pytest.raises(ValidationError, match="resolution=agreement nhưng bất đồng"):
        TicketRecord.model_validate(
            _gold(
                resolution="agreement",
                adjudication_reason=None,
                split="train",
                label_status="adjudicated",
            )
        )


def test_resolution_adjudicated_needs_an_actual_disagreement():
    with pytest.raises(ValidationError, match="resolution=adjudicated cần có bất đồng"):
        TicketRecord.model_validate(
            _gold(
                label_b=_labels(),
                adjudication_reason="không có bất đồng",
                split="train",
                label_status="adjudicated",
            )
        )


def test_disagreement_requires_adjudication_reason():
    with pytest.raises(ValidationError, match="bất đồng ở trục category cần adjudication_reason"):
        TicketRecord.model_validate(_gold(adjudication_reason=None))


def test_gold_agreement_is_blocked_until_group_decides():
    with pytest.raises(ValidationError, match="gold chưa được phép với resolution=agreement"):
        TicketRecord.model_validate(
            _gold(label_b=_labels(), resolution="agreement", adjudication_reason=None)
        )


def test_disagreed_axes_reports_each_axis_that_differs():
    assert disagreed_axes(TicketRecord.model_validate(_gold())) == ("category",)


def test_guideline_versions_must_match_core_and_prefixes():
    with pytest.raises(ValidationError, match="guideline_versions.category phải khớp"):
        TicketRecord.model_validate(
            _gold(guideline_versions={**GUIDE_VERSIONS, "category": "CAT-2026-02"})
        )
    for versions in (
        {**GUIDE_VERSIONS, "impact": "CAT-2026-01"},
        {**GUIDE_VERSIONS, "urgency": "SEV-26-01"},
    ):
        with pytest.raises(ValidationError):
            TicketRecord.model_validate(_gold(guideline_versions=versions))


def test_gold_requires_guideline_versions():
    payload = _gold()
    del payload["guideline_versions"]
    with pytest.raises(ValidationError, match="gold cần guideline_versions theo trục"):
        TicketRecord.model_validate(payload)


@pytest.mark.parametrize("writer", ["W-FX01", "W-ABC123"])
def test_writer_id_accepts_only_pseudonym_pattern(writer):
    assert (
        TicketRecord.model_validate(_record(writer_id=writer, card_id="FX-VPN-01")).writer_id
        == writer
    )


@pytest.mark.parametrize("writer", ["ana@example.com", "W-X", "Nguyen Van A", "w-fx01"])
def test_writer_id_rejects_identity_like_values(writer):
    with pytest.raises(ValidationError):
        TicketRecord.model_validate(_record(writer_id=writer))


def test_annotator_writer_conflict_must_be_listed_among_annotators():
    assert TicketRecord.model_validate(
        _gold(annotator_writer_conflict=["a1"])
    ).annotator_writer_conflict == ["a1"]
    with pytest.raises(ValidationError, match="tập con của annotator_ids"):
        TicketRecord.model_validate(_gold(annotator_writer_conflict=["W-ZZ"]))


@pytest.mark.parametrize("flag", ["needs-context", "skip"])
def test_gold_rejects_ambiguous_or_skipped_flags(flag):
    with pytest.raises(ValidationError, match="không được mang cờ"):
        TicketRecord.model_validate(_gold(flags=[flag]))


def test_multi_intent_flag_is_allowed_in_gold():
    assert TicketRecord.model_validate(_gold(flags=["multi-intent"])).flags


def test_review_warnings_flag_sensitive_and_server_cases_without_rejecting():
    sensitive = TicketRecord.model_validate(
        _record(category_label="ACC", signals={**SIGNALS, "sensitive_security": True})
    )
    assert any("sensitive_security" in w for w in review_warnings(sensitive))

    server_on_network = TicketRecord.model_validate(
        _record(category_label="NET", signals={**SIGNALS, "infra_domain": "server"})
    )
    assert any("infra_domain=server" in w for w in review_warnings(server_on_network))

    server_as_other = TicketRecord.model_validate(
        _record(category_label="OTHER", signals={**SIGNALS, "infra_domain": "server"})
    )
    assert review_warnings(server_as_other) == ()

    sec = TicketRecord.model_validate(
        _record(category_label="SEC", signals={**SIGNALS, "sensitive_security": True})
    )
    assert review_warnings(sec) == ()
