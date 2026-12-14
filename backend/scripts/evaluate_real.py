"""Run LogLens on a converted real log through its public API, and score it with the answer key.

Start the backend first (in another terminal), then, from the backend folder with the venv on:

    python -m scripts.evaluate_real ../datasets/external/converted/openstack_abnormal.jsonl
    python -m scripts.evaluate_real ../datasets/external/converted/BGL_500k.jsonl

The answer key is read from FILE.truth.json (written by scripts.convert_real_logs). LogLens never
sees it. The script uploads the file like a browser would, waits for the job, reads the timeline
and the incidents, prints the scores, saves everything to datasets/external/results/, and finally
deletes its upload again.
"""

import argparse
import json
import time
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx

from app.evaluation.real_metrics import (
    parse_time,
    ranges_overlap,
    score,
    snap_to_window,
    windows_with_alerts,
)

API = "/api/v1"
POLL_SECONDS = 3
MAX_WAIT_SECONDS = 45 * 60


def check(response: httpx.Response, what: str) -> Any:
    """Return the JSON of a good response. Stop with the server's own words on a bad one."""
    if response.is_error:
        raise SystemExit(f"{what} failed: HTTP {response.status_code}\n{response.text[:600]}")
    return response.json()


def run_job(client: httpx.Client, path: Path, window_seconds: int) -> tuple[str, str, float]:
    """Upload and analyze. Returns (upload id, job id, seconds the job took)."""
    with path.open("rb") as handle:
        files = {"file": (path.name, handle, "application/octet-stream")}
        upload = check(
            client.post(f"{API}/uploads", files=files, data={"source_timezone": "UTC"}),
            "Upload",
        )
    upload_id = upload["id"]
    print(f"Uploaded as {upload_id}")

    job = check(
        client.post(f"{API}/uploads/{upload_id}/analyze", json={"window_seconds": window_seconds}),
        "Analyze",
    )
    job_id = job["id"]
    started = time.monotonic()
    last_stage = None
    while True:
        job = check(client.get(f"{API}/jobs/{job_id}"), "Job status")
        if job["stage"] != last_stage:
            last_stage = job["stage"]
            print(f"  stage: {last_stage} ({job['status']})")
        if job.get("finished_at"):
            break
        if time.monotonic() - started > MAX_WAIT_SECONDS:
            raise SystemExit("The job did not finish in 45 minutes.")
        time.sleep(POLL_SECONDS)

    seconds = time.monotonic() - started
    if job.get("error_message"):
        raise SystemExit(f"The job ended with an error: {job['error_message']}")
    return upload_id, job_id, seconds


def judge_bgl(truth: dict[str, Any], timeline: dict[str, Any]) -> dict[str, Any]:
    """Window-level scores: is a window flagged exactly when it holds an alert line?"""
    width = timeline["window_seconds"]
    points = timeline["points"]
    starts = sorted(parse_time(point["window_start"]) for point in points)

    true_windows = windows_with_alerts(starts, width, set(truth["alert_minutes"]))

    # The windows LogLens flagged, in total and for each kind of signal (metric).
    by_metric: dict[str, set] = {}
    for anomaly in timeline["anomalies"]:
        window = snap_to_window(starts, width, parse_time(anomaly["window_start"]))
        if window is not None:
            by_metric.setdefault(anomaly["metric"], set()).add(window)
    flagged = set().union(*by_metric.values()) if by_metric else set()
    volume_only = by_metric.get("entry_count", set()) - by_metric.get("error_count", set())

    # A simple rival that needs no machine learning: any window with a logged error.
    with_errors = {
        parse_time(point["window_start"]) for point in points if point["error_count"] > 0
    }
    return {
        "windows_with_log_lines": len(starts),
        "share_of_windows_that_are_true": len(true_windows) / len(starts) if starts else None,
        "loglens": score(flagged, true_windows),
        "loglens_by_metric": {
            metric: score(windows, true_windows) for metric, windows in sorted(by_metric.items())
        },
        "loglens_flagged_only_by_volume": score(volume_only, true_windows),
        "rival_any_error_line": score(with_errors, true_windows),
        "flag_everything": score(set(starts), true_windows),
    }


def judge_openstack(
    truth: dict[str, Any], timeline: dict[str, Any], incidents: list[dict[str, Any]]
) -> dict[str, Any]:
    """Range-level scores: does an incident overlap the time the labeled VMs were touched?"""
    pad = timeline["window_seconds"]
    ranges = [
        (parse_time(info["first"]), parse_time(info["last"]))
        for info in truth["instances"].values()
    ]

    def touches(start: str, end: str, padding: int = 0) -> list[bool]:
        a, b = parse_time(start), parse_time(end)
        delta = timedelta(seconds=padding)
        return [ranges_overlap(a - delta, b + delta, lo, hi) for lo, hi in ranges]

    per_incident = [touches(item["start_time"], item["end_time"], pad) for item in incidents]
    found = [any(row[n] for row in per_incident) for n in range(len(ranges))]
    useful = sum(1 for row in per_incident if any(row))
    anomaly_hits = sum(
        1
        for item in timeline["anomalies"]
        if any(touches(item["window_start"], item["window_end"], 0))
    )
    return {
        "labeled_ranges": len(ranges),
        "labeled_ranges_overlapped_by_an_incident": sum(found),
        "incidents": len(incidents),
        "incidents_overlapping_a_labeled_range": useful,
        "incident_precision": useful / len(incidents) if incidents else None,
        "anomalies": len(timeline["anomalies"]),
        "anomaly_windows_inside_a_labeled_range": anomaly_hits,
    }


def hours_of(timeline: dict[str, Any]) -> float:
    """How many hours the log covers, from the first to the last window."""
    times = [parse_time(point["window_start"]) for point in timeline["points"]]
    return (max(times) - min(times)).total_seconds() / 3600 if times else 0.0


def main(argv: list[str] | None = None, transport: httpx.BaseTransport | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score LogLens on a converted real log.")
    parser.add_argument("converted", type=Path, help="the .jsonl made by convert_real_logs")
    parser.add_argument("--window", type=int, default=60, help="window size in seconds")
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--keep", action="store_true", help="do not delete the upload afterwards")
    args = parser.parse_args(argv)

    truth_path = args.converted.with_name(args.converted.name + ".truth.json")
    if not args.converted.is_file() or not truth_path.is_file():
        raise SystemExit(f"Need both {args.converted} and {truth_path}")
    truth = json.loads(truth_path.read_text(encoding="utf-8"))

    with httpx.Client(base_url=args.url, timeout=900, transport=transport) as client:
        upload_id, job_id, seconds = run_job(client, args.converted, args.window)
        try:
            timeline = check(client.get(f"{API}/jobs/{job_id}/timeline"), "Timeline")
            incidents = check(client.get(f"{API}/jobs/{job_id}/incidents"), "Incidents")
            if truth["format"] == "bgl":
                verdict = judge_bgl(truth, timeline)
            else:
                verdict = judge_openstack(truth, timeline, incidents)
        finally:
            if not args.keep:
                client.delete(f"{API}/uploads/{upload_id}")

    hours = hours_of(timeline)
    summary = {
        "file": args.converted.name,
        "format": truth["format"],
        "window_seconds": timeline["window_seconds"],
        "job_seconds": round(seconds, 1),
        "log_hours": round(hours, 2),
        "incidents": len(incidents),
        "incidents_per_hour": round(len(incidents) / hours, 2) if hours else None,
        "anomalies": len(timeline["anomalies"]),
        "verdict": verdict,
    }
    results = args.converted.parent.parent / "results"
    results.mkdir(parents=True, exist_ok=True)
    out = results / f"{args.converted.stem}.result.json"
    detail = {"summary": summary, "incidents": incidents}
    out.write_text(json.dumps(detail, indent=1, default=str), encoding="utf-8")

    print(json.dumps(summary, indent=1))
    print("First incidents:")
    for item in incidents[:5]:
        print(f"  {item['start_time']}  {item['severity']}  {item['title']}")
    print(f"Saved to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
