# Milestone 1: Synthetic Datasets and Answer Keys

## 1. What this milestone was about

To know whether LogLens works, we need logs where we know **exactly what went wrong and when**. Real production logs can't tell us that, and we don't have any. So we built a **log generator** that invents realistic logs, injects problems into them, and writes an **answer key** saying what the problem was.

Think of it as writing an exam together with its marking scheme, so that later we can mark LogLens's answers.

## 2. What we built

- A generator for **two fictional systems** that log in very different styles:
  - `shop`: an e-commerce web shop (JSON logs, with service names and trace IDs)
  - `pipeline`: a batch data pipeline (plain text logs, no service field, no trace ID, timestamps without a timezone)
- **Five scenarios:** `normal_baseline`, `db_timeout`, `bad_deploy`, `pipeline_normal`, `storage_outage`.
- **Four file formats:** JSON Lines, a JSON array, CSV, and plain text.
- **Answer keys** (`*.labels.json`) with the incident's exact time window, root cause service, error text pattern and affected services.
- A **benchmark suite builder**: 30 datasets (5 scenarios x 6 seeds) split into **dev** and **test** sets, with a `manifest.json`.
- A `datasets/README.md` guide, and 44 automated tests for the generator.

## 3. Key ideas in simple words

- **Seed:** a starting number for the random generator. Same seed gives exactly the same file, so your results and your teammate's match.
- **Request and `trace_id`:** one user action touches several services. Every log line it creates carries the same ID, so lines can be linked back together.
- **Background noise:** healthy systems still log some warnings and errors (slow queries, declined cards). LogLens must learn that not every error is an incident.
- **Random arrivals:** real requests don't arrive at exact intervals, so gaps between them are random.
- **Incident:** a problem injected during a time window. One object describes it, and it is used twice: to change the simulated logs and to write the answer key. They can never disagree.
- **Answer key (labels file):** the ground truth we later compare LogLens's findings to.
- **Dev / test split:** dev data is for tuning LogLens, test data is only for the final numbers. Tuning and measuring on the same data would make results look better than they are.
- **Naive timestamp:** a time written without a timezone (the pipeline logs). Parsers must handle these.

## 4. Scenarios

| Scenario | System | What happens | What makes it different |
|---|---|---|---|
| `normal_baseline` | shop | Healthy traffic with normal noise | No incident |
| `db_timeout` | shop | 70% of database queries time out | A dependency fails, large error burst, errors cascade into other services, payments drop |
| `bad_deploy` | shop | A faulty release fails ~35% of orders | Small step change, a **brand-new error text**, a deployment line right before, database is healthy |
| `pipeline_normal` | pipeline | Healthy jobs with normal noise | No incident |
| `storage_outage` | pipeline | Uploads fail after 3 retries | Different system, different log style, retries show as warnings |

## 5. Folder structure added in M1

```
datasets/
├── README.md                    # guide to datasets, formats, labels, split
├── generator/
│   ├── pytest.ini               # lets tests import the generator modules
│   ├── incidents.py             # Incident class, scenarios, which system each belongs to
│   ├── traffic.py               # simulates the shop (requests across services)
│   ├── pipeline_traffic.py      # simulates the pipeline (jobs, plain text style)
│   ├── generate.py              # command line tool + writers for the 4 formats + labels
│   ├── build_suite.py           # builds the 30-dataset benchmark suite
│   └── tests/
│       ├── test_traffic.py  test_incidents.py  test_bad_deploy.py
│       ├── test_pipeline.py  test_formats.py  test_suite.py
├── samples/                     # 4 small committed datasets (+ labels)
└── generated/                   # large datasets, ignored by Git
```

## 6. What we did, step by step

### Step 7: Normal traffic for the shop
**What:** `traffic.py` and `generate.py`. Healthy requests (browsing, ordering) flow through five services, written as JSON Lines, with an empty labels file.
**Why:** an anomaly only means something compared to normal. We added realistic noise and random arrivals, and made output repeatable with a seed.

### Step 8: The first incident and the answer key
**What:** `incidents.py` and the `db_timeout` scenario.
**Why:** this is the e-commerce example from the project description. A failing database makes dependent services log errors, requests fail, and payments drop. The same `Incident` object drives the simulation and the labels. Normal data stayed byte-for-byte identical, which we proved with file hashes.

### Step 9: A second system with a different log style
**What:** `pipeline_traffic.py`, plain text output, and the `storage_outage` scenario.
**Why:** to make sure LogLens is general and not built for one fictional shop. The pipeline has no service field, no trace ID, no timezone, and says `WARNING` instead of `WARN`. Each difference is a trap for a parser.

### Step 10: A different shape of incident
**What:** the `bad_deploy` scenario.
**Why:** real incidents differ. This one is a small step change caused by a code change, with a new error message and a deployment line before it. It teaches us the signals root-cause ranking will use later (timing, novelty, change events).

### Step 11: Several file formats
**What:** `--format` with JSON Lines, JSON array, CSV and plain text.
**Why:** the parser (M4) has to read all of them. We use Python's `csv` module so messages containing commas stay in one column. We proved the line counts match across formats.

### Step 12: Benchmark suite and datasets guide
**What:** `build_suite.py`, `manifest.json`, the dev/test split, and `datasets/README.md`. We moved dataset creation into one function, `create_dataset`.
**Why:** evaluation needs many datasets, not one, and a split that stops us from fooling ourselves. We proved the suite is repeatable by building it twice and comparing every file.

## 7. Problems we faced and how we solved them

**Problems we actually hit**

1. **Ruff flagged `timezone.utc` (rule UP017).** Not a bug, a style suggestion. *Fix:* use `datetime.UTC`, available since Python 3.11, our minimum version.
2. **Commands failed with "ruff not recognized" and "not a git repository".** The terminal was in the parent folder (`E:\My project\LogLens`), not the repository folder (`...\LogLens\loglens`), and the activated virtual environment was a different, empty one. *Fix:* `cd` into the repository folder and activate `backend\.venv`. Also open the **repository folder** in VS Code so terminals start in the right place and `.vscode/settings.json` points at the right Python.
3. **The generated labels files changed after we added fields** (`system`, `log_format`, `timestamp_has_timezone`). *Decision:* regenerate the two shop samples, and verify with `git status` that only the labels files changed and the log files stayed identical.
4. **Ruff reformatted our files on first run.** *Fix:* run `ruff format`, rerun the tests, and commit the result.

**Problems you might hit on another computer**

- **`ModuleNotFoundError: No module named 'traffic'` in pytest:** run `pytest` from `datasets\generator`, where `pytest.ini` lives.
- **CSV columns split wrongly:** never build CSV by joining strings with commas. Use the `csv` module.
- **Generated files appear in `git status`:** `datasets/generated/` must be listed in `.gitignore`.
- **Two runs give different files:** something used the global `random` module or the current time. Everything must use the seeded generator.

## 8. Known limitations and open items

- The data is simulated by us, so results on it will be **optimistic**. We validate on public datasets later (after checking their licenses).
- Request rates are constant (no daily pattern), and incidents always start halfway through.
- Only two systems, three incident types, and one plain-text layout so far.
- A **gradual memory leak** scenario is deferred to M7. It's a good test of a weakness of the statistical detector.
- **CI currently runs only the backend tests.** The dataset tests (44) run locally only. We should extend the CI workflow.
- Ruff is run on `datasets` with `--config backend/pyproject.toml`, because the settings live in the backend.

## 9. How to run things (cheat sheet)

Run from the repository root with `backend\.venv` active:

- Generate one dataset: `python datasets/generator/generate.py --scenario db_timeout --seed 42 --minutes 10 --rps 1 --out datasets/generated/example`
- Choose a format: add `--format csv` (or `json`, `jsonl`, `plain_text`)
- Build the suite: `python datasets/generator/build_suite.py`
- Run the generator tests: `cd datasets\generator` then `pytest -v`
- Check code: `ruff check datasets --config backend/pyproject.toml`
- Format code: `ruff format datasets --config backend/pyproject.toml`

## 10. Interview notes

**Likely questions and short answers**

- *Why synthetic data?* We had no real logs with known causes. Synthetic data gives exact ground truth, so we can measure precision, recall and ranking accuracy. The limit is that it is simulated by us, so results are optimistic, which is why we also validate on public datasets.
- *Why two systems?* To test that LogLens is general. They differ in format, service naming, correlation IDs, timestamps and level names.
- *Why a seed?* Reproducibility. Anyone can regenerate the exact data and get the same results.
- *Why a dev/test split?* To avoid tuning and reporting on the same data, which would overstate results.
- *Why three different incidents?* A detector that only works on one shape of problem isn't trustworthy. A dependency failure, a code change and a gradual leak stress different signals.
- *How do you know normal data didn't change when you added incidents?* We compared file hashes before and after.
- *What are the weaknesses?* Simulated data, constant traffic, fixed incident timing, few scenarios.

**Things you should be able to explain**

- How a request becomes several log lines across services with one `trace_id`.
- How one `Incident` object drives both the logs and the answer key.
- Why CSV needs quoting, and what a naive timestamp is.
- What the answer key contains and how it will be used to score LogLens.

## 11. Definition of done (all met)

- [x] Five scenarios generate repeatable datasets with answer keys.
- [x] Four file formats work and have matching line counts.
- [x] The benchmark suite builds 30 datasets with a dev/test split and a manifest.
- [x] 44 generator tests pass, and Ruff passes.
- [x] Committed samples were unchanged by later refactoring.
- [x] Everything is committed and pushed, and the `datasets/README.md` guide exists.