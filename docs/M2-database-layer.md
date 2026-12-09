# Milestone 2: Database Layer

## 1. What we built (in simple words)

LogLens needs somewhere to keep uploaded files' information, parsed log lines, and analysis results. In M2 we built that place: a **SQLite database** with **15 tables**, a safe way to **change it over time (migrations)**, and **47 automated tests** guarding it. No API or UI uses it yet. M3 onward fills it.

## 2. The tables

| Group | Table | One row is... |
|---|---|---|
| Input | `uploads` | an uploaded file (name, size, SHA-256, format, timezone, status) |
| Input | `analysis_jobs` | one run of the pipeline on an upload (status, progress, errors, settings used) |
| Parsed logs | `log_entries` | one parsed, normalized, redacted log line |
| Parsed logs | `log_templates` | one message pattern such as `Timeout after <NUM> ms` |
| Parsed logs | `parse_errors` | one line we could not parse |
| Detection results | `metric_windows` | counts for one service in one time window |
| Detection results | `anomalies` | one unusual value (observed vs baseline, score, detector) |
| Detection results | `error_clusters` | a group of similar error messages |
| Detection results | `cluster_templates` | link: template belongs to cluster |
| Conclusions | `incidents` | related anomalies and clusters that happened together |
| Conclusions | `incident_anomalies`, `incident_clusters` | links from an incident to its parts |
| Conclusions | `hypotheses` | one ranked guess about the cause, with evidence |
| Conclusions | `llm_explanations` | optional local-LLM text, with status and a grounded flag |
| Conclusions | `reports` | a generated report file (path on disk) |

Plus Alembic's own `alembic_version` table (16 in the database).

How they connect: `uploads` -> `analysis_jobs` -> (windows, anomalies, clusters, incidents, reports) and `incidents` -> (hypotheses, explanations, links). Parsed rows (`log_entries`, `log_templates`, `parse_errors`) hang directly off `uploads`.

## 3. Technologies and why

| Technology | Why we chose it |
|---|---|
| **SQLite** | Free, no server to install, one file, enough for our scale. Limitation below. |
| **SQLAlchemy 2.0 (ORM)** | Standard Python way to define tables as classes. Type-hinted (`Mapped[...]`), so editors catch mistakes. |
| **Alembic** | Versioned, repeatable, reversible changes to the database. `create_all` cannot alter existing tables. |
| **pytest** | Every table and rule has a test, so a future change that breaks something is noticed immediately. |
| **Ruff** | One tool for formatting and linting. Runs in CI. |

## 4. Key design decisions and the reason for each

- **All times are stored in UTC.** A custom column type (`UTCDateTime`) refuses naive datetimes and always returns timezone-aware UTC. Timezone bugs are one of the most common causes of wrong analysis, so we block them at the database layer.
- **SQLite settings on every connection:** WAL mode (readers don't block the writer), foreign keys ON (SQLite ignores them unless asked), and a busy timeout (wait instead of failing instantly).
- **Migrations, not `create_all`.** Each change is a numbered script, kept in Git. `env.py` uses the same engine and settings as the app.
- **A test that compares models and migrations** (`test_models_and_migrations_agree`). If a model is changed without a migration, this test fails. We saw it fail on purpose in Steps 15-17 and then pass.
- **Migration files contain only plain SQLAlchemy types** (`render_item` turns `UTCDateTime` into `sa.DateTime()`). Old migrations never depend on application code that may change.
- **`ON DELETE CASCADE` everywhere.** Deleting an upload removes its jobs, and deleting a job removes its results. No orphan rows. It is done by the database, tested end to end.
- **Parsed rows belong to the upload; results belong to a job.** We parse once, and we can re-analyze with other settings without losing earlier results.
- **`extra` JSON column on log entries, `UNKNOWN`/`unknown` defaults.** Different systems have different fields (our synthetic pipeline logs have no service and no trace id). This keeps LogLens general, not e-commerce only.
- **Table is named `hypotheses`, not `root_causes`.** Logs cannot prove a cause. We rank evidence-based guesses, and the name keeps us honest. Each hypothesis stores its `evidence` so the ranking can be explained.
- **LLM output is stored with `status` and `grounded` (default False).** Unvalidated text is never trusted by default. The system works without any LLM.
- **Logs are redacted before they reach the database** (planned in M4). We also store a prompt hash, not the prompt.
- **Indexes only where we know we will search:** entries by upload+time and upload+trace, jobs by status, and the link tables by their second column.
- **`Integer` primary keys.** In SQLite only `INTEGER PRIMARY KEY` auto-numbers (and it is 64-bit anyway).

## 5. Files added in M2

- `backend/app/db/`: `base.py`, `types.py`, `session.py`, `models/*.py` (15 model files plus `__init__.py`)
- `backend/alembic.ini`, `backend/migrations/` (`env.py`, `script.py.mako`, 4 migration files)
- `backend/app/core/config.py` (new `database_url` setting and `sqlalchemy_url` property)
- Tests: `test_database.py`, `test_migrations.py`, `test_ingest_models.py`, `test_result_models.py`, `test_incident_models.py` and 2 config tests

Test count growth: 21 (after the DB layer) -> 26 (migrations) -> 32 -> 39 -> 47.

## 6. Problems we faced and how we solved them

| Problem | Cause | Fix |
|---|---|---|
| Ruff `RUF100` unused `noqa` in `conftest.py` | The `noqa: F401` was not needed there, because `app` was used elsewhere in the file | Removed the `noqa` and used a plain comment line |
| Ruff `F401` unused import for `app.db.models` in `env.py` and a test | We import models only for their side effect (registering tables with `Base`) | `from app.db import models  # noqa: F401`, which is a real use of `noqa` |
| Ruff `I001` in the first generated migration | Our Alembic template left one blank line too many after the imports | Fixed `script.py.mako` so future migrations come out clean, and ran `ruff check --fix` on the existing one |
| Alembic migrations changing the test run's logging | `fileConfig` in `env.py` reconfigured logging for the whole process | `configure_logger=False` in the test's Alembic config, plus `disable_existing_loggers=False` |
| Test for downgrade was too weak | Only checked that `uploads` was gone | Now checks that only `alembic_version` remains |
| Models changed, migration not yet written | Expected | The agreement test failed, which proved the safety net works |

## 7. Limitations (honest)

- **SQLite allows one writer at a time.** It is fine for a 2-person project and our planned single background worker, but not for many users uploading at once. We have **not measured** how large an upload it handles well. We will measure in M4/M15 and report real numbers.
- **`log_entries.timestamp` is required.** Lines without a usable timestamp go to `parse_errors` instead. If real logs often lack timestamps, we will revisit this in M4.
- **Templates are per upload.** The same pattern in two files is stored twice. This is simpler, but it means no cross-file template statistics.
- **Result tables are designed before the detectors exist.** Columns may change in M7-M10, which is what migrations are for.
- **Offline migration (SQL text output) is not supported.** We only run migrations against a live database.
- **Known open items:** CI does not yet run the dataset generator tests, and there is a harmless httpx deprecation warning in tests.

## 8. How to verify M2 yourself

```powershell
cd backend
alembic upgrade head
alembic current
pytest -v
ruff check .
```

Expected: `alembic current` shows `(head)`, and pytest shows `47 passed`.

## 9. Interview notes

**30-second explanation**
"I designed the database layer of a log-analysis platform: 15 tables in SQLite through SQLAlchemy 2.0, versioned with Alembic, with 47 tests. The interesting parts were timezone safety, migration discipline and honest modeling: results are stored as ranked hypotheses with their evidence, not as claimed root causes."

**Questions you should be ready for**

1. **Why SQLite? Won't it fail at scale?**
   It needs no server, which matches a zero-budget project. Its limit is one writer at a time, and I use WAL mode and a single worker to fit that. I have not measured its scale limits yet and I say so. The ORM and Alembic mean a move to PostgreSQL would mostly change the connection URL and a few migrations.

2. **Why migrations instead of `create_all`?**
   `create_all` can't change an existing table. Migrations record every change, are repeatable and reversible, and live in Git.

3. **What does your models-vs-migrations test protect against?**
   Changing a model and forgetting the migration. The test builds a database from the migrations, compares it with the models, and fails on any difference.

4. **Why store everything in UTC and reject naive datetimes?**
   A naive datetime doesn't say what timezone it is in. Mixing them silently shifts events by hours and breaks correlation between services. So the custom column type raises an error instead of guessing.

5. **How do you avoid orphan rows?**
   Foreign keys with `ON DELETE CASCADE`, enforced by the database (the SQLite foreign-key pragma is on for every connection). Tests check that deleting an upload removes everything below it.

6. **Why is it called `hypotheses`?**
   Logs show correlations, not proof. The name and the stored `evidence` make the output honest and explainable.

7. **Why a JSON column in `log_entries`?**
   Different log sources carry different extra fields. JSON keeps the core columns small and uniform, and lets any format fit.

8. **How do you handle the LLM being wrong?**
   Explanations are stored with `status` and a `grounded` flag that defaults to False. They are only trusted after validation against the evidence, and the system works without an LLM.

9. **What would you do differently?**
   Measure real insert and query speed earlier, and decide on PostgreSQL if the measurements demanded it.

## 10. What comes next (M3)

The file upload API: `POST /api/v1/uploads` that saves the file to disk, enforces the size limit, computes the SHA-256, and creates an `uploads` row, with tests.