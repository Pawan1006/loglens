"""Measure how long each pipeline stage takes on a big log file, and how much memory it uses.

Run it from the backend folder, with the virtual environment on:

    python -m scripts.measure_scale ..\\datasets\\generated\\scale_500k.jsonl

It uses a throwaway database and data folder in the Windows temp folder (deleted at the end),
so your real data is never touched. It runs the real stages of the worker, one after another.

Memory is read from the Windows process counters (no extra package needed). "now" is the memory
in use after the stage, "peak" is the highest value so far. On other systems memory shows 0.
"""

import ctypes
import hashlib
import shutil
import sys
import tempfile
import time
import uuid
from collections.abc import Callable
from ctypes import wintypes
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.db.base import Base
from app.db.models.upload import Upload
from app.reports.data import build_report
from app.reports.html_report import render_html
from app.reports.markdown import render_markdown
from app.services.jobs import claim_next_job, complete_job, create_job, update_progress
from app.services.worker import PIPELINE_STAGES, JobError

MB = 1024 * 1024


class MemoryCounters(ctypes.Structure):
    """The Windows PROCESS_MEMORY_COUNTERS structure."""

    _fields_ = (
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    )


def memory_mb() -> tuple[float, float]:
    """Memory of this process in MB: (in use now, highest so far). (0, 0) if unknown."""
    if sys.platform != "win32":
        return (0.0, 0.0)

    kernel32 = ctypes.windll.kernel32
    psapi = ctypes.windll.psapi
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    psapi.GetProcessMemoryInfo.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(MemoryCounters),
        wintypes.DWORD,
    ]
    psapi.GetProcessMemoryInfo.restype = wintypes.BOOL

    counters = MemoryCounters()
    counters.cb = ctypes.sizeof(MemoryCounters)
    ok = psapi.GetProcessMemoryInfo(
        kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb
    )
    if not ok:
        return (0.0, 0.0)
    return (counters.WorkingSetSize / MB, counters.PeakWorkingSetSize / MB)


def make_session_factory(db_file: Path) -> tuple[Engine, sessionmaker[Session]]:
    """A fresh SQLite database with the same settings as the real one."""
    engine = create_engine(f"sqlite:///{db_file.as_posix()}")

    @event.listens_for(engine, "connect")
    def set_pragmas(dbapi_connection: Any, _record: Any) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()

    Base.metadata.create_all(engine)
    return engine, sessionmaker(engine, expire_on_commit=False)


def store_upload(session: Session, data_dir: Path, source: Path) -> Upload:
    """Copy the log into the temporary data folder and add its upload row."""
    uploads = data_dir / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    stored_name = f"{uuid.uuid4().hex}.upload"
    target = uploads / stored_name
    shutil.copyfile(source, target)

    digest = hashlib.sha256()
    with target.open("rb") as handle:
        for chunk in iter(lambda: handle.read(MB), b""):
            digest.update(chunk)

    upload = Upload(
        filename=source.name,
        stored_path=f"uploads/{stored_name}",
        size_bytes=target.stat().st_size,
        sha256=digest.hexdigest(),
        source_timezone="UTC",
    )
    session.add(upload)
    session.commit()
    return upload


def print_row(name: str, seconds: float) -> None:
    now, peak = memory_mb()
    print(f"{name:<16}{seconds:>9.1f} s{now:>10.0f} MB{peak:>10.0f} MB", flush=True)


def timed(name: str, function: Callable[[], Any]) -> Any:
    """Run function, print how long it took and the memory afterwards, return its result."""
    print(f"... {name}", flush=True)
    start = time.perf_counter()
    result = function()
    print_row(name, time.perf_counter() - start)
    return result


def run_measurement(session: Session, source: Path, work: Path) -> None:
    size_mb = source.stat().st_size / MB
    print(f"File: {source.name} ({size_mb:.1f} MB)")
    now, peak = memory_mb()
    print(f"Memory before starting: {now:.0f} MB (peak {peak:.0f} MB)\n")
    print(f"{'stage':<16}{'time':>11}{'now':>13}{'peak':>13}")

    upload = store_upload(session, work, source)
    create_job(session, upload.id)
    job = claim_next_job(session)
    if job is None:
        print("Could not start the job.")
        return

    started = time.perf_counter()
    total = len(PIPELINE_STAGES)
    for index, (name, stage_function) in enumerate(PIPELINE_STAGES):
        update_progress(session, job.id, name, 100 * index // total)
        try:
            timed(name, lambda function=stage_function: function(session, job, work))
        except JobError as error:
            print(f"STAGE FAILED: {name}: {type(error).__name__}: {error}")
            return
    complete_job(session, job.id)
    print(f"{'pipeline total':<16}{time.perf_counter() - started:>9.1f} s\n")

    report = timed("build report", lambda: build_report(session, job.id))
    markdown = timed("render markdown", lambda: render_markdown(report))
    html = timed("render html", lambda: render_html(report))
    print(f"\nReport sizes: markdown {len(markdown.encode()) / 1024:.0f} KB, ", end="")
    print(f"html {len(html.encode()) / 1024:.0f} KB")

    print("\nRows saved:")
    for table in Base.metadata.sorted_tables:
        count = session.scalar(select(func.count()).select_from(table)) or 0
        if count:
            print(f"  {table.name:<24}{count:>10}")

    db_bytes = sum(path.stat().st_size for path in work.glob("measure.db*"))
    print(f"\nDatabase size (with WAL file): {db_bytes / MB:.0f} MB")


def main() -> None:
    if len(sys.argv) != 2 or not Path(sys.argv[1]).is_file():
        print("Usage: python -m scripts.measure_scale <log file>")
        return

    source = Path(sys.argv[1])
    work = Path(tempfile.mkdtemp(prefix="loglens-scale-"))
    engine, session_factory = make_session_factory(work / "measure.db")
    try:
        with session_factory() as session:
            run_measurement(session, source, work)
    finally:
        engine.dispose()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
