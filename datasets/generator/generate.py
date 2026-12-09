"""Command line tool that generates a synthetic log file.

Example (run from the project root):

    python datasets/generator/generate.py --scenario storage_outage --seed 42 --minutes 10 --rps 0.5 --out datasets/samples/storage_outage

This writes two files:
    storage_outage.log           the logs (.jsonl for the shop system, .log for the pipeline)
    storage_outage.labels.json   the answer key (what is wrong and when)
"""

import argparse
import json
import random
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from incidents import SCENARIO_SYSTEMS, SCENARIOS, Incident, build_incident
from pipeline_traffic import generate_pipeline_logs
from traffic import generate_logs


def format_timestamp(moment: datetime) -> str:
    """Turn a datetime into text like 2026-03-01T10:00:03.482Z (used for JSON and labels)."""
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def write_jsonl(entries: list[dict], path: Path) -> None:
    """Write one JSON object per line (this format is called JSON Lines)."""
    with open(path, "w", encoding="utf-8", newline="\n") as file:
        for entry in entries:
            line = dict(entry)
            line["timestamp"] = format_timestamp(entry["timestamp"])
            file.write(json.dumps(line) + "\n")


def format_plain_line(entry: dict) -> str:
    """Turn an entry into a plain text log line, in the style of many Java applications.

    Example:
        2026-03-01 10:00:03,482 WARNING [worker-2] ingest.Parser - Parsed 4821 records, 3 rejected

    Note that the timestamp has NO timezone. (The time is UTC, but the file does not say so.
    Real logs are often like this, and LogLens will have to cope with it.)
    """
    moment = entry["timestamp"]
    timestamp = moment.strftime("%Y-%m-%d %H:%M:%S,") + f"{moment.microsecond // 1000:03d}"

    # This system calls warnings "WARNING". The shop system calls them "WARN".
    level = "WARNING" if entry["level"] == "WARN" else entry["level"]

    return f"{timestamp} {level:<7} [{entry['thread']}] {entry['service']} - {entry['message']}"


def write_plain_text(entries: list[dict], path: Path) -> None:
    """Write one plain text line per log entry."""
    with open(path, "w", encoding="utf-8", newline="\n") as file:
        for entry in entries:
            file.write(format_plain_line(entry) + "\n")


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


def write_labels(
    path: Path,
    args: argparse.Namespace,
    start: datetime,
    incident: Incident | None,
    system: str,
    log_format: str,
) -> None:
    """Write the answer key. It lists every incident we injected (maybe none)."""
    incidents = []
    if incident is not None:
        incidents.append(incident_to_label(incident))

    labels = {
        "scenario": args.scenario,
        "system": system,
        "log_format": log_format,
        "timestamp_has_timezone": log_format == "jsonl",
        "seed": args.seed,
        "start": format_timestamp(start),
        "duration_minutes": args.minutes,
        "requests_per_second": args.rps,
        "incidents": incidents,
    }
    with open(path, "w", encoding="utf-8", newline="\n") as file:
        json.dump(labels, file, indent=2)
        file.write("\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate a synthetic log file.")
    parser.add_argument("--scenario", choices=SCENARIOS, default="normal_baseline")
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

    # Decide what goes wrong (if anything) in this scenario.
    incident = build_incident(args.scenario, start, args.minutes)

    # One random number generator, created from the seed, is used for everything.
    rng = random.Random(args.seed)

    # Each scenario belongs to one system. The system decides how logs look and are saved.
    system = SCENARIO_SYSTEMS[args.scenario]
    out_base = Path(args.out)
    out_base.parent.mkdir(parents=True, exist_ok=True)

    if system == "shop":
        entries = generate_logs(rng, start, args.minutes, args.rps, incident)
        log_format = "jsonl"
        logs_path = out_base.parent / f"{out_base.name}.jsonl"
        write_jsonl(entries, logs_path)
    else:
        entries = generate_pipeline_logs(rng, start, args.minutes, args.rps, incident)
        log_format = "plain_text"
        logs_path = out_base.parent / f"{out_base.name}.log"
        write_plain_text(entries, logs_path)

    labels_path = out_base.parent / f"{out_base.name}.labels.json"
    write_labels(labels_path, args, start, incident, system, log_format)

    # Print a short summary.
    levels = Counter(entry["level"] for entry in entries)
    print(f"Scenario: {args.scenario} (system: {system}, format: {log_format})")
    print(f"Generated {len(entries)} log lines")
    for level in ("INFO", "WARN", "ERROR"):
        print(f"  {level:<5}: {levels[level]}")
    print(f"First entry: {format_timestamp(entries[0]['timestamp'])}")
    print(f"Last entry : {format_timestamp(entries[-1]['timestamp'])}")
    if incident is not None:
        print(
            f"Incident   : {format_timestamp(incident.start)} to {format_timestamp(incident.end)}"
        )
    print(f"Wrote: {logs_path}")
    print(f"Wrote: {labels_path}")


if __name__ == "__main__":
    main()
