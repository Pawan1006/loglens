"""Group similar message templates into clusters (TF-IDF and agglomerative clustering).

Pure function: texts in, one cluster number per text out. No database here.
"""

import re

from sklearn.cluster import AgglomerativeClustering
from sklearn.feature_extraction.text import TfidfVectorizer

# Two groups are merged while their average cosine distance is below this value.
# 0 means identical words, 1 means no word in common. An untuned starting value.
DEFAULT_DISTANCE_THRESHOLD = 0.5

PLACEHOLDER = re.compile(r"<[A-Z]+>")  # <NUM>, <VAL>, <IP> ...


def prepare(text: str) -> str:
    """Drop the placeholders (they say nothing about the meaning) and lowercase the rest."""
    return PLACEHOLDER.sub(" ", text).lower()


def cluster_texts(
    texts: list[str], distance_threshold: float = DEFAULT_DISTANCE_THRESHOLD
) -> list[int]:
    """Return one cluster number per text. Similar texts get the same number.

    Numbers start at 0 and follow the order in which the clusters first appear.
    A text with no words in it (only placeholders, numbers or symbols) cannot be compared
    with anything, so it gets a cluster of its own.
    """
    if distance_threshold <= 0:
        raise ValueError("distance_threshold must be greater than 0.")
    if not texts:
        return []
    if len(texts) == 1:
        return [0]

    vectorizer = TfidfVectorizer(preprocessor=prepare, token_pattern=r"[A-Za-z]{2,}")
    try:
        matrix = vectorizer.fit_transform(texts)
    except ValueError:  # no words at all in any text (only placeholders): nothing to compare
        return list(range(len(texts)))

    # Cosine distance is undefined for a text without words (an all-zero row), so those texts
    # are set aside and only the others are clustered.
    with_words = [index for index, count in enumerate(matrix.getnnz(axis=1)) if count > 0]

    # One key per text: the same key means the same cluster.
    keys: list[tuple[str, int]] = [("alone", index) for index in range(len(texts))]
    if len(with_words) == 1:
        keys[with_words[0]] = ("words", 0)
    elif len(with_words) > 1:
        model = AgglomerativeClustering(
            n_clusters=None,
            distance_threshold=distance_threshold,
            metric="cosine",
            linkage="average",
        )
        raw_labels = model.fit_predict(matrix[with_words].toarray())
        for index, label in zip(with_words, raw_labels, strict=True):
            keys[index] = ("words", int(label))

    numbering: dict[tuple[str, int], int] = {}
    return [numbering.setdefault(key, len(numbering)) for key in keys]
