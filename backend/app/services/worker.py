"""The background worker: picks up queued jobs and runs the analysis pipeline.

The logic is in plain functions (process_next_job, run_pipeline), so tests can run a job
without any thread. The Worker class only adds the thread that calls process_next_job in a
loop.
"""

import logging
import threading
from collections.abc import Callable
from pathlib import Path

from sqlalchemy.orm import Session, sessionmaker

from app.anomaly.robust_zscore import DEFAULT_THRESHOLD
from app.clustering.agglomerative import DEFAULT_DISTANCE_THRESHOLD
from app.db.models.analysis_job import AnalysisJob
from app.db.models.upload import Upload
from app.features.windows import (
    DEFAULT_WINDOW_SECONDS,
    MAX_WINDOW_SECONDS,
    MIN_WINDOW_SECONDS,
    TooManyWindowsError,
)
from app.parsing.format_detection import UnsupportedFormatError
from app.ranking.scoring import ONSET_SCALE_SECONDS, SIGNAL_WEIGHTS
from app.services.anomalies import DETECTOR_NAME, MIN_WINDOW_COVERAGE, save_anomalies
from app.services.clusters import ALGORITHM_NAME, save_clusters
from app.services.features import save_windows
from app.services.incidents import MAX_GAP_WINDOWS, build_incidents
from app.services.ingest import ingest_upload
from app.services.jobs import (
    claim_next_job,
    complete_job,
    fail_job,
    recover_stuck_jobs,
    update_progress,
)
from app.services.ranking import rank_incidents
from app.services.storage import resolve_stored_path
from app.services.templates import assign_templates

logger = logging.getLogger(__name__)

# How long the worker sleeps when the queue is empty.
POLL_SECONDS = 1.0

# Shown to the user when something unexpected breaks. The details go to the server log.
UNEXPECTED_MESSAGE = "An unexpected error stopped the job. Details are in the server log."


class JobError(Exception):
    """A problem that we can explain to the user in plain words."""


# --- The stages of the pipeline ---------------------------------------------------------------


def parsing_stage(session: Session, job: AnalysisJob, data_dir: Path) -> None:
    """Read the uploaded file and save its entries (the ingest service does the work)."""
    upload = session.get(Upload, job.upload_id)
    if upload is None:
        raise JobError("The upload no longer exists.")

    path = resolve_stored_path(data_dir, upload.stored_path)
    if not path.is_file():
        raise JobError("The uploaded file is missing from storage.")

    result = ingest_upload(session, upload.id, path)
    if result.status == "failed":
        raise JobError(
            f"No log entries could be read from the file ({result.problems} lines could not "
            "be parsed). See the parse errors of the upload."
        )


def templates_stage(session: Session, job: AnalysisJob, _data_dir: Path) -> None:
    """Group the log messages into templates (the same sentence with variable parts masked)."""
    assign_templates(session, job.upload_id)


def features_stage(session: Session, job: AnalysisJob, _data_dir: Path) -> None:
    """Count what each service logged in each time window."""
    parameters = dict(job.parameters or {})
    window_seconds = parameters.get("window_seconds", DEFAULT_WINDOW_SECONDS)

    # The value comes from the database, so check it again (a bool is not a number here).
    is_whole_number = isinstance(window_seconds, int) and not isinstance(window_seconds, bool)
    if not is_whole_number or not MIN_WINDOW_SECONDS <= window_seconds <= MAX_WINDOW_SECONDS:
        raise JobError(
            "window_seconds must be a whole number between "
            f"{MIN_WINDOW_SECONDS} and {MAX_WINDOW_SECONDS}."
        )

    # Write down the value that is really used, so the result can be reproduced.
    job.parameters = {**parameters, "window_seconds": window_seconds}
    session.commit()

    try:
        save_windows(session, job, window_seconds)
    except TooManyWindowsError as error:
        raise JobError(str(error)) from None


def clusters_stage(session: Session, job: AnalysisJob, _data_dir: Path) -> None:
    """Group the templates of warnings and errors into error clusters."""
    # Write down the settings used, so the result can be reproduced.
    job.parameters = {
        **(job.parameters or {}),
        "cluster_algorithm": ALGORITHM_NAME,
        "cluster_distance_threshold": DEFAULT_DISTANCE_THRESHOLD,
    }
    session.commit()

    save_clusters(session, job, DEFAULT_DISTANCE_THRESHOLD)


def anomalies_stage(session: Session, job: AnalysisJob, _data_dir: Path) -> None:
    """Find windows where a service behaved unusually and store them."""
    # Write down the settings used, so the result can be reproduced.
    job.parameters = {
        **(job.parameters or {}),
        "detector": DETECTOR_NAME,
        "anomaly_threshold": DEFAULT_THRESHOLD,
        "min_window_coverage": MIN_WINDOW_COVERAGE,
    }
    session.commit()

    save_anomalies(session, job, DEFAULT_THRESHOLD)


# A stage is a function that gets the session, the job and the data folder.
StageFunction = Callable[[Session, AnalysisJob, Path], None]


def correlation_stage(session: Session, job: AnalysisJob, _data_dir: Path) -> None:
    """Group the anomalies into incidents."""
    # Write down the setting used, so the result can be reproduced.
    job.parameters = {
        **(job.parameters or {}),
        "incident_max_gap_windows": MAX_GAP_WINDOWS,
    }
    session.commit()

    build_incidents(session, job, MAX_GAP_WINDOWS)


def ranking_stage(session: Session, job: AnalysisJob, _data_dir: Path) -> None:
    """Rank the services of each incident as hypotheses about where it started."""
    # Write down the settings used, so the result can be reproduced.
    job.parameters = {
        **(job.parameters or {}),
        "ranking_weights": SIGNAL_WEIGHTS,
        "ranking_onset_scale_seconds": ONSET_SCALE_SECONDS,
    }
    session.commit()

    rank_incidents(session, job)


# Later milestones add their stages here: the LLM explanation, and so on.
PIPELINE_STAGES: list[tuple[str, StageFunction]] = [
    ("parsing", parsing_stage),
    ("templates", templates_stage),
    ("clusters", clusters_stage),
    ("features", features_stage),
    ("anomalies", anomalies_stage),
    ("correlation", correlation_stage),
    ("ranking", ranking_stage),
]


# --- Running one job -------------------------------------------------------------------------


def run_pipeline(session: Session, job: AnalysisJob, data_dir: Path) -> None:
    """Run every stage in order, recording progress, and mark the job completed."""
    total = len(PIPELINE_STAGES)
    for index, (name, stage_function) in enumerate(PIPELINE_STAGES):
        update_progress(session, job.id, name, 100 * index // total)
        stage_function(session, job, data_dir)
    complete_job(session, job.id)


def process_next_job(session_factory: sessionmaker[Session], data_dir: Path) -> bool:
    """Run the oldest queued job, if there is one. Returns True if a job was handled.

    Whatever goes wrong, the job ends as 'failed' with a message, and this function returns
    normally, so the worker can go on with the next job.
    """
    with session_factory() as session:
        job = claim_next_job(session)
        if job is None:
            return False

        job_id = job.id
        try:
            run_pipeline(session, job, data_dir)
        except JobError as error:
            session.rollback()
            fail_job(session, job_id, str(error))
        except UnsupportedFormatError as error:
            session.rollback()
            fail_job(session, job_id, f"The file format is not supported: {error}")
        except Exception:
            # A bug or a database problem. The user gets a generic message, we get the traceback.
            logger.exception("Job %s failed unexpectedly", job_id)
            session.rollback()
            fail_job(session, job_id, UNEXPECTED_MESSAGE)
        return True


# --- The thread ---------------------------------------------------------------------------------


class Worker:
    """Runs process_next_job in a background thread until it is stopped."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        data_dir: Path,
        poll_seconds: float = POLL_SECONDS,
    ) -> None:
        self._session_factory = session_factory
        self._data_dir = data_dir
        self._poll_seconds = poll_seconds
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        """Fail the jobs left 'running' by an earlier crash, then start the thread."""
        if self.is_running:
            return

        with self._session_factory() as session:
            recovered = recover_stuck_jobs(session)
        if recovered:
            logger.warning("%d job(s) were interrupted by a restart and marked failed", recovered)

        self._stop_event.clear()
        # daemon=True: the thread never keeps the program alive when the server exits.
        self._thread = threading.Thread(target=self._loop, name="loglens-worker", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 10.0) -> None:
        """Ask the thread to stop and wait for it. A job in progress may need longer."""
        self._stop_event.set()
        if self._thread is None:
            return
        self._thread.join(timeout)
        if not self._thread.is_alive():
            self._thread = None

    def _loop(self) -> None:
        logger.info("Worker started")
        while not self._stop_event.is_set():
            try:
                did_work = process_next_job(self._session_factory, self._data_dir)
            except Exception:
                logger.exception("The worker hit an unexpected error")
                did_work = False

            if not did_work:  # nothing to do (or something broke): wait before looking again
                self._stop_event.wait(self._poll_seconds)
        logger.info("Worker stopped")
