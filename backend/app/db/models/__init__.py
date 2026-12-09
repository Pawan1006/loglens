"""Importing this package registers every table with Base."""

from app.db.models.analysis_job import AnalysisJob
from app.db.models.anomaly import Anomaly
from app.db.models.cluster_template import ClusterTemplate
from app.db.models.error_cluster import ErrorCluster
from app.db.models.log_entry import LogEntry
from app.db.models.log_template import LogTemplate
from app.db.models.metric_window import MetricWindow
from app.db.models.parse_error import ParseError
from app.db.models.upload import Upload

__all__ = [
    "AnalysisJob",
    "Anomaly",
    "ClusterTemplate",
    "ErrorCluster",
    "LogEntry",
    "LogTemplate",
    "MetricWindow",
    "ParseError",
    "Upload",
]
