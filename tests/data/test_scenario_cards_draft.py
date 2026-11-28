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
DRAFT = TEMPLATES / "scenario_cards_challenge_draft.csv"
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


def test_draft_schema_matches_cards_plus_review_status():
    cards_header = next(csv.reader(CARDS.open(encoding="utf-8", newline="")))
    draft_header = next(csv.reader(DRAFT.open(encoding="utf-8", newline="")))
    assert draft_header == cards_header + ["review_status"]


def test_every_draft_row_is_pending_review_and_valid():
    rows = _read(DRAFT)
    assert rows, "bản nháp không có thẻ nào"
    categories = {c.value for c in Category}
    for row in rows:
        assert row["review_status"] == "pending_review", row["card_id"]
        assert row["category_expected"] in categories, row["card_id"]
        assert row["variation_focus"] in FOCUS_TO_CHALLENGE, row["card_id"]
        assert row["split_group_id"] == row["card_id"], row["card_id"]
        for column, allowed in ENUMS.items():
            assert row[column] in allowed, (row["card_id"], column, row[column])


def test_each_thin_group_gets_ten_drafts_so_total_reaches_at_least_ten():
    rows = _read(DRAFT)
    drafted = collections.Counter(r["variation_focus"] for r in rows)
    existing = collections.Counter(r["variation_focus"] for r in _read(CARDS))
    assert set(drafted) == THIN_GROUPS
    for group in THIN_GROUPS:
        assert drafted[group] == 10, group
        assert existing[group] + drafted[group] >= 10, group


def test_draft_ids_do_not_collide_and_scenario_cards_is_untouched():
    existing_ids = {r["card_id"] for r in _read(CARDS)}
    draft_ids = [r["card_id"] for r in _read(DRAFT)]
    assert len(draft_ids) == len(set(draft_ids))
    assert not existing_ids & set(draft_ids)
    assert len(existing_ids) == 118  # bộ đang dùng không đổi, test_templates kiểm tiếp


def test_draft_is_not_a_near_duplicate_of_existing_cards():
    existing = [Item(r["card_id"], normalize(r["scenario"])) for r in _read(CARDS)]
    drafts = [Item(r["card_id"], normalize(r["scenario"])) for r in _read(DRAFT)]
    assert cross_near_duplicates(drafts, existing, threshold=0.8) == []
