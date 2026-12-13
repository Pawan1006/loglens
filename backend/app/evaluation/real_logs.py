"""Convert two public log formats (from Loghub) into LogLens JSON Lines, with an answer key.

Why this exists: to check LogLens on real logs we need real data, but two of the formats are
not plain application logs:

  - OpenStack: every line starts with the name of the log file it came from (for example
    "nova-api.log.2017-05-14_21:27:04"). That name is the service, so we move it into a field.
  - BGL (a supercomputer): the first column says whether the line is an alert. That label is the
    ANSWER, so it must never reach LogLens. We write it to a separate answer key instead.

The functions here only read and write files. They never call LogLens.
"""

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

# Every id in these logs (VM instances, requests) is a UUID.
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")

# --- OpenStack ---------------------------------------------------------------------------------

# nova-api.log.2017-05-14_21:27:04 2017-05-14 19:39:01.445 25746 INFO nova.osapi [req-...] text
OPENSTACK_LINE = re.compile(
    r"^(?P<file>\S+)\s+(?P<time>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d+)\s+\d+\s+"
    r"(?P<level>[A-Z]+)\s+(?P<logger>\S+)\s+(?P<rest>.*)$"
)

# [req-<uuid> <user> <project> - - -]: the request id is the trace id, the rest is noise.
REQUEST_BRACKET = re.compile(r"\[(?P<id>req-[0-9a-f\-]+)[^\]]*\]\s*")

# Levels that say "something was not normal".
PROBLEM_LEVELS = {"WARNING", "ERROR", "CRITICAL"}


def parse_openstack_line(line: str) -> dict[str, Any] | None:
    """One OpenStack line as a LogLens record. None if the line has the wrong shape."""
    match = OPENSTACK_LINE.match(line)
    if match is None:
        return None

    rest = match["rest"]
    record: dict[str, Any] = {
        "timestamp": match["time"].replace(" ", "T") + "Z",
        "level": match["level"],
        # "nova-api.log.2017-05-14_21:27:04" -> "nova-api"
        "service": match["file"].split(".log", 1)[0],
    }
    request = REQUEST_BRACKET.search(rest)
    if request:
        record["trace_id"] = request["id"]
        rest = REQUEST_BRACKET.sub("", rest, count=1)
    record["message"] = f"{match['logger']} {rest}".rstrip()
    return record


def read_labeled_instances(path: Path) -> set[str]:
    """The VM instance ids named in OpenStack's anomaly_labels.txt."""
    return set(UUID.findall(path.read_text(encoding="utf-8", errors="replace")))


def convert_openstack(
    source: Path, target: Path, labeled_instances: set[str] | None = None
) -> dict[str, Any]:
    """Write the OpenStack log as JSON Lines. Returns the facts about it (the answer key).

    For every labeled instance the key holds the first and last time its id appears, how many
    lines mention it, and the minutes in which a line about it was a warning or an error.
    """
    labeled = labeled_instances or set()
    levels: Counter[str] = Counter()
    services: Counter[str] = Counter()
    instances: dict[str, dict[str, Any]] = {}
    lines = converted = 0
    first: str | None = None
    last: str | None = None

    with (
        source.open(encoding="utf-8", errors="replace") as reader,
        target.open("w", encoding="utf-8") as writer,
    ):
        for line in reader:
            if not line.strip():
                continue
            lines += 1
            record = parse_openstack_line(line.rstrip())
            if record is None:
                continue
            converted += 1
            writer.write(json.dumps(record, ensure_ascii=False) + "\n")

            stamp = record["timestamp"]
            first = stamp if first is None or stamp < first else first
            last = stamp if last is None or stamp > last else last
            levels[record["level"]] += 1
            services[record["service"]] += 1

            for found in set(UUID.findall(line)) & labeled:
                entry = instances.setdefault(
                    found, {"first": stamp, "last": stamp, "lines": 0, "problem_minutes": set()}
                )
                entry["first"] = min(entry["first"], stamp)
                entry["last"] = max(entry["last"], stamp)
                entry["lines"] += 1
                if record["level"] in PROBLEM_LEVELS:
                    entry["problem_minutes"].add(stamp[:16])

    for entry in instances.values():
        entry["problem_minutes"] = sorted(entry["problem_minutes"])

    return {
        "format": "openstack",
        "source": source.name,
        "lines_read": lines,
        "converted": converted,
        "skipped": lines - converted,
        "first_time": first,
        "last_time": last,
        "levels": dict(levels),
        "services": dict(services),
        "labeled_instances": sorted(labeled),
        "instances": instances,
    }


# --- BGL (Blue Gene/L) ---------------------------------------------------------------------------

# label epoch date node time node kind component level message
# -  1117838570 2005.06.03 R02-M1 2005-06-03-15.42.50.363779 R02-M1 RAS KERNEL INFO text
BGL_LINE = re.compile(
    r"^(?P<label>\S+)\s+\d+\s+\S+\s+(?P<node>\S+)\s+"
    r"(?P<time>\d{4}-\d{2}-\d{2}-\d{2}\.\d{2}\.\d{2}\.\d+)\s+\S+\s+\S+\s+"
    r"(?P<component>\S+)\s+(?P<level>\S+)\s*(?P<message>.*)$"
)

# BGL writes FAILURE where other systems write ERROR.
BGL_LEVELS = {"FAILURE": "ERROR"}


def bgl_timestamp(text: str) -> str:
    """'2005-06-03-15.42.50.363779' becomes '2005-06-03T15:42:50.363779Z'."""
    day, clock = text[:10], text[11:]
    return f"{day}T{clock.replace('.', ':', 2)}Z"


def parse_bgl_line(line: str) -> tuple[str, dict[str, Any]] | None:
    """One BGL line as (label, LogLens record). The label is "-" for a normal line."""
    match = BGL_LINE.match(line)
    if match is None:
        return None
    level = match["level"]
    record = {
        "timestamp": bgl_timestamp(match["time"]),
        "level": BGL_LEVELS.get(level, level),
        "service": match["component"],
        "node": match["node"],
        "message": match["message"],
    }
    return match["label"], record


def convert_bgl(source: Path, target: Path, limit: int | None = None) -> dict[str, Any]:
    """Write the first `limit` lines of the BGL log as JSON Lines, without the labels.

    Returns the answer key: the minutes (one-minute windows) that hold at least one alert line.
    """
    levels: Counter[str] = Counter()
    components: Counter[str] = Counter()
    alert_labels: Counter[str] = Counter()
    alert_minutes: set[str] = set()
    lines = converted = alerts = 0
    first: str | None = None
    last: str | None = None

    with (
        source.open(encoding="utf-8", errors="replace") as reader,
        target.open("w", encoding="utf-8") as writer,
    ):
        for line in reader:
            if limit is not None and lines >= limit:
                break
            if not line.strip():
                continue
            lines += 1
            parsed = parse_bgl_line(line.rstrip())
            if parsed is None:
                continue
            label, record = parsed
            converted += 1
            writer.write(json.dumps(record, ensure_ascii=False) + "\n")

            stamp = record["timestamp"]
            first = stamp if first is None or stamp < first else first
            last = stamp if last is None or stamp > last else last
            levels[record["level"]] += 1
            components[record["service"]] += 1
            if label != "-":
                alerts += 1
                alert_labels[label] += 1
                alert_minutes.add(stamp[:16])

    return {
        "format": "bgl",
        "source": source.name,
        "lines_read": lines,
        "converted": converted,
        "skipped": lines - converted,
        "first_time": first,
        "last_time": last,
        "levels": dict(levels),
        "components": dict(components),
        "alert_lines": alerts,
        "alert_labels": dict(alert_labels.most_common(15)),
        "alert_minutes": sorted(alert_minutes),
    }
