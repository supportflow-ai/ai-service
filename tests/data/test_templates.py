from collections import Counter
from pathlib import Path

from training.data_pipeline import pipeline, sources
from training.data_pipeline.schema import CATEGORY_CODES
from training.data_pipeline.store import read_csv

PIPELINE_DIR = Path(__file__).resolve().parents[2] / "training/data_pipeline"
CARDS = PIPELINE_DIR / "templates/scenario_cards.csv"
CARD_COLUMNS = [
    "card_id",
    "category_expected",
    "scenario",
    "affected_scope",
    "service_blocked",
    "workaround",
    "deadline",
    "sensitive_security",
    "infra_domain",
    "variation_focus",
    "split_group_id",
]
ENUMS = {
    "affected_scope": {"individual", "group", "department", "organization", "unknown"},
    "service_blocked": {"yes", "no", "unknown"},
    "workaround": {"yes", "no", "unknown"},
    "deadline": {"none", "today", "soon", "unknown"},
    "sensitive_security": {"true", "false"},
    "infra_domain": {"server", "network", "application", "endpoint", "none"},
}


def test_scenario_cards_have_expected_shape_and_coverage():
    rows = read_csv(CARDS)
    assert len(rows) == 88
    assert all(set(row) == set(CARD_COLUMNS) for row in rows)
    assert Counter(r["category_expected"] for r in rows) == {c: 8 for c in CATEGORY_CODES}
    assert len({r["card_id"] for r in rows}) == len(rows)
    for row in rows:
        assert row["card_id"].startswith(row["category_expected"] + "-")
        assert row["split_group_id"] == row["card_id"]
        for column, allowed in ENUMS.items():
            assert row[column] in allowed, (row["card_id"], column)


def test_security_cards_are_always_sensitive():
    rows = read_csv(CARDS)
    assert all(r["sensitive_security"] == "true" for r in rows if r["category_expected"] == "SEC")


def test_writer_template_header_matches_importer_columns():
    header = (
        (PIPELINE_DIR / "templates/writer_submission_template.csv")
        .read_text(encoding="utf-8")
        .splitlines()[0]
    )
    assert header.split(",") == sources.WRITER_COLUMNS


def test_example_config_loads_with_relative_paths():
    config = pipeline.load_config(PIPELINE_DIR / "configs/example.toml")
    assert config.work_dir.name == "data"
    assert config.scenario_cards == (PIPELINE_DIR / "templates/scenario_cards.csv").resolve()
    assert config.dedup_threshold == 0.95
