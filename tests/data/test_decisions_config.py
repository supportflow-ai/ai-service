from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from training.data_pipeline import pipeline, trainer_export

CONFIG = Path(__file__).resolve().parents[2] / "training/data_pipeline/configs/decisions.toml"
CONSENT = Path(__file__).resolve().parents[2] / "docs/data/consent_form.md"


def test_decisions_config_loads_with_the_decided_gates():
    config = pipeline.load_config(CONFIG)
    assert config.gate.gold_policy == "agreement_audited"
    assert config.gate.writer_share_max == 0.55
    assert config.gate.agreement_audit_rate == 0.20
    assert config.gate.kappa_min == {"category": 0.75, "impact": 0.65, "urgency": 0.65}
    # Chưa có quyết định thì không được đặt: cổng ghi WARN ở đúng chỗ đó.
    assert config.gate.calibration_quota is None


def test_decisions_config_governance_is_complete_for_export():
    governance = trainer_export.load_governance(CONFIG)
    assert governance["owner"] == "Huong"
    missing = [f for f in trainer_export.GOVERNANCE_FIELDS if not governance.get(f)]
    assert missing == []  # đủ trường; export vẫn cần v1 đã đóng băng


def test_export_still_refuses_when_owner_is_blank(tmp_path):
    governance = trainer_export.load_governance(CONFIG)
    governance["owner"] = ""
    with pytest.raises(RuntimeError, match="owner"):
        trainer_export.export_for_trainer(tmp_path / "v1", tmp_path / "out", governance)


def test_decisions_config_keeps_the_identity_caveat_visible():
    data = tomllib.loads(CONFIG.read_text(encoding="utf-8"))
    note = data["decisions"]["identity_note"]
    assert "cùng một người" in note
    assert "không chứng minh độc lập" in note
    assert "tính nhất quán nội bộ" in note
    assert data["decisions"]["review_requirement"].startswith("Rà soát độc lập")


def test_source_label_is_not_surveyed_for_single_author_data():
    data = tomllib.loads(CONFIG.read_text(encoding="utf-8"))
    assert "Không phải khảo sát nhiều người" in data["governance"]["source"]
    assert "single_author_pilot" in data["decisions"]["D15_source_label"]
    assert "CONSENT-2026-01-SA" in data["decisions"]["D15_source_label"]


def test_consent_form_has_two_codes_with_their_own_scope_and_no_signature():
    text = CONSENT.read_text(encoding="utf-8")
    assert "CONSENT-2026-01" in text and "CONSENT-2026-01-SA" in text
    assert "`surveyed`" in text and "`single_author_pilot`" in text
    assert "chỉ được dùng cho tập `train`" in text
    assert "Chữ ký: ____" in text
    assert text.count("Chữ ký: ____") == 2  # hai dòng chữ ký, cả hai để trống
    assert "Trạng thái: chưa có chữ ký nào" in text
    assert "BẢN NHÁP" not in text
