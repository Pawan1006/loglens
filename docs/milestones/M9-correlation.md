# Milestone 9: Correlation (incidents and evidence)

## What this milestone does (in simple words)

Until now LogLens had separate findings: *when* counts jumped (anomalies, M7) and *what*
kind of messages were failing (error clusters, M8). This milestone connects them into
**incidents** and collects the **evidence** for each one. It does not name a root cause yet.
It prepares the facts that the ranking in the next milestone will weigh.

1. **Incidents.** Anomalies that happen close together in time become one incident, with a
   start, an end, the services involved, a severity and a generated title.
2. **Clusters per incident.** The error clusters that mostly happened inside the incident
   are attached to it.
3. **Timing evidence.** For each service: when it first had an anomaly and when it first
   logged a warning or error.
4. **Trace evidence.** Inside single requests (same trace id), which service showed a
   problem first and how the failure moved on to the next services.

## Why we did it

- A person (and the ranking) wants "one incident" and not 15 separate anomalies.
- A cause needs more than "counts went up". It needs *which messages*, *which service first*
  and *which way the failure travelled*.
- Everything is rule-based and works without an LLM. Trace evidence is optional: logs
  without trace ids still produce incidents.

## How it works

### Grouping (`app/correlation/grouping.py`, pure functions)
- Anomalies are sorted by start time. An anomaly joins the current incident when it starts
  at most **3 windows** after the **latest end** in the group (an untuned starting value).
  The gap is counted in windows, so it scales with the window size.
- Severity is the highest of the anomalies. The service list keeps the order in which the
  services first appear. The title is generated, for example
  `Anomalies in api-gateway, orders-api (2026-03-01 10:05 to 2026-03-01 10:07 UTC)`.

### Evidence (`app/correlation/evidence.py`, `traces.py`, `app/services/incident_evidence.py`)
- An incident is looked at from **1 window before its start to 1 window after its end**.
- A cluster is attached when at least **half** of its warning/error entries lie inside that
  range. This keeps out clusters that spread over the whole log (background noise).
- Per service: first anomaly, number of anomalies, first warning/error entry, number of
  warning/error entries. Per cluster: text, size, entries inside, share, first seen, and
  which services logged it.
- Traces: for every trace with warning/error entries in the range, the first service and the
  service-to-service steps ("hops"). At most 50,000 entries are read per incident, and the
  evidence says when it had to cut.
- All of it is stored as JSON in `incidents.evidence` (one new nullable column, one
  migration). The settings used are stored with it.

### Pipeline
Stages are now: parsing, templates, clusters, features, anomalies, correlation.

## Results on the sample logs (real numbers)

| Sample | Anomalies | Incidents | Root cause service in incident | Root cause cluster attached | First failing service per trace |
|---|---|---|---|---|---|
| bad_deploy | 4 | 1 | orders-api | 18 of 18 entries | orders-api in 18 of 24 traces |
| db_timeout | 15 | 1 | postgres-proxy | 82 of 82 entries | postgres-proxy in 116 of 119 traces |
| memory_leak | 4 | 1 | orders-api | 55 of 55 entries | orders-api in 55 of 58 traces |
| normal_baseline | 0 | 0 | not applicable | not applicable | not applicable |
| storage_outage | 10 | 1 | storage.Client | 37 of 37 entries | no trace ids in this log |

- Every incident overlaps the answer key's time window.
- In `db_timeout` the hops show the call chain: `postgres-proxy -> inventory ->
  api-gateway` (64 traces) and `postgres-proxy -> orders-api -> api-gateway`.
- The answer key lists more services than we flag (for example `inventory`, `postgres-proxy`
  and `payments` in `bad_deploy`). The detector only flags services whose counters spike.

## Problems we faced and how we solved them

| Problem | Solution |
|---|---|
| Clusters that span the whole log would overlap every incident. | A cluster is attached by the **share** of its entries inside the incident, not by time overlap. |
| All services flagged in the same one-minute window have the same anomaly time, so the order of `affected_services` is only alphabetical. | We did not pretend it is evidence. A test pins this limit, and the evidence stores entry-level times and trace order for M10 to use. |
| Background noise (`Card declined`, `Slow query`) looks early and is attached to incidents. | Kept as a documented limit with a test. Discounting noise belongs to the ranking in M10. |
| Ruff offered `itertools.pairwise` and a simpler ISO parse. | Applied both. |
| We could not write sample tests before seeing real output. | The step was split: first the report script, then the tests from its real output. |

## Limitations

- The gap of 3 windows, the margin of 1 window and the share of 0.5 are untuned starting
  values. A slow failure with a long pause splits into two incidents, and unrelated problems
  close together merge.
- Incidents are grouped by time only. Evidence is attached to an incident, it never splits or
  merges incidents.
- `affected_services` lists services with an anomaly. Order carries no meaning.
- Noise clusters can be attached (a cluster at exactly half inside, or a short-lived noise
  message inside the window). They are not removed here.
- Trace evidence needs trace ids. Timestamps come from different machines, so with clock
  skew or entries in the same millisecond the order inside a trace can be wrong.
  "First problem in a trace" means the service that **logged** first, not necessarily the one
  that failed first.
- Each incident costs two grouped queries plus one trace query. With hundreds of incidents
  on a huge log this will be slow. We have not measured it.

## How to check it

```
cd backend
pytest -q                # [TOTAL] passed, 1 xfailed
ruff check . ; ruff format --check .
python -m scripts.correlation_report "..\datasets\samples"
```

## Interview notes

**What is an incident here, and how is it built?**
A group of anomalies that are close in time. Sort by start time and start a new group when the
next anomaly begins more than 3 windows after the latest end of the current group.

**Why count the gap in windows and not seconds?**
The window size is a setting. Three windows mean three minutes with one-minute windows and
fifteen minutes with five-minute windows. The same rule stays sensible.

**Why attach clusters by share and not by time overlap?**
Noise messages occur all the time, so their time range overlaps every incident. The share of
their entries inside the incident is small, so they stay out.

**What does trace evidence give you?**
The order in which services logged problems inside one request. If the same service logs
first in almost every failing request (116 of 119 in `db_timeout`), that is strong evidence
about where the failure started. It is evidence, not proof.

**What does it not give you?**
It does not work without trace ids, it depends on timestamps from different machines, and it
shows who logged first, not who failed first.

**Why did you not rank causes in this milestone?**
Ranking needs all the evidence side by side, and its weights should be tested against known
answers. Correlation only collects and stores facts, so the ranking stays explainable.

**What known weaknesses did you find and keep honest about?**
The order of flagged services is only alphabetical (one-minute windows tie), and background
noise gets attached to incidents. Both are pinned by tests so the ranking cannot silently rely
on them.