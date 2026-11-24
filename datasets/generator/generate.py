"""Command line tool that generates a synthetic log file.

Example (run from the project root):

    python datasets/generator/generate.py --scenario db_timeout --seed 42 --minutes 10 --rps 1 --out datasets/samples/db_timeout

This writes two files:
    db_timeout.jsonl         the logs, one JSON object per line
    db_timeout.labels.json   the answer key (what is wrong and when)
"""

import argparse
import json
import random
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from incidents import SCENARIOS, Incident, build_incident
from traffic import generate_logs


def format_timestamp(moment: datetime) -> str:
    """Turn a datetime into text like 2026-03-01T10:00:03.482Z."""
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def write_jsonl(entries: list[dict], path: Path) -> None:
    """Write one JSON object per line (this format is called JSON Lines)."""
    with open(path, "w", encoding="utf-8", newline="\n") as file:
        for entry in entries:
            line = dict(entry)
            line["timestamp"] = format_timestamp(entry["timestamp"])
            file.write(json.dumps(line) + "\n")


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
    path: Path, args: argparse.Namespace, start: datetime, incident: Incident | None
) -> None:
    """Write the answer key. It lists every incident we injected (maybe none)."""
    incidents = []
    if incident is not None:
        incidents.append(incident_to_label(incident))

    labels = {
        "scenario": args.scenario,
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
    parser.add_argument("--rps", type=float, default=2.0, help="average requests per second")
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
    entries = generate_logs(rng, start, args.minutes, args.rps, incident)

    # Write both files.
    out_base = Path(args.out)
    out_base.parent.mkdir(parents=True, exist_ok=True)
    logs_path = out_base.parent / f"{out_base.name}.jsonl"
    labels_path = out_base.parent / f"{out_base.name}.labels.json"
    write_jsonl(entries, logs_path)
    write_labels(labels_path, args, start, incident)

    # Print a short summary.
    levels = Counter(entry["level"] for entry in entries)
    print(f"Scenario: {args.scenario}")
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
