"""Importing this package registers every table with Base."""

from app.db.models.analysis_job import AnalysisJob
from app.db.models.log_entry import LogEntry
from app.db.models.log_template import LogTemplate
from app.db.models.parse_error import ParseError
from app.db.models.upload import Upload

__all__ = ["AnalysisJob", "LogEntry", "LogTemplate", "ParseError", "Upload"]
