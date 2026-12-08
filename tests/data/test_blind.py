from __future__ import annotations

import csv

import pytest

from training.data_pipeline import __main__ as cli
from training.data_pipeline import blind
from training.data_pipeline.labeling import ANNOTATION_COLUMNS


def _lot(path, n=10):
    rows = []
    for i in range(1, n + 1):
        row = {c: "" for c in ANNOTATION_COLUMNS}
        row.update({
            "annotator_id": "u01_a",
            "sample_id": f"FX-{i:03d}",
            "text_title": f"FIXTURE tiêu đề {i}",
            "text_description": f"FIXTURE mô tả {i}",
            "category": "ACC",
            "impact": "High",
            "urgency": "High",
            "infra_domain": "endpoint",
            "flags": "multi-intent",
            "annotator_confidence": "rõ ràng",
            "evidence": "lượt A",
            "notes": "ghi chú lượt A",
        })
        rows.append(row)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=ANNOTATION_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return [r["sample_id"] for r in rows]


def _read(path):
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_blind_pass_keeps_same_samples_in_new_order(tmp_path):
    src, out = tmp_path / "a.csv", tmp_path / "b.csv"
    original = _lot(src)

    summary = blind.blind_pass(src, out, annotator_id="u01_b", seed=7)

    rows = _read(out)
    assert summary == {"rows": 10, "annotator_id": "u01_b"}
    assert sorted(r["sample_id"] for r in rows) == sorted(original)
    assert [r["sample_id"] for r in rows] != original  # đã xáo trộn


def test_blind_pass_blanks_every_entry_from_previous_pass(tmp_path):
    src, out = tmp_path / "a.csv", tmp_path / "b.csv"
    _lot(src)
    blind.blind_pass(src, out, annotator_id="u01_b", seed=7)

    for row in _read(out):
        assert row["annotator_id"] == "u01_b"
        for column in blind.ENTRY_COLUMNS:
            assert row[column] == "", column
        assert row["text_title"].startswith("FIXTURE tiêu đề")
        assert row["text_description"].startswith("FIXTURE mô tả")


def test_blind_pass_is_reproducible_with_same_seed(tmp_path):
    src = tmp_path / "a.csv"
    _lot(src)
    first, second = tmp_path / "b1.csv", tmp_path / "b2.csv"
    blind.blind_pass(src, first, annotator_id="u01_b", seed=42)
    blind.blind_pass(src, second, annotator_id="u01_b", seed=42)
    assert first.read_bytes() == second.read_bytes()


def test_blind_pass_refuses_wrong_schema_and_existing_output(tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text("sample_id,text_title\nFX-001,x\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="schema"):
        blind.blind_pass(bad, tmp_path / "out.csv", annotator_id="u01_b", seed=1)

    src = tmp_path / "a.csv"
    _lot(src)
    existing = tmp_path / "exists.csv"
    existing.write_text("x", encoding="utf-8")
    with pytest.raises(RuntimeError, match="đã tồn tại"):
        blind.blind_pass(src, existing, annotator_id="u01_b", seed=1)


def test_blind_pass_refuses_duplicate_sample_ids(tmp_path):
    src = tmp_path / "a.csv"
    _lot(src, n=3)
    lines = src.read_text(encoding="utf-8").splitlines()
    src.write_text("\n".join(lines + [lines[1]]) + "\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="trùng"):
        blind.blind_pass(src, tmp_path / "b.csv", annotator_id="u01_b", seed=1)


def test_cli_blind_pass_returns_refusal_code(tmp_path, capsys):
    src = tmp_path / "a.csv"
    _lot(src)
    code = cli.main(["blind-pass", "--lot", str(src), "--annotator", "  ",
                     "--seed", "3", "--out", str(tmp_path / "b.csv")])
    assert code == 2
    assert "annotator_id" in capsys.readouterr().err
    assert not (tmp_path / "b.csv").exists()
