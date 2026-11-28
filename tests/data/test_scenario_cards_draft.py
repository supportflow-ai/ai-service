from __future__ import annotations

import collections
import csv
from pathlib import Path

from supportflow_ai.adapters.classifiers.ml.text import normalize
from supportflow_ai.domain.classification import Category
from training.data_pipeline.dedup import Item, cross_near_duplicates
from training.data_pipeline.split import FOCUS_TO_CHALLENGE

TEMPLATES = Path(__file__).resolve().parents[2] / "training" / "data_pipeline" / "templates"
CARDS = TEMPLATES / "scenario_cards.csv"
APPROVED = TEMPLATES / "scenario_cards_challenge_draft.csv"
THIN_GROUPS = {"code-switching", "nhiều ý định", "thiếu ngữ cảnh"}
ENUMS = {
    "affected_scope": {"individual", "group", "department", "organization", "unknown"},
    "service_blocked": {"yes", "no", "unknown"},
    "workaround": {"yes", "no", "unknown"},
    "deadline": {"today", "soon", "none", "unknown"},
    "sensitive_security": {"true", "false"},
    "infra_domain": {"endpoint", "application", "network", "server", "none"},
}


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_approved_file_has_the_same_header_as_cards():
    cards_header = next(csv.reader(CARDS.open(encoding="utf-8", newline="")))
    approved_header = next(csv.reader(APPROVED.open(encoding="utf-8", newline="")))
    assert approved_header == cards_header


def test_every_approved_row_is_valid_and_marked_approved():
    rows = _read(APPROVED)
    assert len(rows) == 30
    categories = {c.value for c in Category}
    for row in rows:
        assert row["review_status"] == "approved", row["card_id"]
        assert row["category_expected"] in categories, row["card_id"]
        assert row["variation_focus"] in FOCUS_TO_CHALLENGE, row["card_id"]
        assert row["split_group_id"] == row["card_id"], row["card_id"]
        assert row["card_id"][:3] in {"CS-", "MI-", "TN-"}, row["card_id"]
        for column, allowed in ENUMS.items():
            assert row[column] in allowed, (row["card_id"], column, row[column])


def test_approved_rows_are_identical_to_their_entries_in_scenario_cards():
    cards = {r["card_id"]: r for r in _read(CARDS)}
    for row in _read(APPROVED):
        assert cards[row["card_id"]] == row, row["card_id"]


def test_each_thin_group_gets_ten_approved_and_total_reaches_at_least_ten():
    approved = collections.Counter(r["variation_focus"] for r in _read(APPROVED))
    existing = collections.Counter(
        r["variation_focus"]
        for r in _read(CARDS)
        if r["review_status"] == "pending_review" and r["card_id"][:3] not in {"NG-", "NS-", "PI-"}
    )
    assert set(approved) == THIN_GROUPS
    for group in THIN_GROUPS:
        assert approved[group] == 10, group
        assert existing[group] + approved[group] >= 10, group


def test_cards_file_has_unique_ids():
    ids = [r["card_id"] for r in _read(CARDS)]
    assert len(ids) == len(set(ids))


def test_approved_cards_are_not_near_duplicates_of_pending_cards():
    pending = [
        Item(r["card_id"], normalize(r["scenario"]))
        for r in _read(CARDS)
        if r["review_status"] == "pending_review"
    ]
    approved = [Item(r["card_id"], normalize(r["scenario"])) for r in _read(APPROVED)]
    assert cross_near_duplicates(approved, pending, threshold=0.8) == []
