# Datasets

LogLens needs logs where we know exactly what went wrong and when. Real logs don't tell us
that, so this folder contains a generator that creates **synthetic logs with an answer key**.

## Folder layout

| Path | What it is |
|---|---|
| `generator/` | The code that creates datasets (plain Python, no extra libraries) |
| `samples/` | A few small datasets that are committed to Git |
| `generated/` | Large generated datasets. Ignored by Git. Recreate them any time |

## The two fictional systems

The application code (`backend/app/`) knows nothing about these systems. They exist only to
create test data. They log in very different styles, so LogLens must be general.

| | shop | pipeline |
|---|---|---|
| What it is | an e-commerce web shop | a batch data pipeline |
| Default format | JSON Lines | plain text |
| Service name | a `service` field | the logger name (e.g. `ingest.Writer`) |
| Request link | a `trace_id` field | only a job number inside the message |
| Timestamps | UTC with `Z` | UTC but **without a timezone marker** |
| Warning level | `WARN` | `WARNING` |

## Scenarios

| Scenario | System | What happens |
|---|---|---|
| `normal_baseline` | shop | Healthy traffic, with normal background warnings and errors |
| `db_timeout` | shop | The database times out. Many failures, errors in several services, payments drop |
| `bad_deploy` | shop | A faulty release (2.4.1) fails some orders with a brand-new error until rolled back |
| `pipeline_normal` | pipeline | Healthy jobs, with normal background noise |
| `storage_outage` | pipeline | Storage is unreachable. Uploads fail after 3 retries, jobs fail |

Incidents begin halfway through a dataset and last 20% of it (at least 2 minutes).

## File formats

`--format` accepts `jsonl`, `json` (one JSON array), `csv` and `plain_text`. Any system can be
written in any format. Plain text loses fields such as `trace_id`, as many real text logs do.

## The answer key (`*.labels.json`)

Every dataset has a labels file next to it. Important fields:

- `scenario`, `system`, `log_format`, `seed`: how the dataset was made
- `timestamp_has_timezone`: whether timestamps in the file carry a timezone
- `incidents`: a list (empty for healthy data). Each incident has:
  - `start` and `end`: the exact time window
  - `root_cause_service`: where the problem really started
  - `root_cause_pattern`: text found in the root cause's error messages
  - `affected_services`: every service that shows symptoms

## Generate one dataset

Run from the project root, with the backend virtual environment active:

```powershell
python datasets/generator/generate.py --scenario db_timeout --seed 42 --minutes 10 --rps 1 --out datasets/generated/example
```

Options: `--scenario`, `--format`, `--seed`, `--minutes`, `--rps` (requests or jobs per
second), `--start`, `--out`. The same seed always gives byte-for-byte the same files.

## Build the benchmark suite

```powershell
python datasets/generator/build_suite.py
```

This creates 30 datasets (5 scenarios x 6 seeds) in `datasets/generated/suite/`, plus a
`manifest.json` listing every file.

## Dev and test sets

- **dev** (seeds 1, 2, 3): used to tune LogLens (thresholds, weights).
- **test** (seeds 101, 102, 103): never used for tuning. Only for reporting final results.

Tuning and measuring on the same data would make results look better than they are.

## Run the generator's tests

```powershell
cd datasets/generator
pytest -v
```

## Known limitations

- The data is simulated by us, so results on it are optimistic. We validate on public
  datasets later, after checking their licenses.
- Request rates are constant (no daily pattern), and incidents always start halfway through.
- Only two systems and three incident types so far. A gradual memory leak is planned.
- Only one plain-text layout exists. Other styles (syslog, access logs) may be added.