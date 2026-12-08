from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from training.classifier import train
from training.data_pipeline import trainer_export

GOVERNANCE = {
    "source": "tasksource (CC BY 4.0) và thẻ kịch bản có consent",
    "licenseOrApproval": "CC BY 4.0; chờ duyệt nhóm",
    "owner": "Nhóm dữ liệu",
    "access": "Nhóm dự án",
    "retention": "Đến hết đề tài",
    "deidentification": "Mã bí danh, rà PII",
}


def _rows() -> list[dict]:
    spec = [
        ("train", "ACC", "G-ACC-1"),
        ("train", "ACC", "G-ACC-2"),
        ("train", "VPN", "G-VPN-1"),
        ("train", "VPN", "G-VPN-2"),
        ("validation", "ACC", "G-ACC-3"),
        ("validation", "VPN", "G-VPN-3"),
    ]
    return [
        {
            "ticket_id": f"FX-{i:03d}",
            "split": split,
            "source": "public_translated" if split == "train" else "surveyed",
            "category_label": category,
            "impact_label": "High",
            "urgency_label": None,  # schema v1 cho phép null, trainer cũng vậy
            "split_group_id": group,
            "text_title": f"Tiêu đề {i}",
            "text_description": f"Mô tả {i}",
        }
        for i, (split, category, group) in enumerate(spec, 1)
    ]


def _write_v1(out: Path, rows: list[dict]) -> None:
    """Giả lập đầu ra `freeze`: JSONL theo tập và MANIFEST có SHA-256."""
    out.mkdir(parents=True)
    files = {}
    for split in sorted({r["split"] for r in rows}):
        part = [r for r in rows if r["split"] == split]
        data = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in part).encode("utf-8")
        (out / f"{split}.jsonl").write_bytes(data)
        files[f"{split}.jsonl"] = {"sha256": hashlib.sha256(data).hexdigest(), "rows": len(part)}
    manifest = {
        "data_version": "v1",
        "guideline_version": {
            "category": "CAT-2026-01",
            "impact": "SEV-2026-01",
            "urgency": "SEV-2026-01",
        },
        "files": files,
    }
    text = json.dumps(manifest, ensure_ascii=False, indent=2)
    (out / "MANIFEST.json").write_text(text, encoding="utf-8")


def test_exported_v1_is_accepted_by_trainer_loader(tmp_path):
    v1, out = tmp_path / "v1", tmp_path / "trainer"
    _write_v1(v1, _rows())

    manifest = trainer_export.export_for_trainer(v1, out, GOVERNANCE)

    loaded, _ = train._read_dataset_manifest(out)
    train._check_governance(loaded, candidate=False)
    rows = train._load_rows(out, loaded)
    train._check_rows(rows)
    train._check_coverage(rows)
    assert {r["id"] for r in rows} == {r["ticket_id"] for r in _rows()}
    assert manifest["version"] == "v1"
    assert manifest["guidelineVersion"] == "CAT-2026-01; SEV-2026-01"
    assert manifest["files"]["train.jsonl"]["samples"] == 4


def test_export_maps_field_names_and_keeps_null_urgency(tmp_path):
    v1, out = tmp_path / "v1", tmp_path / "trainer"
    _write_v1(v1, _rows())
    trainer_export.export_for_trainer(v1, out, GOVERNANCE)

    first = json.loads((out / "train.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert first == {
        "id": "FX-001",
        "title": "Tiêu đề 1",
        "description": "Mô tả 1",
        "category": "ACC",
        "impact": "High",
        "urgency": None,
        "split": "train",
        "split_group_id": "G-ACC-1",
        "source": "public_translated",
    }


def test_export_refuses_when_governance_field_missing(tmp_path):
    v1, out = tmp_path / "v1", tmp_path / "trainer"
    _write_v1(v1, _rows())
    without_owner = {k: v for k, v in GOVERNANCE.items() if k != "owner"}

    with pytest.raises(RuntimeError, match="owner"):
        trainer_export.export_for_trainer(v1, out, without_owner)
    assert not out.exists()  # từ chối trước khi tạo thư mục đích


def test_export_refuses_tampered_v1(tmp_path):
    v1, out = tmp_path / "v1", tmp_path / "trainer"
    _write_v1(v1, _rows())
    (v1 / "train.jsonl").write_text("tampered\n", encoding="utf-8")

    with pytest.raises(RuntimeError, match="không khớp MANIFEST"):
        trainer_export.export_for_trainer(v1, out, GOVERNANCE)


def test_load_governance_reads_table_and_defaults_to_empty(tmp_path):
    with_table = tmp_path / "with.toml"
    with_table.write_text('[governance]\nowner = " Nhóm dữ liệu "\n', encoding="utf-8")
    without_table = tmp_path / "without.toml"
    without_table.write_text("[paths]\nwork_dir = \"x\"\n", encoding="utf-8")

    assert trainer_export.load_governance(with_table) == {"owner": "Nhóm dữ liệu"}
    assert trainer_export.load_governance(without_table) == {}


def test_cli_export_trainer_reads_governance_from_config(tmp_path, capsys):
    from training.data_pipeline import __main__ as cli

    work = tmp_path / "work"
    _write_v1(work / "v1", _rows())
    base = f'[paths]\nwork_dir = "{work.as_posix()}"\n'
    cfg = tmp_path / "cfg.toml"
    governance = "".join(f'{key} = "{value}"\n' for key, value in GOVERNANCE.items())
    cfg.write_text(base + "\n[governance]\n" + governance, encoding="utf-8")

    out = tmp_path / "trainer"
    assert cli.main(["export-trainer", "--config", str(cfg), "--out", str(out)]) == 0
    assert (out / "MANIFEST.json").is_file()

    no_governance = tmp_path / "no_governance.toml"
    no_governance.write_text(base, encoding="utf-8")
    refused = tmp_path / "x"
    code = cli.main(["export-trainer", "--config", str(no_governance), "--out", str(refused)])
    assert code == 2
    assert "Thiếu trường trong [governance]" in capsys.readouterr().err
    assert not refused.exists()
