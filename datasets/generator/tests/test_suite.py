"""Tests for the benchmark suite builder."""

import json
from pathlib import Path

from build_suite import DEV_SEEDS, TEST_SEEDS, build_suite
from incidents import SCENARIOS

# Short datasets keep the tests fast.
MINUTES = 5

NORMAL_SCENARIOS = {"normal_baseline", "pipeline_normal"}


def test_suite_has_every_scenario_for_every_seed(tmp_path: Path) -> None:
    manifest = build_suite(tmp_path, MINUTES)

    expected_count = len(SCENARIOS) * (len(DEV_SEEDS) + len(TEST_SEEDS))
    assert len(manifest["datasets"]) == expected_count


def test_dev_and_test_seeds_do_not_overlap() -> None:
    assert set(DEV_SEEDS).isdisjoint(TEST_SEEDS)


def test_manifest_and_all_files_exist(tmp_path: Path) -> None:
    manifest = build_suite(tmp_path, MINUTES)

    assert (tmp_path / "manifest.json").exists()
    for dataset in manifest["datasets"]:
        assert (tmp_path / dataset["log_file"]).exists()
        assert (tmp_path / dataset["labels_file"]).exists()


def test_labels_match_the_scenario(tmp_path: Path) -> None:
    manifest = build_suite(tmp_path, MINUTES)

    for dataset in manifest["datasets"]:
        with open(tmp_path / dataset["labels_file"], encoding="utf-8") as file:
            labels = json.load(file)

        is_normal = dataset["scenario"] in NORMAL_SCENARIOS
        assert labels["scenario"] == dataset["scenario"]
        assert labels["seed"] == dataset["seed"]
        assert (labels["incidents"] == []) == is_normal
        assert dataset["has_incident"] == (not is_normal)


def test_suite_is_repeatable(tmp_path: Path) -> None:
    first_dir = tmp_path / "first"
    second_dir = tmp_path / "second"

    first = build_suite(first_dir, MINUTES)
    second = build_suite(second_dir, MINUTES)

    assert first == second
    for dataset in first["datasets"]:
        for key in ("log_file", "labels_file"):
            first_bytes = (first_dir / dataset[key]).read_bytes()
            second_bytes = (second_dir / dataset[key]).read_bytes()
            assert first_bytes == second_bytes
