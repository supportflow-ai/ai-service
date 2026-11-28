from __future__ import annotations

import csv
import tomllib
from pathlib import Path

from training.data_pipeline import labeling, sources, trainer_export

DATA_PIPELINE = Path(__file__).resolve().parents[2] / "training" / "data_pipeline"
INPUT = DATA_PIPELINE / "templates" / "input"
DECISIONS = DATA_PIPELINE / "configs" / "decisions_template.toml"


def _header(path: Path) -> list[str]:
    with path.open(encoding="utf-8", newline="") as handle:
        return next(csv.reader(handle))


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_writer_template_header_matches_import_schema():
    assert _header(INPUT / "writer_submissions_TEMPLATE.csv") == sources.WRITER_COLUMNS


def test_translation_template_header_matches_import_schema():
    assert _header(INPUT / "translations_checked_TEMPLATE.csv") == sources.TRANSLATION_COLUMNS


def test_annotation_templates_match_annotation_schema():
    assert _header(INPUT / "annotations_A_TEMPLATE.csv") == labeling.ANNOTATION_COLUMNS
    assert _header(INPUT / "annotations_B_TEMPLATE.csv") == labeling.ANNOTATION_COLUMNS


def test_adjudication_template_matches_adjudication_schema():
    assert _header(INPUT / "adjudication_TEMPLATE.csv") == labeling.ADJUDICATION_COLUMNS


def test_templates_carry_no_data_rows():
    for name in ("writer_submissions_TEMPLATE.csv", "translations_checked_TEMPLATE.csv",
                 "annotations_A_TEMPLATE.csv", "annotations_B_TEMPLATE.csv",
                 "adjudication_TEMPLATE.csv"):
        assert _rows(INPUT / name) == [], name


def test_decisions_template_is_valid_toml_with_all_fourteen_decisions_blank():
    data = tomllib.loads(DECISIONS.read_text(encoding="utf-8"))
    decisions = {k: v for k, v in data["decisions"].items() if k.startswith("D")}
    assert len(decisions) == 14
    assert all(value == "" for value in decisions.values())
    numbers = sorted(int(key[1:key.index("_")]) for key in decisions)
    assert numbers == list(range(1, 15))


def test_decisions_template_governance_matches_exporter_fields():
    data = tomllib.loads(DECISIONS.read_text(encoding="utf-8"))
    assert set(data["governance"]) == set(trainer_export.GOVERNANCE_FIELDS)
    assert all(value == "" for value in data["governance"].values())


def test_decisions_template_leaves_gates_unset():
    data = tomllib.loads(DECISIONS.read_text(encoding="utf-8"))
    assert "gates" not in data  # ngưỡng chỉ được bật khi nhóm điền
