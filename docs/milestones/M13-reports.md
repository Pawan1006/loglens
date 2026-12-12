# M13 — Reports (Markdown, HTML, JSON)

## What we built, in simple words
After an analysis finishes, LogLens can now produce a **report**: one file you can read, keep, print or send to a teammate. It contains the summary, a timeline chart, every incident with its ranked root-cause hypotheses and evidence, the anomalies, the windows with errors, and an honest list of limitations.

You get it in three formats:
- **HTML**: a single self-contained page (inline CSS, inline SVG chart, no JavaScript). Print it to PDF from the browser.
- **Markdown**: plain text that works in VS Code, GitHub and wikis.
- **JSON**: the same data for other programs.

Endpoint: `GET /api/v1/jobs/{job_id}/report?format=html|md|json&inline=true|false`.
The dashboard has a **Report** card with "View report" and three download links.

## How it works
1. `app/reports/data.py` builds one `ReportData` object (`build_report`). It calls the **same functions** the dashboard endpoints use (`get_timeline`, `load_incidents`, `get_incident`, `get_explanation`), so the report and the dashboard cannot disagree.
2. Three renderers turn that object into text: `markdown.py`, `html_report.py` (with `svg_chart.py` for the timeline) and `ReportData.to_json()`.
3. `app/api/reports.py` serves it with safe headers.
4. The frontend (`ReportActions.tsx`) only shows plain links built by `reportUrl`.

## Why we chose this
| Choice | Reason |
|---|---|
| Backend builds the report | One source of truth; works from curl, scripts and the dashboard. |
| HTML + print-to-PDF, no PDF library | Zero cost, no new dependency, nothing heavy to install or secure. |
| Inline SVG, no JavaScript | The report can never run code, and the file works offline. |
| Report never calls the AI model | A report must be fast, free and repeatable. It includes the AI paragraph only if one is already stored. |
| Reuse the API functions | Prevents two versions of the truth. |
| Plain links in the dashboard | No loading state or fetch code to get wrong. |

## Security decisions
- Everything that came from the logs (messages, service names, file name) is untrusted. Markdown uses `escape()`/`code()`. HTML uses `html.escape`.
- Response headers: `Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'`, `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`. The HTML also carries the same CSP in a `<meta>` tag.
- The download file name is built only from the job id (`loglens-report-job-4.md`), never from upload text.
- Reports are sensitive. Redaction is pattern-based, so a secret in an unusual format could slip through. Treat reports like the logs.
- The AI paragraph keeps its notice ("may be wrong", model name) and "Built with Llama." in the report.

## Problems we faced and how we fixed them
1. **Ruff `ISC004` (10 times).** Implicit string concatenation inside lists needs parentheses. Fixed with `ruff check --fix --unsafe-fixes app\reports` (it only adds parentheses), then `ruff format`.
2. **A wrong test of mine.** I asserted the text "AI-written paragraph" was absent when there was no AI paragraph, but the "How to read" section legitimately mentions it. Fixed by checking for the heading marker `**AI-written paragraph (optional)**` instead. Lesson: test the thing that identifies the section, not a phrase that can appear elsewhere.
3. **`models` is a package, not a file.** I had guessed the path. We printed the real files first (read-only `Get-Content`) before writing tests. Lesson: read the real code before writing tests against it.
4. **Raw `&lt;NUM&gt;` in Markdown.** Log templates contain `<NUM>`. Escaping is correct, but plain editors show the escape. Preview renders it properly.

## Limitations (honest list)
- The report is built on demand and reflects only what is stored. An AI paragraph appears only if you generated it before opening the report.
- No built-in PDF; use the browser's Print → Save as PDF.
- At most 50 incidents and 60 rows per table; the report says when something was left out.
- The chart draws error counts only. Hover tooltips exist only for windows with errors or anomalies.
- If the backend is down, a report link opens a raw error page instead of a friendly message.
- The HTML report opens from the API address. Escaping, the CSP and the absence of cookies are what keep that safe.
- Signal labels exist in two places (Python and `frontend/src/lib/signals.ts`) and summary wording is duplicated between the Markdown and HTML renderers. Both must be changed together.
- AI paragraph wording is not stable between runs, and "first problem" times in the facts can precede the incident start. The ranking and the evidence are the result; the AI text is optional help.
- CI does not run the dataset generator tests or the `try_*` scripts.

## Tests added
- `test_report_markdown.py` (15), `test_report_html.py` (13), `test_reports_api.py` (9).
- Frontend: `reports.test.ts` (2), `ReportActions.test.tsx` (2).
- Totals at the end of M13: backend 725 passed + 1 xfailed, frontend 68 tests in 11 files.

## Interview notes
- **"Why not generate PDFs on the server?"** It needs a heavy dependency (a headless browser or a native library) and adds attack surface. A self-contained HTML page prints to PDF with no cost, and the same renderer feeds both.
- **"How do you stop log content from attacking the report reader?"** Treat all log text as untrusted: escape on output in each format, add a CSP that forbids scripts, set `nosniff`, and avoid user text in file names.
- **"How do you keep the report consistent with the UI?"** The report calls the same service functions as the API endpoints, and a test compares the report with the dashboard endpoints.
- **"Why plain `<a href>` instead of fetch?"** The server already sends the correct headers. A link gives the browser's own download and error handling, and has less code to get wrong.
- **"What does a report not prove?"** It shows ranked hypotheses with evidence, not proof of cause. The limitations section says so.
- **"What would you improve?"** Server-side PDF if users demand it, a friendlier error when the backend is down, one shared source for signal labels, and prompt tuning to stabilise the AI paragraph.