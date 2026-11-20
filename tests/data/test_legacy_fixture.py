"""Fixture smoke cho giá trị cũ (public, dev, gold). Không thuộc dataset chính thức.

Quyết định 2026-11-20: loại ba giá trị cũ khỏi dataset chính thức, giữ làm fixture smoke.
Không gán lại thành gold nếu không có bằng chứng gán độc lập và phân xử.
"""

from pathlib import Path

import pytest

from training.data_pipeline import pipeline
from training.data_pipeline.legacy import UnmappedLegacyValue, map_legacy_source, map_legacy_split
from training.data_pipeline.store import read_jsonl

FIXTURE = Path(__file__).parent / "fixtures" / "fixture_legacy_values.jsonl"


def test_fixture_has_one_row_per_legacy_value():
    rows = read_jsonl(FIXTURE)
    assert [r["source"] for r in rows] == ["public", "real", "real"]
    assert [r["split"] for r in rows] == ["train", "dev", "gold"]


def test_legacy_values_are_refused_by_the_mapping():
    with pytest.raises(UnmappedLegacyValue):
        map_legacy_source("public")
    with pytest.raises(UnmappedLegacyValue):
        map_legacy_split("dev")
    with pytest.raises(UnmappedLegacyValue):
        map_legacy_split("gold")


def test_legacy_rows_never_enter_the_official_pipeline():
    rows = read_jsonl(FIXTURE)
    valid, rejected = pipeline._validated(rows)
    assert valid == []
    assert len(rejected) == len(rows)
