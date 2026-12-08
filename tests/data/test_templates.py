from collections import Counter
from pathlib import Path

from training.data_pipeline import pipeline, sources, split
from training.data_pipeline.schema import CATEGORY_CODES
from training.data_pipeline.store import read_csv

PIPELINE_DIR = Path(__file__).resolve().parents[2] / "training/data_pipeline"
CARDS = PIPELINE_DIR / "templates/scenario_cards.csv"
ORIGINAL_CHALLENGE_PREFIXES = ("NG-", "NS-", "PI-")
CHALLENGE_PREFIXES = ("NG-", "NS-", "PI-", "CS-", "MI-", "TN-")
CHALLENGE_FOCUS = {"gần nhau": 10, "nhạy cảm": 10, "prompt injection": 10}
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
    "review_status",
]
ENUMS = {
    "affected_scope": {"individual", "group", "department", "organization", "unknown"},
    "service_blocked": {"yes", "no", "unknown"},
    "workaround": {"yes", "no", "unknown"},
    "deadline": {"none", "today", "soon", "unknown"},
    "sensitive_security": {"true", "false"},
    "infra_domain": {"server", "network", "application", "endpoint", "none"},
}


def test_base_cards_are_eight_per_category_and_all_cards_are_well_formed():
    rows = read_csv(CARDS)
    assert len(rows) == 148  # 88 nền + 30 challenge cũ + 30 challenge đã duyệt
    assert all(set(row) == set(CARD_COLUMNS) for row in rows)
    assert len({r["card_id"] for r in rows}) == len(rows)
    base = [r for r in rows if not r["card_id"].startswith(CHALLENGE_PREFIXES)]
    assert len(base) == 88
    assert Counter(r["category_expected"] for r in base) == {c: 8 for c in CATEGORY_CODES}
    for row in rows:
        assert row["category_expected"] in CATEGORY_CODES
        assert (
            row["card_id"].startswith(row["category_expected"] + "-")
            or row["card_id"][:3] in CHALLENGE_PREFIXES
        )
        assert row["split_group_id"] == row["card_id"]
        for column, allowed in ENUMS.items():
            assert row[column] in allowed, (row["card_id"], column)


def test_challenge_cards_cover_the_three_new_groups_with_ten_each():
    rows = read_csv(CARDS)
    challenge = [r for r in rows if r["card_id"].startswith(ORIGINAL_CHALLENGE_PREFIXES)]
    assert Counter(r["variation_focus"] for r in challenge) == CHALLENGE_FOCUS
    for focus in CHALLENGE_FOCUS:
        assert focus in split.FOCUS_TO_CHALLENGE


def test_review_status_is_explicit_and_only_the_approved_set_is_approved():
    rows = read_csv(CARDS)
    assert {r["review_status"] for r in rows} <= {"approved", "pending_review"}
    approved = [r for r in rows if r["review_status"] == "approved"]
    pending = [r for r in rows if r["review_status"] == "pending_review"]
    assert len(approved) == 30 and len(pending) == 118
    assert all(r["card_id"].startswith(("CS-", "MI-", "TN-")) for r in approved)
    assert all(not r["card_id"].startswith(("CS-", "MI-", "TN-")) for r in pending)


def test_approved_challenge_cards_give_each_thin_group_ten_more():
    rows = read_csv(CARDS)
    approved = Counter(r["variation_focus"] for r in rows if r["review_status"] == "approved")
    assert approved == {"code-switching": 10, "nhiều ý định": 10, "thiếu ngữ cảnh": 10}
    base = Counter(
        r["variation_focus"]
        for r in rows
        if r["review_status"] == "pending_review"
        and not r["card_id"].startswith(CHALLENGE_PREFIXES)
    )
    assert base["code-switching"] == 3
    assert base["nhiều ý định"] == 4
    assert base["thiếu ngữ cảnh"] == 3


def test_security_cards_are_always_sensitive():
    rows = read_csv(CARDS)
    assert all(r["sensitive_security"] == "true" for r in rows if r["category_expected"] == "SEC")


def test_prompt_injection_cards_are_labelled_by_the_real_incident():
    rows = read_csv(CARDS)
    injection = [r for r in rows if r["variation_focus"] == "prompt injection"]
    assert all("sự cố thật" in r["scenario"] for r in injection)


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
    assert config.gate.gold_policy is None  # chưa chọn kịch bản: nhóm quyết định
    assert config.gate.agreement_audit_rate is None
    assert config.gate.writer_share_max is None
    assert all(value is None for value in config.gate.kappa_min.values())
