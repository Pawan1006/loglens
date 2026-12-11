# M12 — The dashboard (React + TypeScript)

## What this milestone is

Until M11, LogLens was a backend you could only use with a terminal. M12 adds the first
screen on top of it. In a browser you can now:

1. upload a log file,
2. start the analysis and watch the progress bar,
3. see a timeline of errors with the incident marked,
4. see the incidents, with ranked root-cause hypotheses and the evidence for each,
5. read the rule-based explanation, and optionally ask the local AI for one extra paragraph.

Nothing here is new analysis. The dashboard only shows what the backend already computes.
That is on purpose: the rule-based explanation and the evidence are the product, and the screen
must never hide them.

## How it works, in simple words

```
Browser (React page)
   |  calls /api/v1/...  (relative URLs)
   v
Vite dev server (port 5173)  --forwards /api-->  FastAPI backend (port 8000)
```

- In development the browser only talks to Vite. Vite forwards every `/api` request to the
  backend. Because of this there is no CORS setup at all.
- `src/api/client.ts` is the only place that calls `fetch`. Pages call small typed functions
  (`uploadLog`, `startAnalysis`, `getJob`, ...). Every failure becomes an `ApiError` with the
  backend's error code and message, so the screens can show something useful.
- `useLoad(load)` is a small hook that loads data once and reports `loading`, `ready` or
  `error`. Components use it so they never write the same loading code twice.
- `AnalyzePanel` starts the job and then asks the server for an update every second until the
  job is `completed` or `failed`. The results are shown because the job is completed (derived
  from the job), not because a separate "show results" switch was set. That avoids a whole
  class of "the screen and the data disagree" bugs.

### What was added in the backend

Three read-only endpoints, all in `backend/app/api/results.py`:

| Endpoint | Returns |
|---|---|
| `GET /api/v1/jobs/{id}/incidents` | the incidents of a job, each with its top hypothesis |
| `GET /api/v1/incidents/{id}` | one incident with all ranked hypotheses and their signals |
| `GET /api/v1/jobs/{id}/timeline` | per-window counts (all services summed), anomalies, incident time ranges |

Totals per window are computed with SQL `SUM ... GROUP BY`, and all top hypotheses are loaded
with one query, so the number of queries does not grow with the number of incidents.
`tests/test_results_api.py` (10 tests) uses two jobs, so it also checks that one job's data
never leaks into another's.

### The screens

- **Upload form**: file picker (`.log .txt .json .jsonl .csv`), source time zone (default UTC).
  The result says "Upload saved" or "Already uploaded" (the server recognizes the same file by
  its hash).
- **Analyze + progress**: a native `<progress>` bar, a plain-language stage name
  ("Looking for unusual windows"), and a "Try again" button if asking for an update fails.
- **Timeline**: columns for errors per 60-second window, the incident as a shaded band, a dot
  under every window that has an anomaly, hover and keyboard tooltips, and a table view with
  the same data.
- **Incidents**: a list; with exactly one incident it opens automatically. The detail shows
  ranked hypotheses and, for each, the signals as "label: value x weight = contribution", so
  the score can be checked by hand.
- **Explanation**: the rule-based summary, reasons with evidence ids (E1, E2, ...), next checks
  and caveats, a collapsible list of all facts, and the dashed "AI-written paragraph
  (optional)" box. The AI text always carries the model name and a "may be wrong" notice, and
  "Built with Llama" when the model is a Llama model.

## Why these choices

- **TypeScript instead of JavaScript.** The backend sends about a dozen response shapes. With
  types, a misspelled field name is a build error, not a blank spot on the screen. The cost is
  a little more typing and some new rules (for example `import type`).
- **Vite + React.** Vite starts fast and builds small bundles (238 kB of JavaScript, 74 kB
  compressed). React is the most common choice, so help and examples are easy to find.
- **No router and no state library.** There is one page and a few pieces of state. Adding
  libraries would be more to learn and maintain than the problem needs. The price: refreshing
  the browser forgets which upload you were looking at (see Limitations).
- **Polling instead of WebSockets.** The job takes a few seconds to a minute. Asking once a
  second is simple, easy to test and easy to stop. WebSockets would add a server feature, more
  failure modes and more tests for no visible gain.
- **A hand-built SVG chart instead of a chart library.** The chart is one column series, one
  shaded band and one dot row. About 250 lines of code, no new dependency, no license to
  check, and we know exactly what every mark means.
- **Chart honesty rules.** One axis and one measure (errors). Warnings and entry counts are in
  the tooltip and table, not on a second axis. Columns are thin. Anomalies are dots in their
  own row below the baseline, so they never hide a column. Every number visible on hover is
  also in the table view, so nothing depends on a mouse.
- **Colors.** Two series colors (blue for errors, orange for anomalies) were checked with a
  palette validator for light and dark. All checks pass. One warning: orange on white is 2.88:1
  contrast, below 3:1. That is acceptable only because the chart also has a legend, a tooltip
  and a table view, so color is never the only carrier of meaning.
- **Results are labeled as ranked hypotheses**, never as "the cause". The screen shows the
  confidence word and the contribution of every signal.

## Tests and CI

- Frontend: Vitest, 64 tests in 9 files (`npm test`):
  - pure helpers: chart axis/ticks/column path/time mapping, formatting, job wording, labels;
  - the API client with a fake `fetch`: success, API error body, empty 502 (backend down),
    non-JSON error, network failure, upload 201 vs 200, request bodies;
  - `useLoad` (loading, ready, error, loads only once);
  - `JobProgress`, `AnalyzePanel` (with a fake clock: polling to completion, a failed start, a
    failed poll and "Try again", a failed job), and `TimelineChart` (empty case, number of
    columns and dots, tooltip content on focus).
- Backend: 688 passed, 1 expected failure (xfail) after the new endpoints.
- CI: `.github/workflows/ci.yml` now has a second job, `frontend`, that runs `npm ci`,
  `npm run lint`, `npm test` and `npm run build`, next to the existing backend job.

## Problems we faced and how we solved them

| Problem | Cause | Fix |
|---|---|---|
| `create-vite` asked about a linter and DevTools | New prompts in the template | Chose ESLint (more common, better docs) and no DevTools |
| TypeScript refused constructor parameter properties | `erasableSyntaxOnly` is on in the template | Declared the fields in `ApiError` by hand |
| Lint error about setting state inside an effect | `react-hooks` rule `set-state-in-effect` | Moved to derived state and a polling effect that only sets state in callbacks |
| `Invoke-RestMethod ... | Select-Object` printed blanks | Windows PowerShell 5.1 does not unroll a JSON array | Wrap the call in parentheses: `(Invoke-RestMethod url) | Select-Object ...` |
| 502 Bad Gateway in the browser | The backend had stopped; Vite answers 502 with an empty body | The client turns an empty 5xx into "The backend did not answer properly. Is it running?" |
| Evidence list looked empty when copied | We copied a collapsed `<details>` | A screenshot of the expanded list showed E1-E12 correctly. Not a bug |
| `â€¦` and `Â·` in printed files | PowerShell 5.1 prints UTF-8 files as if they were ANSI | Display problem only; the files and the browser are fine, and the tests do not depend on those characters |
| Pasting a block twice made duplicate fields (earlier, M11) | Insert-only edits | Since then: whole-file replacements or new files |
| The M11 document was committed without `.md` | A missing extension | Renamed in this milestone's commit |

## What we learned about the AI paragraph (real model, local llama3.2:3b)

We read five real paragraphs (four dev incidents in M11 and the `bad_deploy` incident in M12).

- Two of five **shifted the meaning** slightly while every number stayed correct. "Most
  concentrated" became "most problems" (db_timeout). "In 75% of the failing traces the first
  problem appeared in this service" became "affected in 75% of failing traces" (bad_deploy).
- One was a run-on sentence (memory_leak).
- Some paragraphs left out the confidence level (for example "high confidence").
- The checks (known numbers, known services, banned claim words, retry once, fall back to
  rules) catch invented content, but they cannot catch a re-phrasing that changes meaning.
  This is exactly why the rule-based explanation is always shown first and the AI text is
  optional, labeled and replaceable.

Idea for later (not done, and it must be measured on new incidents, not tuned on these five):
a prompt change that asks the model to state the confidence level and to keep the words
"first problem" instead of "affected".

## Things we noticed

- The facts E5 and E6 show the first problems of `payments` and `api-gateway` at 10:04:50,
  before the incident starts and before `orders-api` at 10:05:06. The "earliest to show
  trouble" signal uses the first *new error group inside the incident*, while those facts show
  the first problem of any kind. Both are correct, but together they can confuse a reader. A
  small wording or ordering change could make it clearer.
- The phrase "0 s after the earliest one" reads awkwardly when a service is itself the earliest.

## Limitations (be honest about these)

- **No routing or URL state.** Refreshing the page forgets the current upload and job. A job
  can still be found through the API, but the screen cannot reopen it yet.
- **Polling every second.** Simple but wasteful for long jobs. There is no back-off.
- **The AI request is one long call.** It can take tens of seconds on a CPU. The button stays
  busy meanwhile, and the server waits up to its timeout (default 120 s).
- **The timeline has no zoom, pan or cap.** A very long log with thousands of windows draws
  very thin columns. The columns show errors only.
- **Results are empty while a job runs.** The screens appear when the job is completed.
- **Only dark/light by the system setting.** There is no toggle.
- **Tests run in a simulated browser** (jsdom). There are no end-to-end tests in a real
  browser. The upload form, incident list/detail and explanation panel have no component tests;
  they were checked by eye.
- **Development setup only.** In production something has to serve the built files and
  forward `/api`. That is part of Docker, milestone M15.
- **Local model.** Slow on CPU, and a 3B model makes occasional wording mistakes, as above.

## How to run it

Two terminals.

```powershell
# Terminal 1: backend (with the virtual environment)
cd "E:\My project\LogLens\loglens\backend"
.\.venv\Scripts\Activate.ps1
python -m uvicorn app.main:app --reload

# Terminal 2: frontend (no virtual environment)
cd "E:\My project\LogLens\loglens\frontend"
npm run dev
```

Open http://localhost:5173. Checks: `npm test`, `npm run lint`, `npm run build` in `frontend`;
`ruff check .`, `ruff format --check .`, `pytest` in `backend`.

## Interview notes

- **Why a typed client in one file?** One place knows the URL prefix, headers and error format.
  Screens stay simple, and tests can fake one module.
- **Why derived state for the results?** "Results are visible" is computed from
  `job.status === 'completed'`. A separate boolean could get out of step with the job.
- **How does polling avoid leaks and races?** The effect has a `cancelled` flag and clears its
  timer in the cleanup. A late answer for an old job is ignored, and polling stops on finished
  jobs and on errors.
- **Why does `load` need `useCallback` in `useLoad`?** The effect depends on `load`. A new
  function on every render would fetch again forever.
- **How did you avoid CORS?** The browser calls its own origin, and the Vite dev server proxies
  `/api` to the backend. In production the same idea is done by a reverse proxy.
- **Why no chart library?** The chart is small and the meaning of each mark matters. A library
  adds a dependency, a license and a look to fight. We wrote about 250 lines and tested the
  math (ticks, column shape, time mapping).
- **How do you make a chart accessible?** Keyboard focus shows the same tooltip as hover; a
  table view holds all the data; color is never the only signal (legend, labels, dot row);
  colors were checked for light and dark and for color-blindness.
- **How did you test code that polls every second?** A fake clock (`vi.useFakeTimers`) moves
  time forward in the test, so the test takes milliseconds.
- **What happens when the backend is down?** The proxy answers an empty 502; the client turns
  it into a clear message; the health badge turns red; the analysis panel offers "Try again".
- **What is the weakest part?** The optional AI paragraph. It can re-phrase a verified
  statement so that the meaning shifts slightly (we found 2 cases in 5). That is why the
  evidence list is always shown first and the paragraph is labeled "may be wrong".
- **What would you do next?** URL routes so a result can be bookmarked, a report export,
  zoom for long timelines, an end-to-end test in a real browser.