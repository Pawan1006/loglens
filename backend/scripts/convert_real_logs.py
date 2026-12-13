"""Convert a real public log into LogLens JSON Lines, and write its answer key.

Run it from the backend folder, with the virtual environment on:

    python -m scripts.convert_real_logs openstack IN.log OUT.jsonl --labels anomaly_labels.txt
    python -m scripts.convert_real_logs bgl IN.log OUT.jsonl --limit 500000

It writes OUT.jsonl (what LogLens reads) and OUT.jsonl.truth.json (the answer key, which LogLens
never sees), and prints a short summary of what was in the file.
"""

import argparse
import json
from pathlib import Path
from typing import Any

from app.evaluation.real_logs import convert_bgl, convert_openstack, read_labeled_instances


def print_summary(key: dict[str, Any], truth_path: Path) -> None:
    """Print the facts about the converted log, without the long lists."""
    print(f"Converted: {key['converted']} of {key['lines_read']} lines ({key['skipped']} skipped)")
    print(f"Time range: {key['first_time']}  to  {key['last_time']}")
    print(f"Levels: {key['levels']}")

    if key["format"] == "openstack":
        print(f"Services: {key['services']}")
        for instance, info in key["instances"].items():
            print(
                f"  labeled instance {instance[:8]}: {info['lines']} lines, "
                f"{info['first']} to {info['last']}, "
                f"{len(info['problem_minutes'])} minutes with a warning or error"
            )
        missing = set(key["labeled_instances"]) - set(key["instances"])
        if missing:
            print(f"  labeled instances not found in this file: {len(missing)}")
    else:
        print(f"Components: {key['components']}")
        print(f"Alert lines: {key['alert_lines']}")
        print(f"Minutes with at least one alert line: {len(key['alert_minutes'])}")
        print(f"Most common alert labels: {key['alert_labels']}")

    print(f"Answer key written to {truth_path}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Convert a real log for LogLens.")
    kinds = parser.add_subparsers(dest="kind", required=True)

    openstack = kinds.add_parser("openstack", help="an OpenStack nova log from Loghub")
    openstack.add_argument("source", type=Path)
    openstack.add_argument("target", type=Path)
    openstack.add_argument("--labels", type=Path, help="the anomaly_labels.txt of the dataset")

    bgl = kinds.add_parser("bgl", help="the Blue Gene/L log from Loghub")
    bgl.add_argument("source", type=Path)
    bgl.add_argument("target", type=Path)
    bgl.add_argument("--limit", type=int, help="only convert this many lines from the start")

    args = parser.parse_args(argv)
    if not args.source.is_file():
        print(f"Cannot find {args.source}")
        return 1
    args.target.parent.mkdir(parents=True, exist_ok=True)

    if args.kind == "openstack":
        labeled = read_labeled_instances(args.labels) if args.labels else set()
        key = convert_openstack(args.source, args.target, labeled)
    else:
        key = convert_bgl(args.source, args.target, args.limit)

    truth_path = args.target.with_name(args.target.name + ".truth.json")
    truth_path.write_text(json.dumps(key, indent=1), encoding="utf-8")
    print_summary(key, truth_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
