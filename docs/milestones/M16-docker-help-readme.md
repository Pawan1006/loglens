# M16: Docker, the Help guide and the README

## What this milestone does, in simple words

Until now, running LogLens meant installing Python and Node, making a virtual environment,
running two servers and remembering several commands. M16 makes it one command:
`docker compose up --build`, then open http://localhost:8080.

It also adds a **Help** button inside the app, so a new user can learn how to use LogLens, what
the limits are, how long their history stays, and what to do when something goes wrong. Finally,
the README explains the whole project to a stranger.

## How it works

- **Backend image.** Python 3.12 slim, the app installed from `pyproject.toml`, running as a
  normal user. On start it runs the database migrations (`alembic upgrade head`) and then starts
  `uvicorn`. It must stay one process: the background worker lives inside the server, and SQLite
  allows one writer.
- **Frontend image, two stages.** Stage one (Node 22) builds the website and is thrown away.
  Stage two (nginx, running as a normal user) serves only the finished files and forwards
  `/api/` to the backend.
- **One front door.** The browser only talks to nginx on port 8080. The backend is not published
  to the outside. Because the website and the API share one address, the session cookie works
  without any CORS setting.
- **Compose.** Two services and one named volume, `loglens-data`, holding the database and the
  uploads. The frontend waits until the backend reports healthy.
- **The AI model is not in Docker.** Ollama runs on the host and the backend reaches it through
  `host.docker.internal`. The Llama model is never bundled (license rule).
- **The Help guide.** A header button switches between the app and the guide. The app is only
  hidden, not removed, so an analysis that is running keeps going and nothing resets. The numbers
  on the guide (file size, upload and analysis limits, session days, model name) come from a new
  `GET /api/v1/info` endpoint, so the guide cannot disagree with the server.
- **CI.** A third job, `docker`, builds both images, starts them with Compose, uploads a sample
  log through the front door, waits for the analysis, reads incidents and the report, and checks
  that a request without the cookie gets 404.

## Problems we met, and how they were handled

- **Docker was not installed on the development laptop** (8 GB of memory, and Docker Desktop is
  heavy). Instead of guessing, the proof lives in CI: the GitHub runner builds and runs the
  containers and fails if the real flow does not work.
- **The Help page must not interrupt work.** Showing it by removing the home screen would reset a
  running analysis in the browser. Hiding it keeps all state. A wrapper with `display: contents`
  keeps the page layout unchanged.
- **Numbers on a help page go stale.** Writing "20 uploads" in the text would be wrong the day
  someone changes the constant. The page reads the real values from the server.
- **Accuracy of the history text.** We could not be sure that the session cookie is renewed when
  the app is used, so the guide says "at least N days" instead of promising more.

## Limits and honest caveats

- Docker was verified by the CI smoke test on Linux. It was not run on the author's Windows
  machine.
- The Compose file serves plain HTTP. Beyond localhost it needs an HTTPS reverse proxy and
  `LOGLENS_COOKIE_SECURE=true`.
- `docker compose down -v` deletes the data volume. There are no automatic backups.
- With Docker on Linux, Ollama must listen on all interfaces (`OLLAMA_HOST=0.0.0.0`) to be
  reached from the container.
- The frontend nginx adds basic security headers but no Content-Security-Policy.
- Still one worker and one SQLite file: fine for a team or a demo, not for heavy shared use.
- The README does not claim detection accuracy, because the only evaluation so far used
  synthetic data.

## Interview notes

- **Why two containers and not one?** Each has one job and its own dependencies (Python or
  nginx). The website image is tiny because the Node build stage is discarded.
- **Why nginx in front?** It serves the static files fast and proxies the API, so the browser
  sees one origin: cookies work and no CORS rules are needed.
- **Why must the backend run as a single process?** The worker thread and SQLite's single writer.
  To scale, move to PostgreSQL and run workers as separate processes that claim jobs from the
  existing job table.
- **Why a named volume?** The data must outlive the container. Rebuilding or recreating the
  containers must not delete a person's uploads.
- **Why run as a non-root user?** If something in the app were exploited, the attacker would not
  be root in the container.
- **How did you test Docker without Docker?** The CI job is a real end-to-end test: upload,
  analyze, read results, and an isolation check through the production setup.
- **Why does the help page call the server?** One source of truth: change a limit once and the
  guide follows.