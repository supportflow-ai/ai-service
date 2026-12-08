import pytest

from training.data_pipeline.legacy import (
    UnmappedLegacyValue,
    map_legacy_source,
    map_legacy_split,
)
from training.data_pipeline.schema import Source, Split


@pytest.mark.parametrize(
    ("value", "expected"),
    [("real", Source.REAL), ("surveyed", Source.SURVEYED), ("synthetic", Source.SYNTHETIC)],
)
def test_confirmed_sources_keep_their_meaning(value, expected):
    assert map_legacy_source(value) is expected


def test_confirmed_train_split_keeps_its_meaning():
    assert map_legacy_split("train") is Split.TRAIN


def test_public_is_not_guessed_as_public_translated():
    with pytest.raises(UnmappedLegacyValue, match="public_translated") as info:
        map_legacy_source("public")
    assert "bản đã dịch" in str(info.value)


def test_dev_is_not_guessed_as_validation():
    with pytest.raises(UnmappedLegacyValue, match="validation của schema mới chỉ nhận gold"):
        map_legacy_split("dev")


def test_gold_is_not_guessed_as_a_split():
    with pytest.raises(UnmappedLegacyValue, match="không cho biết"):
        map_legacy_split("gold")


@pytest.mark.parametrize("value", ["translated", "Train", ""])
def test_unknown_values_are_rejected_without_a_guess(value):
    with pytest.raises(UnmappedLegacyValue, match="không có ánh xạ đã xác nhận"):
        map_legacy_source(value)
    with pytest.raises(UnmappedLegacyValue, match="không có ánh xạ đã xác nhận"):
        map_legacy_split(value)
