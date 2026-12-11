"""Tests for grouping similar message templates."""

import pytest

from app.clustering.agglomerative import cluster_texts

KITCHEN = "Failed to load products for category kitchen: database connection timeout"
SHOES = "Failed to load products for category shoes: database connection timeout"
UPLOAD = "Upload failed after <NUM> attempts: storage endpoint unreachable"


def test_no_texts_and_one_text() -> None:
    assert cluster_texts([]) == []
    assert cluster_texts([KITCHEN]) == [0]


def test_messages_that_differ_in_one_word_share_a_cluster() -> None:
    assert cluster_texts([KITCHEN, SHOES, UPLOAD]) == [0, 0, 1]


def test_unrelated_messages_stay_apart() -> None:
    assert cluster_texts([KITCHEN, UPLOAD]) == [0, 1]


def test_the_threshold_controls_how_much_is_merged() -> None:
    texts = [KITCHEN, SHOES, UPLOAD]

    assert cluster_texts(texts, distance_threshold=0.05) == [0, 1, 2]  # almost nothing merges
    assert cluster_texts(texts, distance_threshold=2.0) == [0, 0, 0]  # everything merges


def test_placeholders_do_not_count_as_words() -> None:
    assert cluster_texts(["Timeout after <NUM> ms", "Timeout after <VAL> ms"]) == [0, 0]


def test_texts_without_any_words_stay_alone() -> None:
    assert cluster_texts(["<NUM>", "<VAL>"]) == [0, 1]


def test_cluster_numbers_follow_the_first_appearance() -> None:
    assert cluster_texts([UPLOAD, KITCHEN, SHOES]) == [0, 1, 1]


@pytest.mark.parametrize("threshold", [0, -1])
def test_a_threshold_of_zero_or_less_is_rejected(threshold: float) -> None:
    with pytest.raises(ValueError, match="distance_threshold"):
        cluster_texts([KITCHEN, SHOES], distance_threshold=threshold)


def test_the_result_is_repeatable() -> None:
    texts = [KITCHEN, SHOES, UPLOAD]

    assert cluster_texts(texts) == cluster_texts(texts)
