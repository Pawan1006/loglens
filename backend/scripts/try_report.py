"""Build the report of a finished job from the real database and save it as Markdown and HTML.

Run it from the backend folder, with the virtual environment on:

    python -m scripts.try_report 4

The files go to data/try_report_job_<id>.md and .html. That folder is not committed.
"""

import sys
from pathlib import Path

from app.api.deps import get_db
from app.reports.data import build_report
from app.reports.html_report import render_html
from app.reports.markdown import render_markdown


def main() -> None:
    if len(sys.argv) != 2 or not sys.argv[1].isdigit():
        print("Usage: python -m scripts.try_report <job id>")
        return
    job_id = int(sys.argv[1])

    db = next(get_db())
    try:
        report = build_report(db, job_id)
    finally:
        db.close()

    folder = Path("data")
    folder.mkdir(parents=True, exist_ok=True)
    markdown_file = folder / f"try_report_job_{job_id}.md"
    html_file = folder / f"try_report_job_{job_id}.html"
    markdown_file.write_text(render_markdown(report), encoding="utf-8")
    html_file.write_text(render_html(report), encoding="utf-8")

    summary = report.summary
    print(f"Report of job {job_id}: {report.upload.filename}")
    print(
        f"  entries={summary.entries} windows={summary.windows} "
        f"anomalies={summary.anomalies} incidents={summary.incidents} "
        f"(shown: {len(report.incidents)})"
    )
    print(f"  Wrote {markdown_file} and {html_file}")


if __name__ == "__main__":
    main()
