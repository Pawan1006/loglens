"""Tests for the converters of the real public logs (OpenStack and BGL from Loghub)."""

import json
from pathlib import Path

from app.evaluation.real_logs import (
    bgl_timestamp,
    convert_bgl,
    convert_openstack,
    parse_bgl_line,
    parse_openstack_line,
    read_labeled_instances,
)

INSTANCE = "3edec1e4-9678-4a3a-a21b-a145a4ee5e61"

API_LINE = (
    "nova-api.log.2017-05-14_21:27:04 2017-05-14 19:39:01.445 25746 INFO "
    "nova.osapi_compute.wsgi.server [req-5a2050e7-b381-4ae9-92d2-8b08e9f9f4c0 "
    "113d3a99c3da401fbd62cc2caa5b96d2 54fadb412c4e40cdbaed9335e4c35a9e - - -] "
    '10.11.10.1 "GET /v2/54fadb412c4e40cdbaed9335e4c35a9e/servers/detail HTTP/1.1" '
    "status: 200 len: 1583 time: 0.1919448"
)
COMPUTE_LINE = (
    "nova-compute.log.2017-05-14_21:27:09 2017-05-14 19:39:02.007 2931 INFO "
    "nova.virt.libvirt.driver [req-e285b551-587f-4c1d-8eba-dceb2673637f "
    "113d3a99c3da401fbd62cc2caa5b96d2 54fadb412c4e40cdbaed9335e4c35a9e - - -] "
    f"[instance: {INSTANCE}] Creating image"
)
WARNING_LINE = (
    "nova-compute.log.2017-05-14_21:27:09 2017-05-14 19:39:09.100 2931 WARNING "
    "nova.compute.manager [req-e285b551-587f-4c1d-8eba-dceb2673637f - - - - -] "
    f"[instance: {INSTANCE}] Something odd happened"
)

BGL_NORMAL = (
    "- 1117838570 2005.06.03 R02-M1-N0-C:J12-U11 2005-06-03-15.42.50.363779 "
    "R02-M1-N0-C:J12-U11 RAS KERNEL INFO instruction cache parity error corrected"
)
BGL_ALERT = (
    "KERNDTLB 1117838600 2005.06.03 R02-M1-N0-C:J12-U11 2005-06-03-15.43.20.000001 "
    "R02-M1-N0-C:J12-U11 RAS KERNEL FATAL data TLB error interrupt"
)
BGL_FAILURE = (
    "- 1117838700 2005.06.03 R02-M1-N0-C:J12-U11 2005-06-03-15.45.00.000002 "
    "R02-M1-N0-C:J12-U11 RAS APP FAILURE job failed"
)


def test_an_openstack_line_becomes_a_record_with_the_service_from_the_file_name() -> None:
    record = parse_openstack_line(COMPUTE_LINE)

    assert record is not None
    assert record["service"] == "nova-compute"
    assert record["level"] == "INFO"
    assert record["timestamp"] == "2017-05-14T19:39:02.007Z"
    assert record["trace_id"] == "req-e285b551-587f-4c1d-8eba-dceb2673637f"
    # The request bracket (ids that never repeat) is gone; the instance id stays.
    assert record["message"] == f"nova.virt.libvirt.driver [instance: {INSTANCE}] Creating image"


def test_an_openstack_line_of_another_shape_is_skipped() -> None:
    assert parse_openstack_line("this is not an openstack line") is None


def test_the_labeled_instances_are_read_from_the_labels_file(tmp_path: Path) -> None:
    labels = tmp_path / "anomaly_labels.txt"
    labels.write_text(f"The following VM instances have injected anomalies.\n\n{INSTANCE}\n")

    assert read_labeled_instances(labels) == {INSTANCE}


def test_converting_openstack_writes_json_lines_and_the_answer_key(tmp_path: Path) -> None:
    source = tmp_path / "abnormal.log"
    source.write_text("\n".join([API_LINE, COMPUTE_LINE, "garbage", WARNING_LINE]) + "\n")
    target = tmp_path / "abnormal.jsonl"

    key = convert_openstack(source, target, {INSTANCE})

    written = [json.loads(line) for line in target.read_text().splitlines()]
    assert [entry["service"] for entry in written] == ["nova-api", "nova-compute", "nova-compute"]
    assert (key["lines_read"], key["converted"], key["skipped"]) == (4, 3, 1)
    assert key["levels"] == {"INFO": 2, "WARNING": 1}
    instance = key["instances"][INSTANCE]
    assert instance["lines"] == 2
    assert instance["first"] == "2017-05-14T19:39:02.007Z"
    assert instance["last"] == "2017-05-14T19:39:09.100Z"
    assert instance["problem_minutes"] == ["2017-05-14T19:39"]


def test_a_bgl_timestamp_becomes_iso() -> None:
    assert bgl_timestamp("2005-06-03-15.42.50.363779") == "2005-06-03T15:42:50.363779Z"


def test_a_bgl_line_gives_its_label_and_a_record() -> None:
    parsed = parse_bgl_line(BGL_NORMAL)

    assert parsed is not None
    label, record = parsed
    assert label == "-"
    assert record == {
        "timestamp": "2005-06-03T15:42:50.363779Z",
        "level": "INFO",
        "service": "KERNEL",
        "node": "R02-M1-N0-C:J12-U11",
        "message": "instruction cache parity error corrected",
    }


def test_converting_bgl_keeps_the_labels_out_of_the_file_and_in_the_key(tmp_path: Path) -> None:
    source = tmp_path / "bgl.log"
    source.write_text("\n".join([BGL_NORMAL, BGL_ALERT, BGL_FAILURE]) + "\n")
    target = tmp_path / "bgl.jsonl"

    key = convert_bgl(source, target)

    text = target.read_text()
    assert "KERNDTLB" not in text  # the answer must never reach LogLens
    written = [json.loads(line) for line in text.splitlines()]
    assert [entry["level"] for entry in written] == ["INFO", "FATAL", "ERROR"]  # FAILURE -> ERROR
    assert key["alert_lines"] == 1
    assert key["alert_minutes"] == ["2005-06-03T15:43"]
    assert key["alert_labels"] == {"KERNDTLB": 1}


def test_converting_bgl_can_stop_after_a_number_of_lines(tmp_path: Path) -> None:
    source = tmp_path / "bgl.log"
    source.write_text("\n".join([BGL_NORMAL, BGL_ALERT, BGL_FAILURE]) + "\n")
    target = tmp_path / "bgl.jsonl"

    key = convert_bgl(source, target, limit=2)

    assert key["lines_read"] == 2
    assert key["alert_lines"] == 1
    assert len(target.read_text().splitlines()) == 2
