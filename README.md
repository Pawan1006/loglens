# LogLens

**Intelligent log anomaly detection and root cause analysis.**

Upload a log file. LogLens finds the unusual moments, groups the errors, links them into
incidents, and ranks the services most likely to be the cause, with the evidence behind each
guess. An optional AI paragraph, written by a model running on your own computer, can explain an
incident in plain words. **Everything works without the AI.**

The results are **ranked hypotheses, not proof**. LogLens tells you where to look first.

## What it does

1. **Reads** LOG, TXT, JSON, JSONL and CSV files (ISO-timestamp and syslog-style text lines
   included), turns them into one common shape, and **masks secrets** (emails, IP addresses,
   tokens, card numbers, passwords, private keys) before anything is stored.
2. **Finds patterns**: groups similar messages into templates and similar errors into clusters.
3. **Counts per time window** and flags unusual windows with statistical detectors.
4. **Correlates** anomalies of different services into incidents.
5. **Ranks likely root causes** with a transparent score: every score lists its signals
   (who failed first, who was flagged, trace order, and so on).
6. **Shows it** in a React dashboard (timeline, incidents, evidence) and **exports a report** as
   HTML, Markdown or JSON.
7. **Keeps each visitor's data private** with anonymous browser sessions (no login), and gives
   every visitor a history of their own uploads.

The pipeline works for any kind of log, not only one product or domain.

## Run it with Docker (one command)

You need Docker with Compose. Then, in this folder:

```bash
docker compose up --build
```

Open **http://localhost:8080**. Stop with `Ctrl+C`.

- `docker compose down` stops it and **keeps** your data (it lives in the volume `loglens-data`).
- `docker compose down -v` stops it and **deletes** the volume, with all uploads and results.
- Only the website (port 8080) is published. The API is reachable through it under `/api/`.
- Plain HTTP on your own computer is fine. If you put LogLens on a network, put an HTTPS reverse
  proxy in front of it and set `LOGLENS_COOKIE_SECURE=true`.

### Change settings

Create a file named `.env` next to `docker-compose.yml` with only the lines you want to change:

| Setting | Default | Meaning |
|---|---|---|
| `LOGLENS_MAX_UPLOAD_SIZE_MB` | `100` | Largest file one upload may have |
| `LOGLENS_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` |
| `LOGLENS_COOKIE_SECURE` | `false` | Set `true` when served over HTTPS |
| `LOGLENS_OLLAMA_URL` | `http://host.docker.internal:11434` | Where the optional AI model runs |
| `LOGLENS_OLLAMA_MODEL` | `llama3.2:3b` | The model name |

Outside Docker, the backend also understands `LOGLENS_DATA_DIR`, `LOGLENS_DATABASE_URL`,
`LOGLENS_RUN_WORKER`, `LOGLENS_SESSION_DAYS` and `LOGLENS_OLLAMA_TIMEOUT_SECONDS`.

## Run it for development (without Docker)

You need Python 3.11 or newer and Node.js 22. The commands below are for Windows PowerShell;
on Linux or macOS activate the virtual environment with `source .venv/bin/activate`.

**Terminal 1, the backend:**

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
alembic upgrade head
python -m uvicorn app.main:app --reload
```

The API runs on http://localhost:8000 (interactive API docs at http://localhost:8000/docs).

**Terminal 2, the frontend:**

```powershell
cd frontend
npm install
npm run dev
```

Open **http://localhost:5173**. Vite forwards `/api` to the backend, so no CORS setup is needed.

Four small sample logs are in `datasets/samples/`: `bad_deploy.jsonl`, `db_timeout.jsonl`,
`normal_baseline.jsonl` and `storage_outage.log`. Upload one to try LogLens.

## The optional AI paragraph

LogLens can ask a small language model for a short written summary of an incident. The model runs
**on your computer** through [Ollama](https://ollama.com), so your logs never go to an outside
service. Only the redacted facts of the incident are sent to it.

```bash
ollama pull llama3.2:3b
```

- The model is **never bundled** in this repository or in the Docker images. Each person downloads
  it themselves and accepts its license.
- AI text is always labeled with the model name and "may be wrong"; the rule-based evidence is
  the source of truth. **Built with Llama.**
- With Docker on Linux, Ollama listens only on localhost by default. Start it with
  `OLLAMA_HOST=0.0.0.0` so the container can reach it. Docker Desktop on Windows and macOS
  reaches it without this.

## Privacy and sessions

- Secrets are replaced by placeholders such as `[EMAIL]` and `[IP]` **before** anything is stored.
- A visitor is an anonymous browser session: a random secret in an HttpOnly cookie. Only a hash of
  it is stored. Every upload, analysis and report belongs to one visitor, and another visitor's
  data looks like "not found" (404), never "forbidden".
- Per visitor: at most 20 uploads kept at once and 2 analyses waiting or running (constants in
  `backend/app/services/limits.py`). Deleting an upload frees a slot.
- There is no login. Clearing cookies or using another browser starts an empty history; the old
  files stay on the server until deleted. Nothing is deleted automatically.

The in-app **Help** button explains all of this to users, with the real limits of the server.

## How it is built

| Part | Technology | Why |
|---|---|---|
| API | FastAPI, Pydantic | Typed requests and responses, automatic docs |
| Database | SQLite (WAL mode), SQLAlchemy 2, Alembic | Zero cost, one file, versioned migrations |
| Background work | A worker thread with a job table in the database | No extra service to run |
| Detection | Robust statistics per time window (scikit-learn for clustering) | Explainable, no GPU |
| Frontend | React 19, TypeScript, Vite | Typed UI and a fast build |
| Packaging | Docker, nginx, Docker Compose | One command, non-root containers |
| Quality | pytest, Ruff, Vitest, ESLint, GitHub Actions | Four checks on every push, plus a Docker smoke test |

```
backend/    the API, the pipeline, the database models and migrations, and the tests
frontend/   the React dashboard
datasets/   a synthetic log generator and small sample logs
docs/       a document for every milestone (what, why, problems, limits, interview notes)
```

### The API in short

`POST /api/v1/uploads` · `GET /api/v1/uploads` · `DELETE /api/v1/uploads/{id}` ·
`POST /api/v1/uploads/{id}/analyze` · `GET /api/v1/jobs/{id}` · `GET /api/v1/jobs/{id}/incidents` ·
`GET /api/v1/jobs/{id}/timeline` · `GET /api/v1/jobs/{id}/report?format=html|md|json` ·
`GET /api/v1/incidents/{id}` · `GET` and `POST /api/v1/incidents/{id}/explanation` ·
`GET /api/v1/info` · `GET /api/v1/health`

Errors always look the same: `{"error": {"code", "message", "details", "request_id"}}`.

## Tests and CI

```powershell
cd backend ; pytest          # the backend tests
cd frontend ; npm test       # the frontend tests
```

GitHub Actions runs four jobs on every push: backend (Ruff and pytest), frontend (ESLint, Vitest
and the production build), and docker (builds both images, starts them with Compose, uploads a
sample log through the real containers, waits for the analysis, reads the results and checks that
a visitor without the cookie gets "not found").

## Known limits

- **Hypotheses, not proof.** Treat the ranking as a starting point for your own investigation.
- **One worker, SQLite.** Analyses run one after another and the database has a single writer.
  This is right for one team or a demo, not for many busy users. Scaling would mean PostgreSQL
  and several workers (the job table already supports that).
- **Speed.** Measured on a laptop with 8 GB of memory (one run each): a 26 MB log took about a
  minute and a 79 MB log about three and a half minutes. Memory stayed under 200 MB.
- **Evaluation.** The detection and ranking were developed and tested on synthetic logs made with
  the generator in `datasets/`. Results on your own logs may differ.
- **Anonymous sessions** are not accounts: no cross-device history and no password reset.
- **HTTPS** is not included in the Compose file. Add a reverse proxy for anything beyond localhost.

## Documentation

Each milestone has a short document in `docs/milestones/`: what it does in simple words, how it
works, the problems met and how they were fixed, the limits, and interview notes.

## License

No license has been chosen yet, so all rights are reserved by the authors until one is added.
The sample logs are synthetic. Any language model you download for the optional AI paragraph has
its own license.