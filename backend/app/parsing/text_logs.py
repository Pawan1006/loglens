"""Reader for plain-text logs.

A text log has no fixed structure, so we know a few common "line styles". We look at the
start of the file, pick the style that fits best, and parse every line with it.

A line that does not start a new record (a stack trace line, for example) is added to the
message of the record before it.
"""

import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from itertools import chain, islice
from pathlib import Path
from typing import Any

from app.parsing.format_detection import FormatDetection
from app.parsing.records import ParseProblem, RawRecord, make_problem

# How many lines we look at to choose the line style.
SAMPLE_LINES = 200

# A style is chosen if at least this share of the sampled lines starts a record...
MIN_START_SHARE = 0.2

# ...or if at least this many lines start a record. This second rule is for logs with long
# stack traces, where records are only a small share of all the lines.
MIN_START_LINES = 5

# A message (with all its continuation lines) is never allowed to grow beyond this.
MAX_MESSAGE_CHARS = 20_000

# --- Pieces of the patterns -------------------------------------------------------------

# 2026-01-01 12:00:00 | 2026-01-01T12:00:00Z | 2026-01-01 12:00:00,123 | ...+05:30
TIMESTAMP_ISO = r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:\s?(?:Z|[+-]\d{2}:?\d{2}))?"

# An ISO-style line: an optional "[", the timestamp, an optional "]", separators, the rest.
ISO_START = re.compile(rf"^\[?(?P<timestamp>{TIMESTAMP_ISO})\]?[\s|,;-]*(?P<rest>.*)$")

# Jan  1 12:00:00 host app[123]: message
SYSLOG_START = re.compile(
    r"^(?P<timestamp>(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{1,2}\s+"
    r"\d{2}:\d{2}:\d{2})\s+(?P<host>\S+)\s+(?P<rest>.*)$"
)
SYSLOG_PROGRAM = re.compile(r"^(?P<service>[^\s:\[]+)(?:\[(?P<pid>\d+)\])?:\s*(?P<message>.*)$")

# 2026-01-01T12:00:00+00:00 host app[123]: message
# The modern syslog layout (rsyslog, journald forwarding). Here the part after the timestamp is
# only read as syslog when the process id in square brackets is there, because "host app:" alone
# looks too much like an ordinary sentence ("Retry attempt: 3").
SYSLOG_AFTER_ISO = re.compile(
    r"^(?P<host>[^\s:\[\]]+)\s+(?P<service>[^\s:\[\]]+)\[(?P<pid>\d+)\]:\s*(?P<message>.*)$"
)

# [Thu Jun 09 06:07:04 2005] [notice] message            (Apache 2.2 error log)
# [Fri Sep 09 10:42:29.902022 2011] [core:error] message  (Apache 2.4: [module:level])
APACHE_START = re.compile(
    r"^\[(?P<timestamp>(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+"
    r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{1,2}\s+"
    r"\d{2}:\d{2}:\d{2}(?:\.\d+)?\s+\d{4})\]\s*(?P<rest>.*)$"
)
# The level comes next. In 2.4 the part before the colon is the module that wrote the line.
APACHE_LEVEL = re.compile(r"^\[(?:(?P<module>[\w.\-]+):)?(?P<level>[A-Za-z]+)\]\s*")

# A level is written in capitals ("ERROR"), or in brackets in any case ("[error]").
# Without this rule, a message that starts with the word "Error" would be misread as a level.
LEVEL_WORDS = "TRACE|DEBUG|INFO|NOTICE|WARNING|WARN|ERROR|ERR|CRITICAL|CRIT|FATAL|SEVERE|PANIC"
LEVEL = re.compile(
    rf"^(?:\[(?i:(?P<bracketed>{LEVEL_WORDS}))\]|(?P<bare>{LEVEL_WORDS})(?![A-Za-z0-9_]))"
)

# One separator character (and the spaces around it) between the parts of a line.
SEPARATOR = re.compile(r"^\s*[|:\-]?\s*")

# The three ways we recognise a service or logger name:
SERVICE_BRACKET = re.compile(r"^\[(?P<service>[^\[\]\s]+)\]\s*")  # [db]
SERVICE_PIPE = re.compile(r"^(?P<service>[^\s|\[\]=]+)\s+\|\s+")  # db | message
SERVICE_COLON = re.compile(  # db: message   or   app.db: message
    r"^(?P<service>[a-z][a-z0-9_\-]*|[A-Za-z_][\w\-]*(?:\.[\w\-]+)+):\s+"
)

# Ordinary words that often come before a colon in a message. They are not service names.
NOT_SERVICE_WORDS = {
    "error", "errors", "failed", "failure", "warning", "warn", "exception", "reason",
    "caused", "cause", "note", "status", "result", "info", "debug", "fatal", "critical",
}  # fmt: skip

# key=value pairs right after the header, e.g.  trace_id=abc123 user="jane doe"
KEY_VALUE = re.compile(r'^(?P<key>[A-Za-z_][\w.\-]*)=(?P<value>"[^"]*"|\S+)\s*')


# "ingest.Reader - message": a dotted logger name followed by " - ". The dot is required, so
# an ordinary message such as "Retry - giving up" is not mistaken for a logger.
LOGGER_DASH = re.compile(r"^(?P<logger>[A-Za-z_][\w\-]*(?:\.[\w\-]+)+)\s+-\s+")

# --- Parsing one line --------------------------------------------------------------------


def strip_separator(text: str) -> str:
    """Remove one separator (like '|', ':' or '-') and the spaces around it from the start."""
    return SEPARATOR.sub("", text, count=1)


def split_syslog_message(message: str) -> dict[str, Any]:
    """Read a level word at the start of a syslog message ("ERROR: ...", "[error] ...").

    Syslog has no level field, but many programs write the level at the start of their message.
    Returns the message (without the level word) and, when there was one, the level.
    """
    fields: dict[str, Any] = {}
    text = message.strip()
    level = LEVEL.match(text)
    if level:
        fields["level"] = level["bracketed"] or level["bare"]  # one of the two groups matched
        text = strip_separator(text[level.end() :])
    fields["message"] = text
    return fields


def take_service(text: str) -> tuple[str | None, str]:
    """Look for a service or logger name at the start. Returns (name or None, remaining text)."""
    match = SERVICE_BRACKET.match(text)
    if match:
        return match["service"], strip_separator(text[match.end() :])

    match = SERVICE_PIPE.match(text)
    if match:
        return match["service"], text[match.end() :]

    match = SERVICE_COLON.match(text)
    if match and match["service"].lower() not in NOT_SERVICE_WORDS:
        return match["service"], text[match.end() :]

    return None, text


def parse_header(rest: str) -> dict[str, Any]:
    """Split what follows the timestamp into level, service, key=value pairs and message."""
    fields: dict[str, Any] = {}
    remaining = rest.strip()

    level = LEVEL.match(remaining)
    if level:
        fields["level"] = level["bracketed"] or level["bare"]  # one of the two groups matched
        remaining = strip_separator(remaining[level.end() :])

    service, remaining = take_service(remaining)

    # "[worker-1] ingest.Reader - message": the logger names the code that wrote the line, so
    # it is the better service. A name found before it (the thread) is kept as its own field.
    logger = LOGGER_DASH.match(remaining)
    if logger:
        if service:
            fields["thread"] = service
        service = logger["logger"]
        remaining = remaining[logger.end() :]

    if service:
        fields["service"] = service

    # Pairs like trace_id=abc123 become fields of their own.
    while True:
        pair = KEY_VALUE.match(remaining)
        if pair is None:
            break
        fields.setdefault(pair["key"], pair["value"].strip('"'))
        remaining = remaining[pair.end() :]

    fields["message"] = remaining.strip()
    return fields


def parse_iso_line(text: str) -> dict[str, Any] | None:
    """Parse a line that starts with an ISO-style timestamp. None if it does not."""
    match = ISO_START.match(text)
    if match is None:
        return None
    fields: dict[str, Any] = {"timestamp": match["timestamp"]}

    # "host program[pid]: message" is the modern syslog layout. A line that starts with a level
    # word ("INFO worker[3]: started") is an ordinary application line, not syslog.
    syslog = SYSLOG_AFTER_ISO.match(match["rest"])
    if syslog and LEVEL.match(match["rest"]) is None:
        fields["host"] = syslog["host"]
        fields["service"] = syslog["service"]
        fields["pid"] = syslog["pid"]
        fields.update(split_syslog_message(syslog["message"]))
        return fields

    fields.update(parse_header(match["rest"]))
    return fields


def parse_apache_line(text: str) -> dict[str, Any] | None:
    """Parse a line of the Apache error log. None if it is not one."""
    match = APACHE_START.match(text)
    if match is None:
        return None

    fields: dict[str, Any] = {"timestamp": match["timestamp"]}
    rest = match["rest"]
    # The log never names a program, so the module (2.4) or "apache" is the service.
    service = "apache"
    level = APACHE_LEVEL.match(rest)
    if level:
        fields["level"] = level["level"]
        service = level["module"] or service
        rest = rest[level.end() :]
    fields["service"] = service
    fields["message"] = rest.strip()
    return fields


def parse_syslog_line(text: str) -> dict[str, Any] | None:
    """Parse a syslog-style line. None if it is not one."""
    match = SYSLOG_START.match(text)
    if match is None:
        return None

    fields: dict[str, Any] = {"timestamp": match["timestamp"], "host": match["host"]}
    program = SYSLOG_PROGRAM.match(match["rest"])
    if program:
        fields["service"] = program["service"]
        if program["pid"]:
            fields["pid"] = program["pid"]
        fields.update(split_syslog_message(program["message"]))
    else:
        fields["message"] = match["rest"].strip()
    return fields


# --- Choosing a line style -----------------------------------------------------------------


@dataclass(frozen=True)
class LineStyle:
    """A way of writing log lines, with a function that parses a line written that way."""

    name: str
    parse: Callable[[str], dict[str, Any] | None]  # None means "this line does not start a record"


STYLES = (
    LineStyle("iso", parse_iso_line),
    LineStyle("syslog", parse_syslog_line),
    LineStyle("apache", parse_apache_line),
)


def detect_line_style(lines: list[str]) -> LineStyle | None:
    """Pick the style that starts the most records in the sample. None if nothing fits."""
    non_empty = [line.rstrip() for line in lines if line.strip()]
    if not non_empty:
        return None

    best: LineStyle | None = None
    best_count = 0
    for style in STYLES:
        count = sum(1 for line in non_empty if style.parse(line) is not None)
        if count > best_count:
            best, best_count = style, count

    if best is None:
        return None

    share = best_count / len(non_empty)
    if share < MIN_START_SHARE and best_count < MIN_START_LINES:
        return None
    return best


# --- Reading a whole text log -----------------------------------------------------------------


def add_continuation(fields: dict[str, Any], text: str) -> None:
    """Add a continuation line (a stack trace line, say) to the message of a record."""
    message = fields["message"]
    if len(message) + len(text) + 1 > MAX_MESSAGE_CHARS:
        fields["message_truncated"] = True
        return
    fields["message"] = message + "\n" + text


def read_text(stream: Iterable[str]) -> Iterator[RawRecord | ParseProblem]:
    """Read a plain-text log. Lines that continue a record are joined to it."""
    lines = iter(stream)

    # Look at the first lines to choose the style, then read everything, sample included.
    sample = list(islice(lines, SAMPLE_LINES))
    style = detect_line_style(sample)

    pending: dict[str, Any] | None = None  # the record we are building
    pending_number = 0

    for line_number, raw_line in enumerate(chain(sample, lines), start=1):
        text = raw_line.rstrip()  # remove the line break; leading spaces (indentation) stay
        if not text.strip():
            continue  # blank lines are skipped but still counted in the line numbers

        fields = style.parse(text) if style else None

        if fields is not None:
            # A new record starts, so the one we were building is finished.
            if pending is not None:
                yield RawRecord(pending_number, pending)
            pending, pending_number = fields, line_number
        elif pending is not None:
            add_continuation(pending, text)
        else:
            yield make_problem(
                line_number, "No recognizable timestamp at the start of the line.", text
            )

    if pending is not None:
        yield RawRecord(pending_number, pending)


def read_text_file(path: Path, detection: FormatDetection) -> Iterator[RawRecord | ParseProblem]:
    """Read a plain-text log file, using the encoding found by format detection."""
    with path.open("r", encoding=detection.encoding, errors="replace") as stream:
        yield from read_text(stream)
