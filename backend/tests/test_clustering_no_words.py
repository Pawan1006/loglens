"""Tests for texts that contain no words, which real logs have (found on the BGL log)."""

from app.clustering.agglomerative import cluster_texts


def test_texts_without_words_do_not_stop_the_clustering_of_the_others() -> None:
    texts = ["Payment gateway timeout", "<NUM>", "Payment gateway timeout again", "<VAL>"]

    # The two payment texts are alike; the two empty ones are each on their own.
    assert cluster_texts(texts) == [0, 1, 0, 2]


def test_one_text_with_words_among_empty_ones_is_still_clustered() -> None:
    assert cluster_texts(["<NUM>", "Disk is full", "<VAL>"]) == [0, 1, 2]


def test_symbols_and_digits_alone_count_as_no_words() -> None:
    texts = ["Disk is full", "12345 ---", "Disk is full again"]

    labels = cluster_texts(texts)

    assert labels[0] == labels[2]
    assert labels[1] not in (labels[0], labels[2])
