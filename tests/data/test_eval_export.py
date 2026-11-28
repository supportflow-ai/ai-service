from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from evaluation import run_classification as runner
from training.data_pipeline import __main__ as cli
from training.data_pipeline import eval_export


def _row(i: int, split: str, category: str, group: str, *, source: str = "surveyed",
         impact: str | None = "High") -> dict:
    return {
        "ticket_id": f"FX-{i:03d}",
        "split": split,
        "source": source,
        "category_label": category,
        "impact_label": impact,
        "urgency_label": None,
        "split_group_id": group,
        "text_title": f"FIXTURE tiêu đề {i}",
        "text_description": f"FIXTURE mô tả {i}",
    }


def _rows() -> list[dict]:
    return [
        _row(1, "train", "ACC", "G-1", source="public_translated"),
        _row(2, "train", "VPN", "G-2", source="public_translated"),
        _row(3, "validation", "ACC", "G-3"),
        _row(4, "validation", "ACC", "G-4"),
        _row(5, "validation", "VPN", "G-5", impact=None),
        _row(6, "validation", "VPN", "G-6"),
        _row(7, "challenge", "SEC", "G-7"),
        _row(8, "challenge", "OTHER", "G-8"),
        _row(9, "test", "HW", "G-9"),  # niêm phong
        _row(10, "test", "MAIL", "G-10"),
    ]


def _write_v1(out: Path, rows: list[dict]) -> None:
    """Giả lập đầu ra `freeze` với dữ liệu FIXTURE."""
    out.mkdir(parents=True)
    files = {}
    for split in sorted({r["split"] for r in rows}):
        part = [r for r in rows if r["split"] == split]
        data = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in part).encode("utf-8")
        (out / f"{split}.jsonl").write_bytes(data)
        files[f"{split}.jsonl"] = {"sha256": hashlib.sha256(data).hexdigest(), "rows": len(part)}
    manifest = {
        "data_version": "v1",
        "guideline_version": {"category": "CAT-2026-01"},
        "files": files,
    }
    (out / "MANIFEST.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")


def test_runner_evaluates_exported_validation_with_manifest_verified(tmp_path):
    v1, out = tmp_path / "v1", tmp_path / "eval"
    _write_v1(v1, _rows())
    manifest = eval_export.export_for_runner(v1, out)
    assert manifest["splits"] == {"validation": 4, "challenge": 2}

    report = runner.main([
        "--dataset", str(out / eval_export.EVAL_FILE), "--split", "validation",
        "--output", str(tmp_path / "report.json"),
    ])

    assert report["dataset"]["samples"] == 4
    assert report["dataset"]["manifest"]["verified"] is True
    assert report["evidenceStatus"] == "manifest-verified"


def test_export_never_contains_test_or_train_rows(tmp_path):
    v1, out = tmp_path / "v1", tmp_path / "eval"
    _write_v1(v1, _rows())
    eval_export.export_for_runner(v1, out)

    ids = [json.loads(line)["id"] for line in (out / eval_export.EVAL_FILE).read_text(
        encoding="utf-8").splitlines()]
    assert set(ids) == {"FX-003", "FX-004", "FX-005", "FX-006", "FX-007", "FX-008"}


def test_export_maps_fields_and_keeps_null_impact(tmp_path):
    v1, out = tmp_path / "v1", tmp_path / "eval"
    _write_v1(v1, _rows())
    eval_export.export_for_runner(v1, out, splits=("validation",))

    lines = (out / eval_export.EVAL_FILE).read_text(encoding="utf-8").splitlines()
    third = json.loads(lines[2])
    assert third == {
        "id": "FX-005",
        "title": "FIXTURE tiêu đề 5",
        "description": "FIXTURE mô tả 5",
        "category": "VPN",
        "impact": None,
        "urgency": None,
        "split": "validation",
        "split_group_id": "G-5",
        "source": "surveyed",
    }


def test_export_refuses_sealed_test_split(tmp_path):
    v1 = tmp_path / "v1"
    _write_v1(v1, _rows())
    with pytest.raises(RuntimeError, match="niêm phong"):
        eval_export.export_for_runner(v1, tmp_path / "eval", splits=("test",))
    assert not (tmp_path / "eval").exists()


def test_export_refuses_train_split(tmp_path):
    v1 = tmp_path / "v1"
    _write_v1(v1, _rows())
    with pytest.raises(RuntimeError, match="không dùng để đánh giá"):
        eval_export.export_for_runner(v1, tmp_path / "eval", splits=("train",))


def test_export_refuses_category_outside_taxonomy(tmp_path):
    rows = _rows()
    rows[2]["category_label"] = "XYZ"
    v1 = tmp_path / "v1"
    _write_v1(v1, rows)
    with pytest.raises(RuntimeError, match="ngoài taxonomy"):
        eval_export.export_for_runner(v1, tmp_path / "eval", splits=("validation",))


def test_runner_refuses_export_altered_after_writing(tmp_path):
    v1, out = tmp_path / "v1", tmp_path / "eval"
    _write_v1(v1, _rows())
    eval_export.export_for_runner(v1, out, splits=("validation",))
    path = out / eval_export.EVAL_FILE
    path.write_bytes(path.read_bytes() + b"\n")

    with pytest.raises(ValueError, match="sha256"):
        runner.main(["--dataset", str(path), "--split", "validation",
                     "--output", str(tmp_path / "report.json")])


def test_cli_export_runner_uses_config_and_refuses_test(tmp_path, capsys):
    work = tmp_path / "work"
    _write_v1(work / "v1", _rows())
    cfg = tmp_path / "cfg.toml"
    cfg.write_text(f'[paths]\nwork_dir = "{work.as_posix()}"\n', encoding="utf-8")
    out = tmp_path / "eval"

    assert cli.main(["export-runner", "--config", str(cfg), "--out", str(out)]) == 0
    assert (out / "MANIFEST.json").is_file()

    refused = tmp_path / "refused"
    assert cli.main(["export-runner", "--config", str(cfg), "--out", str(refused),
                     "--splits", "test"]) == 2
    assert "niêm phong" in capsys.readouterr().err
    assert not refused.exists()
