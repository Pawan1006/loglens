# Milestone 0: Project Foundation

## 1. What this milestone was about

Before building any "smart" features, we needed a solid base: a place to keep our code safely, a clean Python setup, a working web server, automatic tests, and automatic checks on GitHub. Think of it as building the foundation and the plumbing of a house before building the rooms.

At the end of M0 the project can do only one thing: answer "are you alive?" at `/api/v1/health`. But everything around that one feature is professional: it is tested, configurable, logged, handles errors in one consistent way, and is checked automatically on every push.

## 2. What we built

- A Git repository on GitHub, with a `.gitignore` and a `README.md`.
- An isolated Python 3.12 environment (virtual environment) for the backend.
- A FastAPI web application with a health-check endpoint.
- Automated tests with pytest (15 tests).
- Settings loaded from environment variables and a `.env` file, including a configurable upload size limit.
- Logging with a readable format.
- A uniform error format and a unique request ID for every request.
- A GitHub Actions workflow (CI) that runs code checks and tests on every push.

## 3. Tools we chose and why

| Tool | What it is | Why we chose it |
|---|---|---|
| Git and GitHub | Saves the history of our code and lets two people share it | Free, standard everywhere, and required for CI |
| Python 3.12 | Programming language | The team knows Python; 3.12 is current and supported |
| Virtual environment (`.venv`) | A private copy of Python and libraries for one project | Keeps projects from interfering with each other; others can recreate it exactly |
| FastAPI | Web framework for building the API | Fast, modern, and builds the `/docs` page automatically |
| Uvicorn | The server that runs FastAPI | FastAPI needs a server to listen for requests |
| Pydantic | Checks that data has the right shape | Used by FastAPI for requests and responses |
| pydantic-settings | Reads settings from environment variables | Typed, validated configuration with almost no code |
| pytest | Test runner | Simple tests with plain `assert` statements |
| HTTPX (via TestClient) | Lets tests call the API without starting a server | Fast tests |
| Ruff | Checks code style and formats code | One free tool replaces several; keeps code consistent |
| GitHub Actions | Runs our checks automatically on GitHub | Free for our usage, and catches mistakes early |

## 4. Folder structure at the end of M0

```
LogLens/
├── .github/workflows/ci.yml     # automatic checks on GitHub
├── .gitignore                   # files Git must never track
├── README.md
└── backend/
    ├── pyproject.toml           # dependencies and tool settings
    ├── .env.example             # documented settings (committed)
    ├── .env                     # your local settings (NOT committed)
    ├── .venv/                   # private Python environment (NOT committed)
    ├── app/
    │   ├── main.py              # builds the app, adds /api/v1/health
    │   └── core/
    │       ├── config.py        # settings (log level, upload size limit, ...)
    │       ├── logging.py       # log format
    │       ├── errors.py        # error classes and error handlers
    │       └── middleware.py    # request IDs and request log lines
    └── tests/
        ├── conftest.py          # shared test setup (the "client")
        ├── test_health.py
        ├── test_config.py
        ├── test_logging.py
        ├── test_errors.py
        └── test_request_id.py
```

## 5. What we did, step by step

### Step 1: Repository and Python environment
**What:** Created the project folder, started a Git repository, added `.gitignore` and `README.md`, created a virtual environment, and pushed to GitHub.
**Why:** Git protects our work and lets two people collaborate. The virtual environment keeps our libraries separate from everything else on the computer. `.gitignore` makes sure secrets, databases, and the huge `.venv` folder never reach GitHub.

### Step 2: FastAPI skeleton with a health endpoint
**What:** Wrote `pyproject.toml` (the project's settings and dependency list), installed FastAPI and friends, and created `app/main.py` with `GET /api/v1/health` returning `{"status": "ok"}`.
**Why:** A health endpoint is the smallest useful API. It proves the whole chain works (install, server, URL, response). The path starts with `/api/v1/` so we can change the API later without breaking old users.

### Step 3: First automated tests
**What:** Added pytest and tests that call the API and check the response. We also made a test fail on purpose.
**Why:** Tests check the code in seconds, every time, without opening a browser. Seeing a test fail once proves it can fail, so a passing test means something.

### Step 4: Configuration and logging
**What:** Created a `Settings` class that reads values such as `LOGLENS_MAX_UPLOAD_SIZE_MB` from environment variables or a `.env` file. Added logging with one consistent format.
**Why:** Values like the upload size limit should be changeable without editing code. Pydantic validates them at startup (for example, the limit must be between 1 and 2048 MB), so a bad value fails immediately with a clear message. The order of priority is: environment variable, then `.env`, then the default in the code. Logging replaces `print`, so we can control detail and later find problems.

### Step 5: Uniform errors and request IDs
**What:** Every error now returns the same JSON shape (`code`, `message`, `details`, `request_id`). Every request gets a random ID, returned in the `X-Request-ID` header and written in the log line for that request.
**Why:** The frontend can handle all errors in one way. If something breaks, the request ID leads straight to the right log line. Unexpected errors show only a generic message to the user while the full details go into the log, so internal information is never leaked.
**Process note:** We first wrote a more advanced version of this step, then replaced it with a simpler, easier-to-read version, because readable code matters more to us than clever code.

### Step 6: Continuous Integration (CI)
**What:** Added `.github/workflows/ci.yml`. On every push, GitHub starts a clean Linux machine, installs the project, runs `ruff check`, `ruff format --check`, and `pytest`.
**Why:** "It works on my computer" is not proof. CI checks on a clean machine, and it checks both teammates' code the same way. From now on, a milestone is not done until CI is green.

## 6. Key ideas in simple words

- **Commit:** a saved snapshot of the project, with a message saying what changed.
- **Virtual environment:** a private toolbox for one project.
- **Endpoint:** a URL the API answers, for example `/api/v1/health`.
- **Middleware:** code that runs around every request, before and after the real handler.
- **Exception handler:** a function that decides what the user sees when an error happens.
- **Environment variable:** a setting stored outside the code.
- **Fixture (pytest):** a helper that prepares something a test needs, such as the test client.
- **CI:** a robot that re-runs our checks every time we push.

## 7. Problems we faced and how we solved them

**Problems we actually hit**

1. **Python 3.10 instead of 3.12.** The computer had Python 3.10.11. It would have worked, but 3.10 no longer gets security fixes. *Fix:* installed Python 3.12 next to it, deleted `.venv`, recreated it with `py -3.12 -m venv .venv`. Checking early is much cheaper than switching later.
2. **VS Code showed "Import could not be resolved" warnings.** The code was fine (tests passed), but VS Code was looking at the wrong Python. *Fix:* Ctrl+Shift+P, "Python: Select Interpreter", choose `backend\.venv`. We also added `.vscode/settings.json` to make it permanent.
3. **A `httpx` deprecation warning in pytest.** It comes from a library change and is not an error in our code. *Decision:* left as is; verify before changing any dependency (see open items).
4. **`ruff format` reformatted a file after we copied code.** *Fix:* run `ruff format .`, re-run the tests, and commit the formatted result. Formatting is purely cosmetic, but CI checks it, so it must be committed.
5. **The project folder moved** (now `E:\My project\LogLens\loglens`). Paths in commands must match the real location. Nothing else needed changing.

**Problems you might hit on another computer**

- **`python` is not recognized:** Python is not installed or not on PATH. Reinstall with "Add python.exe to PATH" ticked, and turn off the Microsoft Store `python.exe` alias in Windows settings.
- **`Activate.ps1` says scripts are disabled:** run `Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned` once.
- **`.venv` shows up in `git status`:** `.gitignore` is missing or misnamed (it must be exactly `.gitignore`).
- **Port 8000 already in use:** start the server with `--port 8001`.
- **`curl` behaves strangely in PowerShell:** type `curl.exe`.
- **CI is red but tests pass locally:** open the failed step in the GitHub Actions tab. The usual cause is formatting; run `ruff format .` and push.

## 8. Known limitations and open items

- The `httpx` deprecation warning in pytest has not been investigated yet. We will check what the replacement is before changing any dependency.
- `.vscode/settings.json` is not committed (it is in `.gitignore`), so each teammate sets it up on their own computer.
- CI currently checks only the `backend` folder. It will be extended when the dataset generator and the frontend need checks too.
- There is no database, upload, or analysis feature yet. That begins in later milestones.

## 9. How to run everything (cheat sheet)

Run in the VS Code terminal from `backend`, with the venv active (the prompt shows `(.venv)`):

- Start the server: `uvicorn app.main:app --reload --no-access-log`
- Health check in a browser: `http://127.0.0.1:8000/api/v1/health`
- Interactive API docs: `http://127.0.0.1:8000/docs`
- Run tests: `pytest -v`
- Check code: `ruff check .`
- Format code: `ruff format .`

## 10. Definition of done (all met)

- [x] `pytest` passes locally (15 tests) and in CI.
- [x] `ruff check` and `ruff format --check` pass.
- [x] The health endpoint works in the browser.
- [x] Settings, logging, uniform errors and request IDs are in place and tested.
- [x] Everything is committed and pushed, and the GitHub Actions run is green.