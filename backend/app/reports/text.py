"""Wording and small helpers shared by the report renderers."""

from datetime import UTC, datetime

# The tables in a report show at most this many rows, so a huge log stays readable.
MAX_TABLE_ROWS = 60

# The same words as frontend/src/lib/signals.ts.
SIGNAL_LABELS = {
    "trace_first": "First to fail in the failing traces",
    "earliest_onset": "Earliest to show trouble",
    "detector_flagged": "Flagged by the anomaly detector",
}

# What every report says about its own limits. Keep these honest.
LIMITATIONS = [
    (
        "The ranking is a set of hypotheses based on patterns in the logs (who failed first, "
        "the order in traces, when anomalies started). It is not proof of a cause."
    ),
    (
        "Only the uploaded logs were analyzed. A service that did not log, or logs that were "
        "not uploaded, cannot show up here."
    ),
    (
        "Anomalies are found with statistics on time windows. Short or slow problems can be "
        "missed, and unusual but harmless activity can be flagged."
    ),
    (
        "Times are shown in UTC. If the source time zone given at upload was wrong, every time "
        "shifts by the same amount."
    ),
    (
        "Common secrets (such as emails, IP addresses and tokens) were replaced before the logs "
        "were stored, but this works by patterns and can miss some. Treat this report as sensitive."
    ),
    (
        "An AI-written paragraph, if present, was produced by a local model from the evidence. "
        "It may be wrong; the evidence is the source of truth."
    ),
]


def signal_label(signal: str) -> str:
    """A readable name for a signal. Unknown signals are shown as they are."""
    return SIGNAL_LABELS.get(signal, signal)


def is_llama_model(model: str) -> bool:
    """True for a Llama model. The Llama license asks us to say "Built with Llama"."""
    return "llama" in model.lower()


def format_time(value: datetime) -> str:
    """A date as text in UTC with seconds, for example "2026-03-01 10:05:06 UTC"."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)  # the database stores UTC
    return value.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")


def format_count(value: float) -> str:
    """Whole numbers as they are, others with one decimal."""
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.1f}"


def plural(count: int, one: str, many: str) -> str:
    """ "1 anomaly" or "4 anomalies"."""
    return f"{count} {one if count == 1 else many}"
