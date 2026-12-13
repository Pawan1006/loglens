"""Importing this package registers every table with Base."""

from app.db.models.analysis_job import AnalysisJob
from app.db.models.anomaly import Anomaly
from app.db.models.cluster_template import ClusterTemplate
from app.db.models.error_cluster import ErrorCluster
from app.db.models.hypothesis import Hypothesis
from app.db.models.incident import Incident
from app.db.models.incident_anomaly import IncidentAnomaly
from app.db.models.incident_cluster import IncidentCluster
from app.db.models.llm_explanation import LlmExplanation
from app.db.models.log_entry import LogEntry
from app.db.models.log_template import LogTemplate
from app.db.models.metric_window import MetricWindow
from app.db.models.parse_error import ParseError
from app.db.models.report import Report
from app.db.models.upload import Upload
from app.db.models.visitor import Visitor

__all__ = [
    "AnalysisJob",
    "Anomaly",
    "ClusterTemplate",
    "ErrorCluster",
    "Hypothesis",
    "Incident",
    "IncidentAnomaly",
    "IncidentCluster",
    "LlmExplanation",
    "LogEntry",
    "LogTemplate",
    "MetricWindow",
    "ParseError",
    "Report",
    "Upload",
    "Visitor",
]
