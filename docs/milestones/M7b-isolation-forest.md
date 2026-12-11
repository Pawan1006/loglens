# Milestone 7b: Isolation Forest and a memory-leak scenario

## What this milestone does (in simple words)

M7 found unusual windows with a simple statistical baseline. M7b asks a fair question: does a machine-learning detector do better? We added a harder test case (a memory leak that grows slowly), built an Isolation Forest, and compared both detectors on all five sample logs against their answer keys.

The result: **the baseline stays our detector, and the forest is kept as an evaluated experiment**, not part of the pipeline.

## What was added

1. **A memory-leak scenario in the data generator.** `orders-api` slowly runs out of memory. Starting 30% into the file, long garbage-collection pauses become more frequent (the chance grows from 0 to 1 over the leak). Near the end some orders crash with an out-of-memory error, and at the end the service restarts. It is the first incident that grows gradually instead of switching on and off. The new code only draws random numbers during the leak, so the other four scenarios produce exactly the same logs as before.
2. **An Isolation Forest detector** (`app/anomaly/isolation_forest.py`, scikit-learn `[VERSION]`). It looks at entries, errors and warnings of a window together. Each service is first converted to "how many spreads from its own normal" (the same median/MAD scores as the baseline), so services with different volumes can be pooled. Fewer errors or warnings than usual are not treated as unusual. 200 trees, a fixed seed, library default cut-off.
3. **A comparison tool** (`python -m scripts.compare_detectors`) that reads each sample's answer key and reports false alarms, whether the root-cause and affected services are flagged, and where the two detectors disagree.

## How an Isolation Forest works (simple words)

It builds many random decision trees. Each tree cuts the data with random splits. A window that is separated from the others after only a few cuts is unusual, and one that needs many cuts looks like the rest. The average number of cuts is the score. It needs no labels and no hand-picked thresholds.

## Results (scikit-learn [VERSION], one sample per scenario, window 60 s)

| File | Windows flagged: baseline / forest | False alarms outside the incident: baseline / forest | Affected services caught: baseline / forest |
|---|---|---|---|
| bad_deploy | 4 / 13 | 0 / 7 | 2 of 5 / 4 of 5 |
| db_timeout | 8 / 9 | 0 / 2 | 4 of 5 / 4 of 5 |
| memory_leak | 4 / 11 | 0 / 0 | 1 of 2 / 2 of 2 |
| normal_baseline | 0 / 6 | 0 / 6 | not applicable |
| storage_outage | 6 / 13 | 0 / 7 | 3 of 3 / 3 of 3 |

- Both detectors flag the root-cause service in every incident file.
- The forest catches more of the affected services in bad_deploy and memory_leak, but it flags 6 of 25 windows on the healthy log and 22 extra windows outside the incidents overall. In memory_leak it also flags three services that are not in the answer key's affected list.
- Its scores do not separate real findings from false alarms: the highest false-alarm scores on the healthy log (0.25, 0.27) are above most of its real findings (0.00 to 0.19).
- Neither detector flags `payments` in db_timeout (its volume drops from about 17 to 4 entries per window). The expected-failure test stays.
- The baseline follows the leak through its warnings: it flags `orders-api` warnings at 10:04, 10:05, 10:06 and 10:07 (7, 14, 18, 16 warnings). The first minute of the leak had no warnings, so there was nothing to detect.

## Decision and why

- **The baseline is the pipeline detector.** It had no false alarms on any sample, the forest had many, and its score cannot be thresholded to fix that.
- **We did not tune the forest.** Tuning on one sample per scenario would fit those files, not the problem. If we revisit it, we tune on the dev seeds of the suite (`build_suite.py`, seeds 1 to 3) and report only on the test seeds (101 to 103).
- **The forest stays in the code** as a documented experiment. It may return later as one weak signal among several for ranking root causes, if evidence supports that.

## Important finding: our leak scenario is too easy for the baseline

The leak's main signal (warnings) is normally 0, so any burst stands out, even a slow ramp. A harder test would hide the ramp in a counter that is never 0, like an entry count or response time. The generator does not produce response times as numbers, so a better leak test needs a different feature set (for example, extracting durations from messages). That is a candidate for a later milestone.

## Problems we faced and how we solved them

| Problem | Cause | Solution |
|---|---|---|
| The planned comparison could have looked impressive and proved nothing | The new leak scenario turned out to be easy for the baseline | We said so before building on it and used the comparison to answer a fair question instead |
| Risk of fragile tests | A different scikit-learn version can change random trees and therefore counts | Tests only check robust facts (the forest flags the root-cause service). Exact false-alarm counts are in this document, tied to the version |
| Old results could have changed when a scenario was added | New random draws inside shared traffic code | The leak code returns early and draws no random numbers unless the leak is active. The old samples' totals and anomaly lists were verified identical afterwards |

## Limitations

- Synthetic data, one sample per scenario, about 10 windows per service: too little to judge a machine-learning method fairly.
- The forest says "this window is unusual", not "which counter" or "why".
- It always reports the most unusual windows, even in healthy data.
- It ignores time order, so it does not know that a rise is a ramp.
- Settings are library defaults and not tuned. Results can change with the scikit-learn version.
- Generator tests are still not run by CI (a known gap).

## Files added or changed

- `datasets/generator/incidents.py`, `traffic.py`: the memory_leak scenario (`progress`, `leak_window`, `memory_leak_entries`, `restart_entries`)
- `datasets/generator/tests/test_memory_leak.py`: 7 tests
- `datasets/samples/memory_leak.jsonl`, `memory_leak.labels.json`: new sample and answer key
- `backend/app/anomaly/isolation_forest.py`, `backend/scripts/compare_detectors.py`
- `backend/pyproject.toml`: scikit-learn dependency
- Tests: `test_isolation_forest.py`, `test_detector_comparison.py`

## Interview notes

- **Why did you not use the Isolation Forest in production when it found more affected services?** Because it flagged windows on a healthy log and added many false alarms outside the incidents, and its scores could not be thresholded to remove them. For an alerting system, false alarms cost trust. A more complex model is not better unless it measurably wins.
- **How did you compare the detectors?** On labelled synthetic incidents, using the answer keys: false alarms, root-cause service flagged, affected services caught, and a list of where they disagree.
- **Why not tune it until it won?** Tuning and measuring on the same few files overfits. The suite has dev and test seeds for that reason.
- **How does an Isolation Forest work?** Random splits isolate unusual points in fewer steps. The average depth becomes the score.
- **Why normalize per service first?** Services have very different volumes, and the forest needs comparable numbers.
- **What did you learn about test design?** Our leak was too easy for the baseline because its signal counter is normally 0. A benchmark must be hard enough to separate methods.
- **How do you keep tests stable with ML?** Fixed seeds, and assertions on robust facts. Version-dependent numbers go in documentation, not in tests.
- **Honest limits:** synthetic and small data, defaults not tuned, no explanation of why a window is unusual.