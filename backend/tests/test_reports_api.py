"""Tests for the report endpoint (a temporary database, no real analysis)."""

from datetime import UTC, datetime
from typing import Any

import pytest
from test_results_api import World

from app.db.models import AnalysisJob, LlmExplanation


@pytest.fixture
def world(tmp_path: Any) -> World:
    """The world of the results tests, with its first job marked as completed.

    The second job stays queued, so it can be used to test the "not ready" error.
    """
    world = World(tmp_path)
    with world.factory() as session:
        job = session.get(AnalysisJob, world.job_id)
        assert job is not None
        job.status = "completed"
        job.finished_at = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)
        session.commit()
    return world


def test_the_html_report_is_a_download_with_safe_headers(world: World) -> None:
    response = world.client.get(f"/api/v1/jobs/{world.job_id}/report")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["content-disposition"] == (
        f'attachment; filename="loglens-report-job-{world.job_id}.html"'
    )
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "default-src 'none'" in response.headers["content-security-policy"]
    assert "<h2>Incidents</h2>" in response.text
    assert "Test incident" in response.text


def test_inline_shows_the_report_in_the_browser_instead_of_saving_it(world: World) -> None:
    response = world.client.get(f"/api/v1/jobs/{world.job_id}/report", params={"inline": "true"})

    assert response.status_code == 200
    assert response.headers["content-disposition"].startswith("inline;")


def test_the_markdown_report(world: World) -> None:
    response = world.client.get(f"/api/v1/jobs/{world.job_id}/report", params={"format": "md"})

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/markdown")
    assert response.headers["content-disposition"].endswith(f'job-{world.job_id}.md"')
    assert response.text.startswith("# LogLens report: a.log")
    assert "### Incident 1: Test incident" in response.text


def test_the_json_report(world: World) -> None:
    response = world.client.get(f"/api/v1/jobs/{world.job_id}/report", params={"format": "json"})
    body = response.json()

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    assert body["upload"]["filename"] == "a.log"
    assert body["incidents"][0]["detail"]["title"] == "Test incident"


def test_the_report_has_the_same_data_as_the_dashboard_endpoints(world: World) -> None:
    report = world.client.get(f"/api/v1/jobs/{world.job_id}/report", params={"format": "json"})
    detail = world.client.get(f"/api/v1/incidents/{world.incident_id}")
    explanation = world.client.get(f"/api/v1/incidents/{world.incident_id}/explanation")
    timeline = world.client.get(f"/api/v1/jobs/{world.job_id}/timeline")

    body = report.json()
    assert body["incidents"][0]["detail"] == detail.json()
    assert body["incidents"][0]["explanation"] == explanation.json()
    assert body["timeline"] == timeline.json()


def test_a_stored_ai_paragraph_is_included(world: World) -> None:
    with world.factory() as session:
        session.add(
            LlmExplanation(
                incident_id=world.incident_id,
                model="llama3.2:3b",
                prompt_hash="x" * 64,
                status="ok",
                grounded=True,
                explanation="The failures began in orders-api.",
            )
        )
        session.commit()

    response = world.client.get(f"/api/v1/jobs/{world.job_id}/report", params={"format": "md"})

    assert "**AI-written paragraph (optional)**" in response.text
    assert "> The failures began in orders-api." in response.text
    assert "Built with Llama." in response.text


def test_an_unknown_job_gives_a_404(world: World) -> None:
    response = world.client.get("/api/v1/jobs/99999/report")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "JOB_NOT_FOUND"


def test_a_job_that_is_not_completed_gives_a_409(world: World) -> None:
    response = world.client.get(f"/api/v1/jobs/{world.other_job_id}/report")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "REPORT_NOT_READY"


def test_an_unknown_format_is_rejected(world: World) -> None:
    response = world.client.get(f"/api/v1/jobs/{world.job_id}/report", params={"format": "pdf"})
    assert response.status_code == 422
