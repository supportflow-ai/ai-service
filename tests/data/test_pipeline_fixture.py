"""Kiểm thử tích hợp trên fixture kỹ thuật. Dữ liệu giả, không tính vào dataset hay kappa."""

import json
from pathlib import Path

import pytest

from training.data_pipeline import __main__ as cli
from training.data_pipeline import pipeline
from training.data_pipeline.schema import TicketRecord
from training.data_pipeline.store import read_jsonl

FIXTURE_DIR = Path(__file__).parent / "fixtures"
AT = "2026-11-20T08:00:00Z"


def _config(tmp_path: Path, extra: str = "") -> Path:
    cfg = tmp_path / "pipeline.toml"
    cfg.write_text(
        "[paths]\n"
        "work_dir = 'out'\n"
        f"translations_checked = '{FIXTURE_DIR / 'fixture_translations_checked.csv'}'\n"
        f"writer_submissions = '{FIXTURE_DIR / 'fixture_writer_submissions.csv'}'\n"
        f"scenario_cards = '{FIXTURE_DIR / 'fixture_scenario_cards.csv'}'\n"
        "[params]\n"
        "dedup_threshold = 0.95\n"
        "synthetic_seed = 7\n"
        "synthetic_kinds = ['no_diacritics', 'typo']\n"
        "split_seed = 7\n" + extra,
        encoding="utf-8",
    )
    return cfg


def test_run_builds_curated_records_with_logged_rejections_and_dedup(tmp_path):
    cfg = _config(tmp_path)
    report = pipeline.run(pipeline.load_config(cfg), at=AT)

    assert report["import"]["translations"]["imported"] == 2
    assert report["import"]["writer_submissions"]["imported"] == 5
    assert report["dedup"]["removed"] == [
        {"ticket_id": "SV-00007", "reason": "exact_duplicate", "kept_ticket_id": "SV-00001"}
    ]
    assert any(
        {p["a"], p["b"]} == {"SV-00001", "SV-00008"}
        for p in report["dedup"]["near_duplicate_pairs"]
    )
    curated = read_jsonl(tmp_path / "out" / "processed" / "curated.jsonl")
    assert sorted(r["ticket_id"] for r in curated) == [
        "PT-FX-T1",
        "PT-FX-T5",
        "SV-00001",
        "SV-00002",
        "SV-00006",
        "SV-00008",
    ]
    for record in curated:
        TicketRecord.model_validate(record)
        assert record["label_status"] == "draft" and record["split"] == "train"
    text = json.dumps(curated, ensure_ascii=False)
    assert "Minh" not in text and "example.com" not in text
    assert {r["writer_id"] for r in curated if r["source"] == "surveyed"} == {
        "W-FX01",
        "W-FX02",
        "W-FX03",
    }


def test_run_is_reproducible(tmp_path):
    cfg = pipeline.load_config(_config(tmp_path))
    pipeline.run(cfg, at=AT)
    first = (tmp_path / "out" / "processed" / "curated.jsonl").read_bytes()
    pipeline.run(cfg, at=AT)
    assert (tmp_path / "out" / "processed" / "curated.jsonl").read_bytes() == first


def _merge_args(processed: Path) -> list[str]:
    return [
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


def test_merge_then_variants_follow_the_adjudicated_labels(tmp_path):
    cfg_path = _config(tmp_path)
    pipeline.run(pipeline.load_config(cfg_path), at=AT)
    processed = tmp_path / "out" / "processed"
    labels_dir = processed / "labels"

    assert cli.main(_merge_args(processed)) == 0
    merge_report = json.loads((labels_dir / "merge_report.json").read_text(encoding="utf-8"))
    assert merge_report["excluded"] == [{"ticket_id": "SV-00006", "reason": "needs-context"}]
    assert "PT-FX-T1" in (labels_dir / "adjudication_queue.csv").read_text(encoding="utf-8")
    assert (
        json.loads((labels_dir / "agreement.json").read_text(encoding="utf-8"))["paired_samples"]
        == 6
    )

    adjudicated = read_jsonl(labels_dir / "adjudicated.jsonl")
    assert {r["ticket_id"] for r in adjudicated} == {"SV-00001", "SV-00002", "SV-00008", "PT-FX-T5"}

    assert (
        cli.main(
            [
                "make-variants",
                "--config",
                str(cfg_path),
                "--adjudicated",
                str(labels_dir / "adjudicated.jsonl"),
            ]
        )
        == 0
    )
    variants = read_jsonl(processed / "synthetic.jsonl")
    assert len(variants) == 8  # 4 cha đã gộp nhãn x 2 loại biến thể
    parents = {r["ticket_id"]: r for r in adjudicated}
    for variant in variants:
        TicketRecord.model_validate(variant)
        parent = parents[variant["parent_id"]]
        assert variant["category_label"] == parent["category_label"]
        assert variant["split_group_id"] == parent["split_group_id"]
        assert variant["split"] == "train" and variant["source"] == "synthetic"


def test_split_and_gate_are_blocked_on_fixture_and_freeze_is_refused(tmp_path):
    cfg_path = _config(tmp_path)
    pipeline.run(pipeline.load_config(cfg_path), at=AT)
    processed = tmp_path / "out" / "processed"
    cli.main(_merge_args(processed))
    cli.main(
        [
            "make-variants",
            "--config",
            str(cfg_path),
            "--adjudicated",
            str(processed / "labels" / "adjudicated.jsonl"),
        ]
    )

    assert cli.main(["split", "--config", str(cfg_path)]) == 0
    gate = json.loads((processed / "splits" / "gate.json").read_text(encoding="utf-8"))
    assert gate["overall"] == "BLOCKED"
    statuses = {c["id"]: c["status"] for c in gate["checks"]}
    assert statuses["kappa"] == "BLOCKED" and statuses["calibration_quota"] == "WARN"
    assert statuses["gold_policy"] == "BLOCKED"
    # Đã gộp nhãn thì các ca phải được phân tập (lỗi đường dẫn adjudicated đã sửa).
    assignment = json.loads((processed / "splits" / "assignment.json").read_text(encoding="utf-8"))
    human = {k for k in assignment if not k.startswith("SY-")}
    assert human == {"SV-00001", "SV-00002", "SV-00008", "PT-FX-T5"}
    assert all(assignment[k] == "train" for k in assignment)  # chưa có gold trong fixture
    assert statuses["eval_composition"] == "BLOCKED"  # không có gold trong fixture

    with pytest.raises(RuntimeError, match="Không đóng băng"):
        pipeline.freeze_dataset(pipeline.load_config(cfg_path))
    assert not (tmp_path / "out" / "v1").exists()


def test_cli_template_assign_progress_and_agreement(tmp_path, capsys):
    cfg_path = _config(tmp_path)
    pipeline.run(pipeline.load_config(cfg_path), at=AT)
    processed = tmp_path / "out" / "processed"
    batches = tmp_path / "lots"
    assert (
        cli.main(
            [
                "annotation-template",
                "--records",
                str(processed / "curated.jsonl"),
                "--annotator",
                "FX-ANN-A",
                "--out-dir",
                str(batches),
                "--batch-size",
                "4",
            ]
        )
        == 0
    )
    assert sorted(p.name for p in batches.iterdir()) == ["FX-ANN-A_lot01.csv", "FX-ANN-A_lot02.csv"]

    roster = tmp_path / "roster.csv"
    roster.write_text("writer_alias\nW-R01\nW-R02\nW-R03\n", encoding="utf-8")
    cards = FIXTURE_DIR / "fixture_scenario_cards.csv"
    assert (
        cli.main(
            [
                "assign-cards",
                "--cards",
                str(cards),
                "--roster",
                str(roster),
                "--per-card",
                "2",
                "--out",
                str(tmp_path / "assign.csv"),
            ]
        )
        == 0
    )
    assert len((tmp_path / "assign.csv").read_text(encoding="utf-8").splitlines()) == 1 + 4 * 2

    assert (
        cli.main(
            [
                "progress",
                "--config",
                str(cfg_path),
                "--a",
                str(FIXTURE_DIR / "fixture_annotations_a.csv"),
                "--b",
                str(FIXTURE_DIR / "fixture_annotations_b.csv"),
            ]
        )
        == 0
    )
    progress = json.loads((processed / "progress.json").read_text(encoding="utf-8"))
    assert progress["human_records"] == 6
    assert (
        progress["per_category"]["ACC"]["collected"] == 2
    )  # SV-00001, SV-00008 có thẻ ACC-01/ACC-02 nhóm ACC
    assert progress["challenge_groups"]["Không dấu"] == 1  # thẻ FX-VPN-01 có tag 'không dấu'

    capsys.readouterr()
    assert (
        cli.main(
            [
                "agreement",
                "--a",
                str(FIXTURE_DIR / "fixture_annotations_a.csv"),
                "--b",
                str(FIXTURE_DIR / "fixture_annotations_b.csv"),
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["paired_samples"] == 6
