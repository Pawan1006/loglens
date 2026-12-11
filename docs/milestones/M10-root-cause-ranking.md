# Milestone 10: Root cause ranking

## What this milestone does (in simple words)

LogLens cannot prove the cause of a failure from logs, so it produces **ranked hypotheses**:
"this service most likely started the incident, and here is the evidence". For every incident
it scores the services involved and stores the best five, each with a plain sentence that says
why. It needs no LLM.

## Why we did it

- A person wants a short answer ("look at `postgres-proxy` first") and the reasons for it.
- The earlier milestones produce evidence of different kinds (when, which messages, which
  service logged first). This milestone is the one place where they are weighed against each
  other.
- Every score can be explained: each hypothesis stores the signals behind it.

## How it works

For every service in an incident, three signals are turned into numbers between 0 and 1:

| Signal | Weight | Value |
|---|---|---|
| `trace_first` | 0.5 | share of failing requests whose first problem was in this service |
| `earliest_onset` | 0.3 | `1 / (1 + lag_in_seconds / 10)`, where the lag is measured from the earliest new error cluster. A cluster first seen before the incident started is background and gives 0 |
| `detector_flagged` | 0.2 | 1 if the detector found an anomaly in this service, else 0 |

- The score is the sum of `value x weight`.
- A signal that cannot be computed (no trace ids, no new clusters) is **left out** and the
  other weights are scaled up so they add up to 1. Missing data is not treated as "no
  evidence".
- Raw counts of different things are never added together. Every signal is first turned into
  a share or a decay value.
- Services with equal scores are sorted alphabetically, so results are repeatable.
- **Confidence** of the first hypothesis says how clearly the evidence separates #1 from #2:
  `high` if the top score is at least 0.7, it leads by at least 0.2 and trace evidence exists;
  `medium` if it is at least 0.5 and leads by at least 0.1; otherwise `low`. It is **not a
  probability**. The other hypotheses are `low`.
- The settings (weights, the 10 second scale) are recorded in the job's parameters.
- Stored in the `hypotheses` table: rank, service, plain description, score, confidence and
  the list of signals with value, weight, contribution and a sentence. The pipeline now ends
  with the stage `ranking` (7 stages).

## Results on the sample logs (real numbers)

| Sample | Answer key root cause | Rank | Score | Confidence | Runner-up |
|---|---|---|---|---|---|
| bad_deploy | orders-api | #1 | 0.875 | high | api-gateway 0.200 |
| db_timeout | postgres-proxy | #1 | 0.987 | high | inventory 0.396 |
| memory_leak | orders-api | #1 | 0.974 | high | api-gateway 0.061 |
| storage_outage | storage.Client | #1 | 1.000 | medium | ingest.Writer and scheduler.Scheduler, both 0.814 |
| normal_baseline | none | not applicable | not applicable | not applicable | no incident |

**Important:** the signals and weights were chosen after looking at the evidence of these five
logs. So these results show that the code does what the design says, not that the method works
in general. The real test is the held-out suite of generated logs (next milestone).

## Problems we faced and how we solved them

| Problem | Solution |
|---|---|
| Evidence has different units (counts, seconds, yes/no). | Each signal becomes a value between 0 and 1 first, then weights are applied. |
| Logs without trace ids would be punished if the missing signal counted as 0. | Missing signals are left out and the remaining weights are scaled. The confidence is capped at `medium` without traces. |
| Background noise starts before the incident and looks like the earliest trouble. | Clusters first seen before the incident start give no onset credit. |
| Flagged services tie on anomaly time (one-minute windows). | Anomaly time is not used to order services. Entry-level cluster times and trace order are used instead. |
| Noise still gets some trace credit (`payments` was first in 4 of 24 requests). | Kept visible and pinned by a test. It stays far below the cause. |
| Hand-calculated scores in the unit tests. | They passed on the first run. |

## Limitations

- Weights, the 10 second scale and the confidence thresholds are untuned starting values,
  designed after looking at five sample logs. The results here are a regression check.
- Only services that appear in the incident's evidence can be candidates. A cause that logs
  nothing is invisible.
- A cause that started before the first flagged window is treated as background.
- Without trace ids, services that only copied the failure cannot be told apart (the two
  downstream services in `storage_outage` have the same score).
- "First in a trace" means the service that *logged* first.
- One window of noise: a service can get small credit for unrelated problems.
- The description is a template sentence built from the signals. The earliest service reads
  "0 s after the earliest one", which is correct but awkward. It will be polished later.
- Confidence is a measure of the gap in evidence, not a probability.

## How to check it

```
cd backend
pytest -q                # [TOTAL] passed, 1 xfailed
ruff check . ; ruff format --check .
python -m scripts.ranking_report "..\datasets\samples"
```

## Interview notes

**Why ranked hypotheses and not "the root cause"?**
Logs show symptoms and timing, not causes. Ranked hypotheses with visible evidence are honest
and let a person check the reasoning.

**How do you combine evidence of different kinds?**
Each kind is turned into a value between 0 and 1 first (a share, a decay with time, a yes or
no). Then fixed weights are applied. Raw counts are never added across different measures.

**What happens when a signal is missing?**
It is left out and the remaining weights are scaled up, so a log without trace ids is not
punished. The confidence is lower in that case, because there is less independent evidence.

**How do you deal with background noise?**
Error clusters that already existed before the incident give no timing credit. This is a
simple rule and it is not perfect: noise that starts during the incident still counts a little.

**What does confidence mean?**
How clearly the evidence separates the first hypothesis from the second, and whether trace
evidence exists. It is not a probability.

**How do you know the ranking is any good?**
On the five sample logs it ranks the right service first, but the signals were chosen after
looking at them, so that is a regression check. The real evaluation uses logs generated with
held-out seeds that were never used to design or tune anything.

**What would you improve first?**
Evaluate on the held-out suite, then check which signals matter by removing one at a time,
then tune weights only on the development seeds.