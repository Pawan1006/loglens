"""Command line tool that generates a synthetic log file.

Example (run from the project root):

    python datasets/generator/generate.py --scenario storage_outage --seed 42 --minutes 10 --rps 0.5 --out datasets/samples/storage_outage

This writes two files:
    storage_outage.log           the logs
    storage_outage.labels.json   the answer key (what is wrong and when)

Use --format to choose how the logs are written: jsonl, json, csv or plain_text.
Without --format, the shop system uses jsonl and the pipeline system uses plain_text.
"""

import argparse
import csv
import json
import random
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from incidents import SCENARIO_SYSTEMS, SCENARIOS, Incident, build_incident
from pipeline_traffic import generate_pipeline_logs
from traffic import generate_logs

# The formats we can write, and the file extension each one uses.
FORMATS = ["jsonl", "json", "csv", "plain_text"]
FILE_EXTENSIONS = {"jsonl": ".jsonl", "json": ".json", "csv": ".csv", "plain_text": ".log"}

# Every entry has these fields. Some systems add more (trace_id or thread).
STANDARD_FIELDS = ["timestamp", "level", "service", "message"]


def format_timestamp(moment: datetime) -> str:
    """Turn a datetime into text like 2026-03-01T10:00:03.482Z (used for JSON, CSV and labels)."""
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def default_format(system: str) -> str:
    """The format used when --format is not given."""
    return "jsonl" if system == "shop" else "plain_text"


def entry_for_file(entry: dict) -> dict:
    """Copy an entry and turn its timestamp into text, ready to be written to a file."""
    prepared = dict(entry)
    prepared["timestamp"] = format_timestamp(entry["timestamp"])
    return prepared


# ---------------------------------------------------------------------------
# The four writers. Each one takes the entries and a file path.
# ---------------------------------------------------------------------------


def write_jsonl(entries: list[dict], path: Path) -> None:
    """Write one JSON object per line (this format is called JSON Lines)."""
    with open(path, "w", encoding="utf-8", newline="\n") as file:
        for entry in entries:
            file.write(json.dumps(entry_for_file(entry)) + "\n")


def write_json_array(entries: list[dict], path: Path) -> None:
    """Write one big JSON array: [ {...}, {...}, ... ].

    We put one object on each line, so the file is still easy to read.
    """
    lines = [json.dumps(entry_for_file(entry)) for entry in entries]
    with open(path, "w", encoding="utf-8", newline="\n") as file:
        file.write("[\n")
        file.write(",\n".join(lines))
        file.write("\n]\n")


def write_csv(entries: list[dict], path: Path) -> None:
    """Write a CSV file with a header row.

    The csv module adds quotes around any text that contains a comma or a quote,
    so a message like  Parsed 10 records, 2 rejected  stays in one column.
    """
    # The standard columns first, then any extra ones (trace_id or thread).
    extra_columns = [key for key in entries[0] if key not in STANDARD_FIELDS]
    columns = STANDARD_FIELDS + extra_columns

    with open(path, "w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        for entry in entries:
            writer.writerow(entry_for_file(entry))


def format_plain_line(entry: dict) -> str:
    """Turn an entry into a plain text log line, in the style of many Java applications.

    Example:
        2026-03-01 10:00:03,482 WARNING [worker-2] ingest.Parser - Parsed 4821 records, 3 rejected

    Notes:
      - The timestamp has NO timezone. (The time is UTC, but the file does not say so.
        Real logs are often like this, and LogLens will have to cope with it.)
      - The [thread] part only appears if the entry has a thread.
      - Plain text drops other fields (such as trace_id), as many real text logs do.
    """
    moment = entry["timestamp"]
    timestamp = moment.strftime("%Y-%m-%d %H:%M:%S,") + f"{moment.microsecond // 1000:03d}"

    # Plain text calls warnings "WARNING". The shop system's JSON calls them "WARN".
    level = "WARNING" if entry["level"] == "WARN" else entry["level"]

    thread = f"[{entry['thread']}] " if "thread" in entry else ""
    return f"{timestamp} {level:<7} {thread}{entry['service']} - {entry['message']}"


def write_plain_text(entries: list[dict], path: Path) -> None:
    """Write one plain text line per log entry."""
    with open(path, "w", encoding="utf-8", newline="\n") as file:
        for entry in entries:
            file.write(format_plain_line(entry) + "\n")


# Choose the writer by format name.
WRITERS = {
    "jsonl": write_jsonl,
    "json": write_json_array,
    "csv": write_csv,
    "plain_text": write_plain_text,
}


# ---------------------------------------------------------------------------
# The answer key
# ---------------------------------------------------------------------------


def incident_to_label(incident: Incident) -> dict:
    """Turn an Incident into a dictionary for the labels file."""
    return {
        "name": incident.name,
        "description": incident.description,
        "root_cause_service": incident.root_cause_service,
        "root_cause_pattern": incident.root_cause_pattern,
        "affected_services": incident.affected_services,
        "start": format_timestamp(incident.start),
        "end": format_timestamp(incident.end),
    }


def build_labels(
    scenario: str,
    system: str,
    log_format: str,
    seed: int,
    start: datetime,
    minutes: int,
    rate: float,
    incident: Incident | None,
) -> dict:
    """Build the answer key. It lists every incident we injected (maybe none)."""
    incidents = []
    if incident is not None:
        incidents.append(incident_to_label(incident))

    return {
        "scenario": scenario,
        "system": system,
        "log_format": log_format,
        "timestamp_has_timezone": log_format != "plain_text",
        "seed": seed,
        "start": format_timestamp(start),
        "duration_minutes": minutes,
        "requests_per_second": rate,
        "incidents": incidents,
    }


def write_labels(path: Path, labels: dict) -> None:
    """Save the answer key as a JSON file."""
    with open(path, "w", encoding="utf-8", newline="\n") as file:
        json.dump(labels, file, indent=2)
        file.write("\n")


# ---------------------------------------------------------------------------
# Creating one dataset
# ---------------------------------------------------------------------------


def create_dataset(
    scenario: str,
    seed: int,
    minutes: int,
    rate: float,
    start: datetime,
    out_base: Path,
    log_format: str | None = None,
) -> dict:
    """Generate one dataset: a log file plus its labels file.

    out_base is the output path without an extension.
    Returns a dictionary describing what was created.
    """
    # Decide what goes wrong (if anything) in this scenario.
    incident = build_incident(scenario, start, minutes)

    # One random number generator, created from the seed, is used for everything.
    rng = random.Random(seed)

    # Each scenario belongs to one system. The system decides which logs are simulated.
    system = SCENARIO_SYSTEMS[scenario]
    if system == "shop":
        entries = generate_logs(rng, start, minutes, rate, incident)
    else:
        entries = generate_pipeline_logs(rng, start, minutes, rate, incident)

    # The format decides how the entries are written to the file.
    log_format = log_format or default_format(system)
    out_base.parent.mkdir(parents=True, exist_ok=True)
    logs_path = out_base.parent / f"{out_base.name}{FILE_EXTENSIONS[log_format]}"
    labels_path = out_base.parent / f"{out_base.name}.labels.json"

    WRITERS[log_format](entries, logs_path)
    labels = build_labels(scenario, system, log_format, seed, start, minutes, rate, incident)
    write_labels(labels_path, labels)

    return {
        "scenario": scenario,
        "system": system,
        "log_format": log_format,
        "entries": entries,
        "incident": incident,
        "logs_path": logs_path,
        "labels_path": labels_path,
    }


# ---------------------------------------------------------------------------
# The command line tool
# ---------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate a synthetic log file.")
    parser.add_argument("--scenario", choices=SCENARIOS, default="normal_baseline")
    parser.add_argument("--format", choices=FORMATS, default=None, help="how the logs are written")
    parser.add_argument("--seed", type=int, default=42, help="random seed (same seed = same file)")
    parser.add_argument("--minutes", type=int, default=60, help="how many minutes of logs")
    parser.add_argument(
        "--rps", type=float, default=2.0, help="average requests (or jobs) per second"
    )
    parser.add_argument("--start", default="2026-03-01T10:00:00Z", help="start time (UTC)")
    parser.add_argument("--out", required=True, help="output path without extension")
    args = parser.parse_args()

    start = datetime.fromisoformat(args.start)
    if start.tzinfo is None:
        start = start.replace(tzinfo=UTC)

    summary = create_dataset(
        args.scenario, args.seed, args.minutes, args.rps, start, Path(args.out), args.format
    )
    entries = summary["entries"]
    incident = summary["incident"]

    # Print a short summary.
    levels = Counter(entry["level"] for entry in entries)
    print(
        f"Scenario: {summary['scenario']} "
        f"(system: {summary['system']}, format: {summary['log_format']})"
    )
    print(f"Generated {len(entries)} log lines")
    for level in ("INFO", "WARN", "ERROR"):
        print(f"  {level:<5}: {levels[level]}")
    print(f"First entry: {format_timestamp(entries[0]['timestamp'])}")
    print(f"Last entry : {format_timestamp(entries[-1]['timestamp'])}")
    if incident is not None:
        print(
            f"Incident   : {format_timestamp(incident.start)} to {format_timestamp(incident.end)}"
        )
    print(f"Wrote: {summary['logs_path']}")
    print(f"Wrote: {summary['labels_path']}")


if __name__ == "__main__":
    main()
