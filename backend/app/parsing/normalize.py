"""Turn raw records into normalized entries: one standard shape for every log format.

Pure functions: no database, no web code. The caller gives us the timezone to assume for
timestamps that have none, and a reference time (normally the upload time) that we use to
guess the missing year of syslog timestamps.
"""

import json
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.parsing.records import NormalizedEntry, ParseProblem, RawRecord, make_problem
from app.parsing.redaction import REDACTED_SECRET, is_secret_key, redact_text

# --- Limits (they protect the database from huge values) -------------------------------------

DEFAULT_SERVICE = "unknown"
MAX_MESSAGE_CHARS = 20_000
MAX_SERVICE_CHARS = 100  # the log_entries column holds 100 characters
MAX_TRACE_ID_CHARS = 100
MAX_EXTRA_FIELDS = 50
MAX_EXTRA_VALUE_CHARS = 500

# A timestamp outside this window is rejected as nonsense (epoch zero, compact numbers, ...).
EARLIEST = datetime(1990, 1, 1, tzinfo=UTC)
LATEST = datetime(2100, 1, 1, tzinfo=UTC)

# --- Names a field is commonly called (the first one found wins) ----------------------------
# Keys are compared in a canonical form: lower case, with spaces, dots and dashes as "_".

TIMESTAMP_ALIASES = (
    "timestamp", "@timestamp", "time", "ts", "datetime", "date_time", "asctime",
    "event_time", "eventtime", "log_time", "logtime", "created_at", "created", "date",
)  # fmt: skip
LEVEL_ALIASES = (
    "level", "severity", "log_level", "loglevel", "levelname", "lvl", "severity_text",
)  # fmt: skip
SERVICE_ALIASES = (
    "service", "service_name", "svc", "app", "app_name", "application", "component",
    "logger", "logger_name", "module", "source", "program",
)  # fmt: skip
MESSAGE_ALIASES = ("message", "msg", "log", "text", "event", "body", "description")
TRACE_ALIASES = (
    "trace_id", "traceid", "trace", "request_id", "requestid", "req_id",
    "correlation_id", "correlationid", "x_request_id", "x_correlation_id",
)  # fmt: skip

# --- Levels ---------------------------------------------------------------------------------

LEVEL_MAP = {
    "TRACE": "DEBUG",
    "DEBUG": "DEBUG",
    "VERBOSE": "DEBUG",
    "FINE": "DEBUG",
    "FINER": "DEBUG",
    "FINEST": "DEBUG",
    "INFO": "INFO",
    "INFORMATION": "INFO",
    "INFORMATIONAL": "INFO",
    "NOTICE": "INFO",
    "WARN": "WARNING",
    "WARNING": "WARNING",
    "ERROR": "ERROR",
    "ERR": "ERROR",
    "SEVERE": "ERROR",
    "CRITICAL": "CRITICAL",
    "CRIT": "CRITICAL",
    "FATAL": "CRITICAL",
    "EMERG": "CRITICAL",
    "EMERGENCY": "CRITICAL",
    "ALERT": "CRITICAL",
    "PANIC": "CRITICAL",
}

# --- Patterns used for timestamps --------------------------------------------------------------

# A number written as text, 9 to 19 digits long: an epoch timestamp.
EPOCH_TEXT = re.compile(r"^\d{9,19}(?:\.\d+)?$")

# Jan  1 12:00:00   (syslog: no year)
SYSLOG_TIMESTAMP = re.compile(
    r"^(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{1,2}\s+\d{2}:\d{2}:\d{2}$"
)

# Small repairs that let Python's ISO parser read more variations:
COMMA_FRACTION = re.compile(r"(\d{2}:\d{2}:\d{2}),(\d+)")  # 12:00:00,123  ->  12:00:00.123
LONG_FRACTION = re.compile(r"(\.\d{6})\d+")  # keep only 6 fraction digits (microseconds)
SPACE_BEFORE_OFFSET = re.compile(r"\s+(?=(?:Z|[+-]\d{2}:?\d{2})$)")  # "12:00:00 +05:30"

# Other formats we know, tried when the ISO parser gives up.
STRPTIME_FORMATS = (
    "%Y/%m/%d %H:%M:%S",  # 2026/01/01 12:00:00
    "%d/%b/%Y:%H:%M:%S %z",  # 10/Oct/2025:13:55:36 -0700 (web server logs)
    "%a %b %d %H:%M:%S.%f %Y",  # Fri Sep 09 10:42:29.902022 2011 (Apache 2.4 error log)
    "%a %b %d %H:%M:%S %Y",  # Thu Jan  1 12:00:00 2026
)


@dataclass
class SyslogYear:
    """Which year a syslog file is in, remembered while its lines go by (they do not say)."""

    year: int | None = None  # None until the first line has been read
    month: int | None = None  # the month of the most recent line


@dataclass(frozen=True)
class NormalizeContext:
    """What the normalizer needs to know about the upload."""

    zone: ZoneInfo  # the timezone to assume for timestamps that have none
    reference_time: datetime  # normally the upload time (aware, UTC); used for syslog years
    # One context is used for one file, so this follows that file's year (see below).
    years: SyslogYear = field(default_factory=SyslogYear, compare=False)


def make_context(source_timezone: str, reference_time: datetime) -> NormalizeContext:
    """Create a context. Raises ValueError if reference_time has no timezone."""
    if reference_time.tzinfo is None:
        raise ValueError("reference_time must be timezone-aware.")
    return NormalizeContext(
        zone=ZoneInfo(source_timezone),
        reference_time=reference_time.astimezone(UTC),
    )


# --- Levels ------------------------------------------------------------------------------------


def normalize_level(value: Any) -> str:
    """Map whatever the log says ("warn", "[Error]", "Information") to a standard level."""
    if not isinstance(value, str):
        # Numbers are ambiguous: 30 means INFO in one logging library and WARNING in another.
        return "UNKNOWN"
    word = value.strip().strip("[]()").strip().upper()
    return LEVEL_MAP.get(word, "UNKNOWN")


# --- Timestamps --------------------------------------------------------------------------------


def from_epoch(number: float) -> datetime | None:
    """Convert an epoch number to a UTC datetime, guessing the unit from its size."""
    seconds = number
    if number >= 1e17:  # nanoseconds (about 1.7e18 today)
        seconds = number / 1e9
    elif number >= 1e14:  # microseconds (about 1.7e15)
        seconds = number / 1e6
    elif number >= 1e11:  # milliseconds (about 1.7e12)
        seconds = number / 1e3

    try:
        return datetime.fromtimestamp(seconds, UTC)
    except (OverflowError, OSError, ValueError):
        return None


def parse_text_timestamp(text: str, zone: ZoneInfo) -> datetime | None:
    """Parse a timestamp written as text. A time without a zone is read in the given zone."""
    cleaned = COMMA_FRACTION.sub(r"\1.\2", text)
    cleaned = SPACE_BEFORE_OFFSET.sub("", cleaned)
    cleaned = LONG_FRACTION.sub(r"\1", cleaned)

    parsed: datetime | None
    try:
        parsed = datetime.fromisoformat(cleaned)
    except ValueError:
        parsed = None
        for pattern in STRPTIME_FORMATS:
            try:
                parsed = datetime.strptime(text, pattern)
                break
            except ValueError:
                continue
    if parsed is None:
        return None

    if parsed.tzinfo is None:  # no zone in the text, so use the upload's source timezone
        parsed = parsed.replace(tzinfo=zone)
    return parsed.astimezone(UTC)


def first_syslog_year(text: str, context: NormalizeContext) -> int | None:
    """The year of the first line of a file: the latest year in which it is not in the future."""
    reference_year = context.reference_time.year
    for year in (reference_year, reference_year - 1):
        try:
            naive = datetime.strptime(f"{year} {text}", "%Y %b %d %H:%M:%S")
        except ValueError:  # for example "Feb 29" in a year that is not a leap year
            continue

        result = naive.replace(tzinfo=context.zone).astimezone(UTC)
        # A log line cannot be from the future. If it would be, it belongs to the year before.
        if result <= context.reference_time + timedelta(days=1):
            return year
    return None


def parse_syslog_timestamp(text: str, context: NormalizeContext) -> datetime | None:
    """Parse "Jan  1 12:00:00": syslog does not write the year, so we have to work it out.

    The first line of a file gets the latest year in which it is not in the future. The lines
    after it stay in that year, so a whole file is never split across two years. Only a large
    jump in the month changes this: December followed by January means a new year has begun,
    and January followed by December is an old line that arrived late (the year before).
    """
    try:
        # 2000 is a leap year, so this only reads the month and rejects impossible dates.
        month = datetime.strptime(f"2000 {text}", "%Y %b %d %H:%M:%S").month
    except ValueError:
        return None

    tracker = context.years
    if tracker.year is None or tracker.month is None:
        first = first_syslog_year(text, context)
        if first is None:
            return None
        tracker.year, tracker.month = first, month
        year = first
    else:
        year = tracker.year
        jump = month - tracker.month
        if jump < -6:  # for example December, then January
            year += 1
            tracker.year, tracker.month = year, month
        elif jump > 6:  # for example January, then December: a late line from the year before
            year -= 1
        else:
            tracker.month = month

    try:
        naive = datetime.strptime(f"{year} {text}", "%Y %b %d %H:%M:%S")
    except ValueError:  # "Feb 29" in a year that is not a leap year
        return None
    return naive.replace(tzinfo=context.zone).astimezone(UTC)


def convert_timestamp(value: Any, context: NormalizeContext) -> datetime | None:
    """Convert any supported timestamp value to UTC, without the plausibility check."""
    if isinstance(value, bool):  # True is an int in Python, but it is not a time
        return None

    if isinstance(value, int | float):
        try:
            return from_epoch(float(value))
        except OverflowError:  # an absurdly large integer
            return None

    if not isinstance(value, str):
        return None

    text = value.strip()
    if EPOCH_TEXT.match(text):
        return from_epoch(float(text))
    if SYSLOG_TIMESTAMP.match(text):
        return parse_syslog_timestamp(text, context)
    return parse_text_timestamp(text, context.zone)


def parse_timestamp(value: Any, context: NormalizeContext) -> datetime | None:
    """Convert a timestamp value to a UTC datetime, or None if we cannot trust it."""
    result = convert_timestamp(value, context)
    if result is None or not EARLIEST <= result < LATEST:
        return None
    return result


# --- Fields ------------------------------------------------------------------------------------


def canonical_key(key: str) -> str:
    """'Log-Level' and 'log.level' both become 'log_level'."""
    return re.sub(r"[\s.\-]+", "_", key.strip().lower())


def flatten(fields: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    """Flatten nested objects: {"log": {"level": "x"}} becomes {"log_level": "x"}."""
    flat: dict[str, Any] = {}
    for key, value in fields.items():
        name = f"{prefix}{canonical_key(str(key))}"
        if isinstance(value, dict):
            flat.update(flatten(value, prefix=f"{name}_"))
        else:
            flat.setdefault(name, value)  # if two keys clash, the first one wins
    return flat


def find_field(flat: dict[str, Any], aliases: tuple[str, ...]) -> tuple[str, Any] | None:
    """Return (key, value) of the first alias that has a real value, or None."""
    for alias in aliases:
        value = flat.get(alias)
        if value is not None and value != "":
            return alias, value
    return None


def text_value(value: Any) -> str:
    """A value as text. Numbers and lists are written as JSON."""
    if isinstance(value, str):
        return value
    return json.dumps(value, default=str)


def clean_extra(flat: dict[str, Any], consumed: set[str]) -> dict[str, Any]:
    """The fields we did not use for the standard columns: redacted and limited in size."""
    extra: dict[str, Any] = {}
    for key, value in flat.items():
        if key in consumed or value is None or value == "":
            continue

        if len(extra) >= MAX_EXTRA_FIELDS:
            extra["extra_truncated"] = True
            break

        if is_secret_key(key):  # the field's NAME says "secret", so hide any value
            extra[key[:100]] = REDACTED_SECRET
        elif isinstance(value, bool | int | float):
            extra[key[:100]] = value
        else:  # text or a list: remove secrets first, then shorten
            extra[key[:100]] = redact_text(text_value(value))[:MAX_EXTRA_VALUE_CHARS]
    return extra


def describe(fields: dict[str, Any]) -> str:
    """The record as JSON text, for the sample stored with a problem."""
    return json.dumps(fields, default=str, ensure_ascii=False)


# --- Putting it together -----------------------------------------------------------------------


def normalize_record(
    record: RawRecord, context: NormalizeContext
) -> NormalizedEntry | ParseProblem:
    """Turn one raw record into a normalized entry, or a problem if it has no usable timestamp."""
    flat = flatten(record.fields)

    found = find_field(flat, TIMESTAMP_ALIASES)
    if found is None:
        return make_problem(
            record.line_number, "No timestamp field found.", describe(record.fields)
        )
    timestamp_key, raw_timestamp = found
    consumed = {timestamp_key}

    timestamp = parse_timestamp(raw_timestamp, context)
    if timestamp is None and "date" in flat and "time" in flat:
        # Some files keep the date and the time in two separate columns.
        timestamp = parse_timestamp(f"{flat['date']} {flat['time']}", context)
        consumed.update({"date", "time"})
    if timestamp is None:
        reason = f"Could not understand the timestamp {str(raw_timestamp)[:60]!r}."
        return make_problem(record.line_number, reason, describe(record.fields))

    level = "UNKNOWN"
    found = find_field(flat, LEVEL_ALIASES)
    if found:
        consumed.add(found[0])
        level = normalize_level(found[1])

    service = DEFAULT_SERVICE
    found = find_field(flat, SERVICE_ALIASES)
    if found:
        consumed.add(found[0])
        service = text_value(found[1]).strip()[:MAX_SERVICE_CHARS] or DEFAULT_SERVICE

    trace_id = None
    found = find_field(flat, TRACE_ALIASES)
    if found:
        consumed.add(found[0])
        trace_id = text_value(found[1]).strip()[:MAX_TRACE_ID_CHARS] or None

    message = ""
    found = find_field(flat, MESSAGE_ALIASES)
    if found:
        consumed.add(found[0])
        # Redact BEFORE the cut below, so a secret is never cut in half.
        message = redact_text(text_value(found[1]).rstrip())
    message_truncated = len(message) > MAX_MESSAGE_CHARS
    if message_truncated:
        message = message[:MAX_MESSAGE_CHARS]

    extra = clean_extra(flat, consumed)
    if message_truncated:
        extra["message_truncated"] = True

    return NormalizedEntry(
        line_number=record.line_number,
        timestamp=timestamp,
        level=level,
        service=service,
        message=message,
        trace_id=trace_id,
        extra=extra or None,
    )


def normalize_records(
    items: Iterable[RawRecord | ParseProblem], context: NormalizeContext
) -> Iterator[NormalizedEntry | ParseProblem]:
    """Normalize a stream of records. Problems from the readers are passed along unchanged."""
    for item in items:
        if isinstance(item, ParseProblem):
            yield item
        else:
            yield normalize_record(item, context)
