from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from training.data_pipeline import eval_export, labeling, sources, trainer_export
from training.data_pipeline.quality import _single_author_check
from training.data_pipeline.schema import TRAIN_ONLY_SOURCE_VALUES, TicketRecord
from training.data_pipeline.split import assign_splits, default_quotas

CARDS = Path(__file__).resolve().parents[2] / "training/data_pipeline/templates/scenario_cards.csv"
GOVERNANCE = {
    "source": "Phiếu tự viết, một người",
    "licenseOrApproval": "Internal-SupportFlow-VN-v1",
    "owner": "Huong",
    "access": "ai-service-offline-training-and-eval-only",
    "retention": "180 ngày",
    "deidentification": "pii-heuristic-v1",
}


def _writer_row(**overrides) -> dict:
    row = {
        "writer_id": "W-01",
        "card_id": "ACC-01",
        "title": "Không đăng nhập được",
        "description": "Sáng nay nhập sai mật khẩu nhiều lần nên bị khóa tài khoản",
        "consent_form": "CONSENT-2026-01",
        "consent_confirmed": "yes",
        "contains_personal_info": "no",
        "source_kind": "surveyed",
    }
    row.update(overrides)
    return row


def _write_writers(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=sources.WRITER_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


# ---- 1. Cặp source_kind / consent_form ở importer --------------------------------------------


@pytest.mark.parametrize(
    ("kind", "form", "expected"),
    [
        ("surveyed", "CONSENT-2026-01", "surveyed"),
        ("single_author_pilot", "CONSENT-2026-01-SA", "single_author_pilot"),
    ],
)
def test_matching_pairs_are_accepted_and_keep_their_source(tmp_path, kind, form, expected):
    path = tmp_path / "w.csv"
    _write_writers(path, [_writer_row(source_kind=kind, consent_form=form)])

    records, rejected = sources.import_writer_submissions(path, CARDS, "2026-11-28T00:00:00Z")

    assert rejected == []
    assert [r["source"] for r in records] == [expected]


@pytest.mark.parametrize(
    ("kind", "form", "reason"),
    [
        ("surveyed", "CONSENT-2026-01-SA", "không khớp"),
        ("single_author_pilot", "CONSENT-2026-01", "không khớp"),
        ("surveyed", "CONSENT-v1", "không khớp"),
        ("public_translated", "CONSENT-2026-01", "không hợp lệ"),
        ("", "CONSENT-2026-01", "không hợp lệ"),
    ],
)
def test_mismatched_or_unknown_pairs_are_rejected(tmp_path, kind, form, reason):
    path = tmp_path / "w.csv"
    _write_writers(path, [_writer_row(source_kind=kind, consent_form=form)])

    records, rejected = sources.import_writer_submissions(path, CARDS, "2026-11-28T00:00:00Z")

    assert records == []
    assert len(rejected) == 1
    assert reason in rejected[0]["reason"]


def test_source_kind_is_a_required_column():
    assert "source_kind" in sources.WRITER_COLUMNS


# ---- 2. Schema: single_author_pilot chỉ ở train -----------------------------------------------


def _ticket(**overrides) -> dict:
    base = {
        "ticket_id": "SV-00001",
        "created_at": "2026-11-28T08:00:00Z",
        "source": "single_author_pilot",
        "text_title": "Không vào được VPN",
        "text_description": "Từ nhà không kết nối được VPN công ty",
        "text_normalized": "không vào được vpn từ nhà không kết nối được vpn công ty",
        "category_label": "VPN",
        "signals": {
            "affected_scope": "individual",
            "service_blocked": "yes",
            "workaround": "no",
            "deadline": "none",
            "sensitive_security": False,
            "infra_domain": "endpoint",
        },
        "label_status": "draft",
        "guideline_version": "CAT-2026-01",
        "provenance": {
            "license": "pilot",
            "consent": "CONSENT-2026-01-SA",
            "source_revision": "cards-2026-11-28",
            "checksum": "a" * 64,
        },
        "split_group_id": "ACC-01",
        "split": "train",
    }
    base.update(overrides)
    return base


@pytest.mark.parametrize("split", ["validation", "calibration", "test", "challenge"])
def test_schema_refuses_single_author_outside_train(split):
    with pytest.raises(ValidationError, match="single_author_pilot chỉ được ở split train"):
        TicketRecord.model_validate(_ticket(split=split))


def test_schema_accepts_single_author_in_train():
    record = TicketRecord.model_validate(_ticket(split="train"))
    assert record.source.value == "single_author_pilot"


def test_train_only_set_contains_all_three_sources():
    expected = {"synthetic", "public_translated", "single_author_pilot"}
    assert expected == TRAIN_ONLY_SOURCE_VALUES


def test_single_author_rows_can_be_annotated():
    assert "single_author_pilot" in labeling.ANNOTATABLE_SOURCES


# ---- 3. Phân tập: không bao giờ vào đánh giá --------------------------------------------------


def test_single_author_rows_are_never_assigned_to_evaluation():
    records = [
        {
            "ticket_id": f"SV-{i}",
            "split_group_id": "G-ACC-01",
            "source": "single_author_pilot",
            "label_status": "gold",
            "category_label": "ACC",
            "card_id": "ACC-01",
        }
        for i in (1, 2, 3)
    ]
    result = assign_splits(
        records, seed=1, card_focus={"ACC-01": "có dấu"}, quotas=default_quotas()
    )
    assert set(result["assignment"].values()) == {"train"}


def test_surveyed_rows_in_the_same_setup_still_reach_evaluation():
    records = [
        {
            "ticket_id": f"SV-{i}",
            "split_group_id": "G-ACC-02",
            "source": "surveyed",
            "label_status": "gold",
            "category_label": "ACC",
            "card_id": "ACC-02",
        }
        for i in (4, 5, 6)
    ]
    result = assign_splits(
        records, seed=1, card_focus={"ACC-02": "có dấu"}, quotas=default_quotas()
    )
    assert set(result["assignment"].values()) <= {"validation", "test", "challenge"}


# ---- 4. Kiểm tra 6b của cổng ------------------------------------------------------------------


def test_check_6b_passes_for_train_and_fails_outside_train():
    row = {"ticket_id": "A", "source": "single_author_pilot", "split": "train"}
    ok = _single_author_check([row])
    assert ok["id"] == "single_author_isolation"
    assert ok["status"] == "PASS"

    bad = _single_author_check(
        [{"ticket_id": "B", "source": "single_author_pilot", "split": "validation"}]
    )
    assert bad["status"] == "FAIL"
    assert "1 vi phạm" in bad["detail"]


def test_check_6b_is_blocked_without_assignment():
    assert _single_author_check([])["status"] == "BLOCKED"


def test_check_6b_ignores_other_sources_in_evaluation():
    check = _single_author_check(
        [{"ticket_id": "S", "source": "surveyed", "split": "validation"}]
    )
    assert check["status"] == "PASS"


# ---- 5. Xuất: eval_export và trainer_export ----------------------------------------------------


def _write_v1(out: Path, rows: list[dict]) -> None:
    out.mkdir(parents=True)
    files = {}
    for split in sorted({r["split"] for r in rows}):
        part = [r for r in rows if r["split"] == split]
        data = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in part).encode("utf-8")
        (out / f"{split}.jsonl").write_bytes(data)
        files[f"{split}.jsonl"] = {"sha256": hashlib.sha256(data).hexdigest(), "rows": len(part)}
    manifest = {
        "data_version": "v1",
        "guideline_version": {"category": "CAT-2026-01", "impact": "SEV-2026-01"},
        "files": files,
    }
    (out / "MANIFEST.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")


def _flat_row(split: str, source: str, ticket: str = "FX-001") -> dict:
    return {
        "ticket_id": ticket,
        "split": split,
        "source": source,
        "category_label": "ACC",
        "impact_label": "High",
        "urgency_label": None,
        "split_group_id": "G-1",
        "text_title": "FIXTURE tiêu đề",
        "text_description": "FIXTURE mô tả",
    }


def test_eval_export_refuses_single_author_in_validation(tmp_path):
    v1 = tmp_path / "v1"
    _write_v1(v1, [_flat_row("validation", "single_author_pilot")])
    with pytest.raises(RuntimeError, match="chỉ được ở train"):
        eval_export.export_for_runner(v1, tmp_path / "eval", ("validation",))


def test_trainer_export_refuses_single_author_outside_train(tmp_path):
    v1 = tmp_path / "v1"
    _write_v1(v1, [_flat_row("validation", "single_author_pilot")])
    with pytest.raises(RuntimeError, match="chỉ ở train"):
        trainer_export.export_for_trainer(v1, tmp_path / "trainer", GOVERNANCE)


def test_trainer_export_accepts_single_author_in_train(tmp_path):
    v1 = tmp_path / "v1"
    _write_v1(v1, [_flat_row("train", "single_author_pilot")])
    manifest = trainer_export.export_for_trainer(v1, tmp_path / "trainer", GOVERNANCE)
    assert manifest["files"]["train.jsonl"]["samples"] == 1
