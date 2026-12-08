"""Nối provider `ml` vào bộ đánh giá: cổng sealed, thông tin tái lập và bootstrap theo cụm."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from evaluation.metrics import bootstrap_macro_f1_interval
from evaluation.run_classification import load_samples, main
from tests.unit.ml_artifact_helper import write_artifact

ROWS = [
    {"id": "a", "title": "vpn không kết nối", "description": "", "category": "VPN",
     "split": "test", "split_group_id": "g1"},
    {"id": "b", "title": "máy in kẹt giấy", "description": "", "category": "PRINT",
     "split": "test", "split_group_id": "g2"},
    {"id": "c", "title": "quên mật khẩu đăng nhập", "description": "", "category": "ACC",
     "split": "test", "split_group_id": "g3"},
]
LABELS = ["VPN", "PRINT", "ACC"]


def _dataset(tmp_path: Path, rows: list[dict] = ROWS) -> Path:
    path = tmp_path / "data.jsonl"
    path.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n",
                    encoding="utf-8")
    return path


def _run(tmp_path: Path, *extra: str, dataset: Path | None = None) -> dict:
    output = tmp_path / "report.json"
    return main(["--dataset", str(dataset or _dataset(tmp_path)), "--output", str(output), *extra])


def test_ml_provider_requires_model_dir(tmp_path):
    with pytest.raises(ValueError, match="--model-dir"):
        _run(tmp_path, "--provider", "ml")


def test_sealed_split_refuses_dev_stub_artifact(tmp_path):
    model = tmp_path / "model"
    write_artifact(model)  # dev-stub
    with pytest.raises(ValueError, match="candidate"):
        _run(tmp_path, "--provider", "ml", "--model-dir", str(model), "--allow-dev-stub",
             "--split", "test")


def test_candidate_artifact_opens_sealed_split_and_reports_evidence(tmp_path):
    model = tmp_path / "model"
    write_artifact(model, status="candidate", calibrated=True)
    report = _run(tmp_path, "--provider", "ml", "--model-dir", str(model), "--split", "test")

    assert report["sealedGate"] == "candidate-artifact"
    assert report["modelVersion"] == "tfidf-lr@2026.12.1"
    artifact = report["artifact"]
    assert artifact["status"] == "candidate"
    assert artifact["sourceSha"] == "a" * 40
    assert artifact["seed"] == 20261120
    assert artifact["thresholds"] == {"category": 0.6}
    assert artifact["calibration"] == {"method": "sigmoid", "splitOrFolds": "cv-2"}
    assert len(artifact["manifestSha256"]) == 64
    assert len(artifact["modelSha256"]) == 64
    assert report["conventions"]["neutralAbstainLabels"] == {"category": ["OTHER"]}


def test_dev_stub_on_open_split_is_reported_as_dev_stub(tmp_path):
    model = tmp_path / "model"
    write_artifact(model)
    report = _run(tmp_path, "--provider", "ml", "--model-dir", str(model), "--allow-dev-stub")
    assert report["sealedGate"] is None
    assert report["artifact"]["status"] == "dev-stub"


def test_dev_stub_without_flag_is_not_ready(tmp_path):
    model = tmp_path / "model"
    write_artifact(model)
    with pytest.raises(ValueError, match="chưa sẵn sàng"):
        _run(tmp_path, "--provider", "ml", "--model-dir", str(model))


def test_rule_baseline_may_run_on_sealed_split_without_artifact(tmp_path):
    report = _run(tmp_path, "--split", "test")
    assert report["sealedGate"] == "e0-baseline"
    assert "artifact" not in report


def test_report_carries_guideline_and_manifest_digest(tmp_path):
    dataset = _dataset(tmp_path)
    data = dataset.read_bytes()
    manifest = {
        "version": "v1", "guidelineVersion": "CAT-2026-01",
        "files": {dataset.name: {"sha256": hashlib.sha256(data).hexdigest(), "samples": 3}},
    }
    (tmp_path / "MANIFEST.json").write_text(json.dumps(manifest), encoding="utf-8")
    report = _run(tmp_path, dataset=dataset)
    assert report["dataset"]["guidelineVersion"] == "CAT-2026-01"
    assert len(report["dataset"]["manifestSha256"]) == 64
    assert report["dataset"]["manifest"] == {"version": "v1", "verified": True}


def test_load_samples_reads_split_group_id_and_rejects_empty(tmp_path):
    samples = load_samples(_dataset(tmp_path))
    assert [sample.group for sample in samples] == ["g1", "g2", "g3"]

    bad_dir = tmp_path / "bad"
    bad_dir.mkdir()
    with pytest.raises(ValueError, match="split_group_id"):
        load_samples(_dataset(bad_dir, [dict(ROWS[0], split_group_id="")]))


def test_bootstrap_resamples_whole_groups():
    y_true = ["VPN", "VPN", "PRINT", "PRINT", "ACC", "ACC"]
    y_pred = ["VPN", "PRINT", "PRINT", "PRINT", "ACC", "VPN"]

    # Một nhóm duy nhất: mỗi lần lấy mẫu lại đều là toàn bộ tập, nên khoảng suy biến về một điểm.
    one_group = bootstrap_macro_f1_interval(y_true, y_pred, labels=LABELS, groups=["g"] * 6)
    assert one_group["low"] == one_group["high"]

    # Mỗi mẫu một nhóm thì giống hệt bootstrap theo mẫu (cùng dãy số ngẫu nhiên).
    per_sample = bootstrap_macro_f1_interval(y_true, y_pred, labels=LABELS)
    distinct = bootstrap_macro_f1_interval(
        y_true, y_pred, labels=LABELS, groups=[f"g{i}" for i in range(6)],
    )
    assert distinct == per_sample

    with pytest.raises(ValueError, match="align"):
        bootstrap_macro_f1_interval(y_true, y_pred, labels=LABELS, groups=["g"])


def test_runner_marks_bootstrap_resampling_unit(tmp_path):
    rows = [
        dict(ROWS[index % 3], id=f"x{index}", split_group_id=f"x{index}", split="gold")
        for index in range(300)
    ]
    report = _run(tmp_path, dataset=_dataset(tmp_path, rows))
    interval = report["fields"]["category"]["macroF1Interval"]
    assert interval["resampling"] == "split_group_id"
    assert interval["resamples"] > 0
