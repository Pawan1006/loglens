"""Ranking: turn the evidence of each incident into stored, ranked hypotheses."""

from sqlalchemy import delete, insert, select
from sqlalchemy.orm import Session

from app.db.models.analysis_job import AnalysisJob
from app.db.models.hypothesis import Hypothesis
from app.db.models.incident import Incident
from app.ranking.scoring import confidence_of, describe, has_trace_evidence, rank_candidates

# Only the best candidates are stored. The rest has too little evidence to be worth reading.
MAX_HYPOTHESES = 5


def rank_incidents(session: Session, job: AnalysisJob) -> int:
    """Rank the services of every incident of the job. Returns the number of hypotheses.

    Hypotheses saved earlier for these incidents are replaced.
    """
    query = select(Incident.id, Incident.start_time, Incident.evidence).where(
        Incident.job_id == job.id
    )
    incidents = session.execute(query.order_by(Incident.id)).all()
    if not incidents:
        return 0

    session.execute(
        delete(Hypothesis).where(Hypothesis.incident_id.in_([row[0] for row in incidents]))
    )
    saved = 0
    for incident_id, start_time, evidence in incidents:
        evidence = evidence or {}
        ranked = rank_candidates(evidence, start_time)[:MAX_HYPOTHESES]
        confidence = confidence_of(ranked, has_trace_evidence(evidence))
        rows = [
            {
                "incident_id": incident_id,
                "rank": rank,
                "root_cause_service": candidate.service,
                "description": describe(candidate, rank),
                "score": candidate.score,
                "confidence": confidence if rank == 1 else "low",
                "evidence": [
                    {
                        "signal": signal.name,
                        "value": round(signal.value, 3),
                        "weight": round(signal.weight, 3),
                        "contribution": round(signal.contribution, 3),
                        "detail": signal.detail,
                    }
                    for signal in candidate.signals
                ],
            }
            for rank, candidate in enumerate(ranked, start=1)
        ]
        if rows:
            session.execute(insert(Hypothesis), rows)
            saved += len(rows)
    session.commit()
    return saved
