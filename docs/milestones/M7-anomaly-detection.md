# Milestone 7: Anomaly detection (robust baseline)

## What this milestone does (in simple words)

It finds the moments when a service behaves unusually. It reads the window counts from M6 (entries, errors, warnings per service per minute). For each service and each counter, it decides what is normal and flags the windows that are far from it. The results are stored in the `anomalies` table, one row per unusual window.

It runs as a third stage of the analysis job, after `parsing` and `features`.

## How it works

1. **The median as the normal value.** For one service and one counter, take the median of all its windows.
2. **The MAD as the normal spread.** Take the median of how far each window is from the median.
3. **The score:** `(value - median) / (1.4826 * MAD)`. The constant 1.4826 makes the spread comparable to a standard deviation. This is the "modified z-score". A window is flagged when its score reaches 3.5, the usual cut-off in the literature.
4. **A floor under the scale.** Most windows have 0 errors, so the MAD is often 0 and the division would fail. The scale never goes below 1 entry or 10% of the median, whichever is larger. A burst of 2 errors then scores 2 (ignored), and 18 errors score 18 (flagged).
5. **Directions.** Errors and warnings are flagged only when they go up. Entry counts are flagged both ways, since a service that goes quiet is a failure too.
6. **Too little data:** fewer than 5 windows for a service means nothing is flagged.
7. **Storing.** Each anomaly saves service, counter, window start and end, observed value, normal value, score (absolute), detector name (`robust_zscore`) and severity (low under 5, medium from 5, high from 10). The job's `parameters` record the detector and the threshold used.

## Why we chose this

| Decision | Reason |
|---|---|
| Median and MAD, not mean and standard deviation | A spike inflates the mean and the standard deviation and partly hides itself. The median and MAD tolerate up to half the data being abnormal |
| Statistical baseline before machine learning | It is simple to explain, needs no training, and gives a baseline to compare Isolation Forest against |
| Each service compared only with itself | Services have very different normal volumes |
| Floor on the scale | Avoids dividing by zero and ignores tiny deviations |
| Pure function for detection, separate service for storing | Easy to test with hand-made numbers |
| Existing `anomalies` table reused | `alembic check` confirmed the model and database already match, so no migration |

## What we checked on real data

We ran the detector on the four sample logs with a dev tool (`python -m scripts.anomaly_report`) and read the output before writing tests. We did not tune the settings, because there was nothing to fix on false alarms.

| File | Anomalies | Inside incident | Outside |
|---|---|---|---|
| bad_deploy | 4 | 4 | 0 |
| db_timeout | 15 | 15 | 0 |
| normal_baseline | 0 | 0 | 0 |
| storage_outage | 10 | 10 | 0 |

- The root-cause service is flagged in every incident file, with high severity, in both incident minutes (10:05 and 10:06).
- In db_timeout and storage_outage, the strongest anomaly belongs to the root-cause service (`postgres-proxy`, `storage.Client`).
- The quiet log is clean. Its window with 2 errors is not flagged.

## What the detector does not do well (known findings)

- **A service that nearly goes silent can be missed.** In db_timeout, `payments` dropped from about 17 to 4 entries per window, and it was not flagged. It's recorded as a strict expected-failure test, so the day a better detector catches it, the test tells us.
- **The root cause is not always the top score.** In bad_deploy, `orders-api` and `api-gateway` have identical errors and scores. Ranking the root cause needs timing, message patterns and traces (M8 to M10).
- **Scores of different counters are not comparable.** An error score is about a count of errors, a warning score about a count of warnings.
- The data is synthetic and small. Zero false alarms here is not proof of low false alarms on real logs.

## Problems we faced and how we solved them

| Problem | Cause | Solution |
|---|---|---|
| A test failed with `NameError: name 'rows' is not defined` and Ruff reported F821 | A one-line find-and-replace of a test line merged it with the next line, which turned the next line into a comment | Replace whole functions when editing tests, not single lines. The file was repaired by replacing the function |
| Division by zero risk | Most error series are all zeros, so the MAD is 0 | A floor under the scale, covered by tests |
| Not sure whether the table existed | A model file does not prove the migration has it | `alembic upgrade head` then `alembic check`: "No new upgrade operations detected" |

## Limitations

- If more than half of a service's windows are abnormal, the median itself is abnormal and the detector fails.
- Slow trends, like a memory leak, are not spikes and are not found. Time-of-day patterns are not modelled.
- Each counter is judged alone. `trace_count` is not used yet.
- The threshold (3.5), the floors, and the severity cut-offs (5, 10) are starting values and not user settings yet.
- No link between anomalies yet (that is M9). Re-running an analysis replaces the job's anomalies.

## Files added or changed

- `backend/app/anomaly/robust_zscore.py`: the detector (pure functions)
- `backend/app/services/anomalies.py`: read windows, detect, store
- `backend/app/services/worker.py`: `anomalies_stage`, third pipeline stage
- `backend/scripts/anomaly_report.py`: dev tool to inspect results on samples
- Tests: `test_robust_zscore.py`, `test_anomalies.py`, `test_anomaly_samples.py`

## Interview notes

- **Why median and MAD instead of mean and standard deviation?** Outliers distort the mean and the standard deviation, so the spike partly hides itself. The median and MAD are robust, and with 20% of windows abnormal they still give a stable baseline.
- **What is a modified z-score and where does 3.5 come from?** It is a z-score built from the median and MAD. 3.5 is the commonly used cut-off from the outlier-detection literature (Iglewicz and Hoaglin). We used it as a starting point and did not claim it is optimal.
- **What happens when the MAD is zero?** A floor on the scale. It is the main design detail, since log counts are mostly zeros.
- **How did you evaluate it?** On labelled synthetic incidents: all flagged windows were inside the incident, the root-cause service was always flagged, and the quiet log had no alarms. The results were read first and then turned into tests, never the reverse.
- **What are the weaknesses?** It missed a service that went almost silent, it can't see slow trends, and it can't separate the root cause from services that copy its failure. These motivate Isolation Forest, a memory-leak scenario, and evidence-based ranking.
- **Why record a known failure as a test?** An expected-failure test documents a limitation honestly and alerts us when it is fixed.
- **Honest limits:** synthetic data, fixed thresholds, one counter at a time.