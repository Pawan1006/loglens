"""Generate a synthetic Linux syslog-style log with one incident, to test LogLens on a second
kind of log (not a web shop). Everything here is invented: hosts, users, messages.

    python datasets/generator/syslog_logs.py --style iso --seed 42 --out datasets/generated/syslog_iso
    python datasets/generator/syslog_logs.py --style rfc3164 --seed 42 --out datasets/generated/x

The story: the database host db01 runs out of disk space. postgres fails first. About 75
seconds later the web servers answer with 502 errors, and a little later the app servers report
database timeouts. The right root cause is therefore db01 / postgres.

--style iso      2026-03-01T10:00:01.123456+00:00 web01 nginx[812]: message
--style rfc3164  Mar  1 10:00:01 web01 nginx[812]: message   (classic syslog, no year)
"""

import argparse
import json
import random
from datetime import UTC, datetime, timedelta
from pathlib import Path

WEB_HOSTS = ("web01", "web02")
APP_HOSTS = ("app01", "app02")
DB_HOST = "db01"
ALL_HOSTS = (*WEB_HOSTS, *APP_HOSTS, DB_HOST)
USERS = ("deploy", "alice", "bob", "backup", "ci-runner")
BAD_USERS = ("admin", "test", "oracle", "ubuntu", "pi")

# A long tail of rare warnings and errors, so there are many different message templates.
RARE_SENTENCES = (
    "failed to refresh cache for zone {n}",
    "retrying upload of part {n} after timeout",
    "queue depth {n} is above the soft limit",
    "slow response from payment gateway after {n} ms",
    "could not resolve host mirror{n}.example.net",
    "certificate for node{n} expires in 9 days",
    "temperature of sensor {n} is high",
    "worker {n} missed its heartbeat",
    "invalid checksum in block {n}, skipping",
    "rate limit reached for client {n}",
    "session {n} expired before logout",
    "unexpected end of file while reading chunk {n}",
)

# Everyday lines: (weight, hosts, program, message template).
NORMAL_KINDS = (
    (40, WEB_HOSTS, "nginx", '{ip} - - "GET /api/items/{n} HTTP/1.1" 200 {size}'),
    (4, ALL_HOSTS, "sshd", "Accepted publickey for {user} from {ip} port {port} ssh2"),
    (
        1,
        ALL_HOSTS,
        "sshd",
        "Failed password for invalid user {bad_user}@example.com from {ip} port {port} ssh2",
    ),
    (3, ALL_HOSTS, "sshd", "Connection closed by {ip} port {port} [preauth]"),
    (2, ALL_HOSTS, "cron", "(root) CMD (/usr/local/bin/rotate-logs.sh --keep {small})"),
    (3, ALL_HOSTS, "systemd", "Started Session {n} of User {user}."),
    (8, (DB_HOST,), "postgres", "connection received: host={ip} port={port}"),
    (
        10,
        (DB_HOST,),
        "postgres",
        "duration: {ms} ms  statement: SELECT * FROM orders WHERE id = {n}",
    ),
    (2, APP_HOSTS, "app-worker", "{level}: {sentence}"),
)
NORMAL_WEIGHTS = tuple(kind[0] for kind in NORMAL_KINDS)

# Lines that only appear during the incident:
# (events per second, seconds after the incident start, hosts, program, message template).
INCIDENT_KINDS = (
    (
        2.0,
        0,
        (DB_HOST,),
        "postgres",
        'ERROR:  could not extend file "base/16384/{n}": No space left on device',
    ),
    (0.3, 0, (DB_HOST,), "postgres", "HINT:  Check free disk space."),
    (
        0.05,
        20,
        (DB_HOST,),
        "postgres",
        'PANIC:  could not write to file "pg_wal/xlogtemp.{n}": No space left on device',
    ),
    (0.2, 0, (DB_HOST,), "systemd-journald", "Failed to write entry, ignoring: No space left"),
    (0.1, 10, (DB_HOST,), "backup", "write error on /var/backups/db-{n}.tar: No space left"),
    (
        1.5,
        75,
        WEB_HOSTS,
        "nginx",
        (
            "[error] {n}#{n}: *{size} upstream timed out (110: Connection timed out) "
            "while reading response header from upstream, client: {ip}"
        ),
    ),
    (1.0, 75, WEB_HOSTS, "nginx", '{ip} - - "GET /api/items/{n} HTTP/1.1" 502 {size}'),
    (
        0.8,
        90,
        APP_HOSTS,
        "app-worker",
        "ERROR: database request failed: connection to db01 timed out after {n} ms",
    ),
)


def random_ip(rng: random.Random) -> str:
    return f"10.{rng.randint(0, 3)}.{rng.randint(0, 255)}.{rng.randint(1, 254)}"


def fill(rng: random.Random, template: str) -> str:
    """Replace the {placeholders} of a message template with random values."""
    sentence = rng.choice(RARE_SENTENCES).format(n=rng.randint(1, 900))
    return template.format(
        ip=random_ip(rng),
        port=rng.randint(1024, 65535),
        user=rng.choice(USERS),
        bad_user=rng.choice(BAD_USERS),
        n=rng.randint(1, 9000),
        size=rng.randint(200, 9000),
        small=rng.randint(1, 30),
        ms=f"{rng.uniform(0.2, 40):.3f}",
        level=rng.choice(("WARNING", "ERROR")),
        sentence=sentence,
    )


def count_events(rng: random.Random, rate: float) -> int:
    """How many events happen in one second, when `rate` events per second are expected."""
    whole = int(rate)
    return whole + (1 if rng.random() < rate - whole else 0)


def normal_event(rng: random.Random) -> tuple[str, str, str]:
    _, hosts, program, template = rng.choices(NORMAL_KINDS, NORMAL_WEIGHTS)[0]
    return rng.choice(hosts), program, fill(rng, template)


def incident_events(rng: random.Random, offset_seconds: int) -> list[tuple[str, str, str]]:
    events = []
    for rate, starts_after, hosts, program, template in INCIDENT_KINDS:
        if offset_seconds < starts_after:
            continue
        for _ in range(count_events(rng, rate)):
            events.append((rng.choice(hosts), program, fill(rng, template)))
    return events


def stamp(moment: datetime, style: str) -> str:
    if style == "iso":
        return moment.isoformat(timespec="microseconds")
    return f"{moment:%b} {moment.day:>2} {moment:%H:%M:%S}"


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate a synthetic syslog-style log.")
    parser.add_argument("--style", choices=("iso", "rfc3164"), default="iso")
    parser.add_argument("--seed", type=int, default=42, help="same seed = same file")
    parser.add_argument("--minutes", type=int, default=120, help="how many minutes of logs")
    parser.add_argument("--lps", type=float, default=3.0, help="normal lines per second")
    parser.add_argument("--start", default="2026-03-01T10:00:00Z", help="start time (UTC)")
    parser.add_argument("--incident-start-minute", type=int, default=70)
    parser.add_argument("--incident-minutes", type=int, default=12)
    parser.add_argument("--out", required=True, help="output path without extension")
    args = parser.parse_args()

    rng = random.Random(args.seed)
    start = datetime.fromisoformat(args.start).astimezone(UTC)
    incident_start = start + timedelta(minutes=args.incident_start_minute)
    incident_end = incident_start + timedelta(minutes=args.incident_minutes)

    lines: list[tuple[datetime, str]] = []
    for second in range(args.minutes * 60):
        base = start + timedelta(seconds=second)
        batch = [normal_event(rng) for _ in range(count_events(rng, args.lps))]
        if incident_start <= base < incident_end:
            batch += incident_events(rng, int((base - incident_start).total_seconds()))
        for host, program, message in batch:
            moment = base + timedelta(milliseconds=rng.randint(0, 999))
            pid = rng.randint(300, 32000)
            lines.append((moment, f"{stamp(moment, args.style)} {host} {program}[{pid}]: {message}"))
    lines.sort(key=lambda item: item[0])

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    log_file = out.with_name(out.name + ".log")
    labels_file = out.with_name(out.name + ".labels.json")
    log_file.write_text("\n".join(line for _, line in lines) + "\n", encoding="utf-8")

    labels = {
        "system": "linux-syslog",
        "style": args.style,
        "lines": len(lines),
        "incident": {
            "start": incident_start.isoformat(),
            "end": incident_end.isoformat(),
            "root_cause": f"{DB_HOST} / postgres",
            "story": "disk full on the database host, then 502s on web, timeouts on app",
        },
    }
    labels_file.write_text(json.dumps(labels, indent=2) + "\n", encoding="utf-8")

    print(f"Style: {args.style}, lines: {len(lines)}")
    print(f"Incident: {incident_start.isoformat()} to {incident_end.isoformat()}")
    print(f"Wrote: {log_file}")
    print(f"Wrote: {labels_file}")


if __name__ == "__main__":
    main()