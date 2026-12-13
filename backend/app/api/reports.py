"""Endpoint that downloads the report of a finished analysis.

Only the visitor who owns the analysis can download its report.
"""

from enum import StrEnum
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.api.jobs import JobNotFound
from app.api.visitors import current_visitor
from app.db.models import Visitor
from app.reports.data import build_report
from app.reports.html_report import CSP, render_html
from app.reports.markdown import render_markdown
from app.services.ownership import owned_job

router = APIRouter(prefix="/api/v1", tags=["reports"])


class ReportFormat(StrEnum):
    MARKDOWN = "md"
    HTML = "html"
    JSON = "json"


# For each format: the media type and the file extension.
FORMATS = {
    ReportFormat.MARKDOWN: ("text/markdown", "md"),
    ReportFormat.HTML: ("text/html", "html"),
    ReportFormat.JSON: ("application/json", "json"),
}


@router.get("/jobs/{job_id}/report")
def download_report(
    job_id: int,
    db: Annotated[Session, Depends(get_db)],
    visitor: Annotated[Visitor | None, Depends(current_visitor)],
    report_format: Annotated[ReportFormat, Query(alias="format")] = ReportFormat.HTML,
    inline: bool = False,
) -> Response:
    """The report of one of your completed jobs as HTML, Markdown or JSON.

    By default the browser saves it as a file. With inline=true it shows it in the tab.
    The report never calls the AI model: it only contains what is already stored.
    """
    # Ownership first: a stranger gets "not found" even for a job that is still running,
    # so the "not ready" answer cannot be used to find out which jobs exist.
    if owned_job(db, visitor, job_id) is None:
        raise JobNotFound
    report = build_report(db, job_id)  # raises JOB_NOT_FOUND (404) or REPORT_NOT_READY (409)

    if report_format is ReportFormat.MARKDOWN:
        body = render_markdown(report)
    elif report_format is ReportFormat.HTML:
        body = render_html(report)
    else:
        body = report.to_json()

    media_type, extension = FORMATS[report_format]
    disposition = "inline" if inline else "attachment"
    headers = {
        # The file name never contains text from the upload, only the job number.
        "Content-Disposition": f'{disposition}; filename="loglens-report-job-{job_id}.{extension}"',
        "Cache-Control": "no-store",  # reports are sensitive: do not keep them in caches
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": CSP,
    }
    return Response(content=body, media_type=media_type, headers=headers)
