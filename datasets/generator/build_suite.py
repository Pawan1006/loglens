"""Builds the benchmark suite: many datasets from every scenario, split into dev and test.

Why a dev/test split?
  - "dev" datasets are for tuning LogLens (choosing thresholds, weights, settings).
  - "test" datasets are never used for tuning. We only use them to report final results.
If we tuned and measured on the same data, the results would look better than they really are.

Run from the project root:

    python datasets/generator/build_suite.py
    python datasets/generator/build_suite.py --out-dir datasets/generated/my_suite --minutes 30
"""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from generate import create_dataset
from incidents import SCENARIO_SYSTEMS, SCENARIOS

# Each seed gives a different (but repeatable) dataset.
DEV_SEEDS = [1, 2, 3]
TEST_SEEDS = [101, 102, 103]

START = datetime(2026, 3, 1, 10, 0, 0, tzinfo=UTC)

# How busy each system is (requests or jobs per second).
RATES = {"shop": 1.0, "pipeline": 0.5}


def build_suite(out_dir: Path, minutes: int = 30) -> dict:
    """Create every dataset and a manifest.json that lists them. Returns the manifest."""
    out_dir.mkdir(parents=True, exist_ok=True)

    datasets = []
    for split, seeds in (("dev", DEV_SEEDS), ("test", TEST_SEEDS)):
        for scenario in SCENARIOS:
            for seed in seeds:
                name = f"{scenario}_{split}_{seed}"
                rate = RATES[SCENARIO_SYSTEMS[scenario]]
                summary = create_dataset(scenario, seed, minutes, rate, START, out_dir / name)

                datasets.append(
                    {
                        "name": name,
                        "split": split,
                        "scenario": scenario,
                        "seed": seed,
                        "system": summary["system"],
                        "log_format": summary["log_format"],
                        "log_file": summary["logs_path"].name,
                        "labels_file": summary["labels_path"].name,
                        "line_count": len(summary["entries"]),
                        "has_incident": summary["incident"] is not None,
                    }
                )

    manifest = {"minutes": minutes, "datasets": datasets}
    with open(out_dir / "manifest.json", "w", encoding="utf-8", newline="\n") as file:
        json.dump(manifest, file, indent=2)
        file.write("\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the benchmark suite of datasets.")
    parser.add_argument("--out-dir", default="datasets/generated/suite", help="output folder")
    parser.add_argument("--minutes", type=int, default=30, help="length of each dataset")
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    manifest = build_suite(out_dir, args.minutes)

    print(f"Built {len(manifest['datasets'])} datasets in {out_dir}")
    print(f"{'split':<5} {'scenario':<16} {'system':<9} {'format':<11} {'lines':>6}")
    for dataset in manifest["datasets"]:
        print(
            f"{dataset['split']:<5} {dataset['scenario']:<16} {dataset['system']:<9} "
            f"{dataset['log_format']:<11} {dataset['line_count']:>6}"
        )


if __name__ == "__main__":
    main()
