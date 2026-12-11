# M10b — Evaluating LogLens on labeled logs

## What we did, in simple words

Until now we checked LogLens on five small sample logs that we had also used while designing it. That tells you the code works, but not whether it works on logs it has never seen. In M10b we built a proper way to measure it:

- A generator makes labeled logs: each log comes with an **answer key** saying whether there is an incident, when it happens and which service is the root cause.
- The logs are split into **dev** (seeds 1, 2, 3 per scenario) and **test** (seeds 101, 102, 103). Dev is for looking at results and making decisions. Test is run **once**, at the end.
- A script (`scripts/evaluate.py`) runs the real pipeline on each log and compares the result with its answer key.

## Why

A result you tuned on is not evidence. The test logs were never printed or inspected, and the script refuses to run them twice, so the final number can't be quietly improved.

## How it works

- **Suite:** 6 scenarios (`bad_deploy`, `db_timeout`, `memory_leak`, `storage_outage` with incidents; `normal_baseline` and `pipeline_normal` healthy), 3 dev and 3 test logs each, 36 logs in total, 30 minutes each. Built with `datasets/generator/build_suite.py` into the gitignored folder `datasets/generated/eval_suite`.
- **Judging (`app/evaluation/metrics.py`, pure functions with tests):**
  - An incident matches the answer key if their time ranges overlap. If several overlap, the largest overlap is judged and the others count as "split" pieces.
  - Incidents that overlap nothing are **false incidents**. On a healthy log every incident is false.
  - The **rank** of the true root-cause service is read from the matched incident's hypotheses. Top-1 and top-3 are counted from it.
  - **Confidence** is judged by how often rank 1 was right at each confidence level.
- **Reports count, they don't give percentages** (`3/3`, not `100%`), because with 3 logs per scenario a percentage looks more precise than it is.
- **The test split is guarded:** it needs `--confirm-final`, and after the run a record file (`test_split_used.json`) is written. A second run is refused.

## Results

Dev, first run, before any change:

| | Result |
|---|---|
| Incident logs detected / rank 1 | 12/12 / 12/12 |
| Extra incidents outside the key window | 1 (`bad_deploy_dev_2`) |
| Healthy logs with a false incident | 2/6 (`normal_baseline_dev_1`, `normal_baseline_dev_2`) |
| Confidence high / medium, rank 1 right | 7/7 and 5/5 |

Dev, after the partial-window fix:

| | Result |
|---|---|
| Incident logs detected / rank 1 | 12/12 / 12/12 |
| Extra incidents outside the key window | 0 |
| Healthy logs with a false incident | 1/6 (`normal_baseline_dev_1`) |
| Confidence high / medium, rank 1 right | 7/7 and 5/5 |

Test (run once, after the code was frozen):

| Scenario | Logs | Detected | Top-1 | Top-3 | False incidents |
|---|---|---|---|---|---|
| bad_deploy | 3 | 3/3 | 3/3 | 3/3 | 0 |
| db_timeout | 3 | 3/3 | 3/3 | 3/3 | 0 |
| memory_leak | 3 | 3/3 | 3/3 | 3/3 | 0 |
| storage_outage | 3 | 3/3 | 3/3 | 3/3 | 0 |
| normal_baseline (healthy) | 3 | with incident 0/3 | | | 0 |
| pipeline_normal (healthy) | 3 | with incident 1/3 | | | 1 |

Confidence on test: high 8/8 right, medium 4/4 right. No job failed.

## Decisions made from the dev logs

1. **Looked at the three imperfect dev logs** with `scripts/inspect_incidents.py` (read-only, dev logs only).
2. **Found a real weakness.** Two of the false incidents were exactly the last window of the log (10:30). The log ended there, so that window held only 1 to 4 lines against 200 to 300 in a normal minute. The detector saw a collapse of traffic in every service at once. Checked by counting lines per minute: the two clean control logs ended at 10:29 and had no such stub.
3. **First design (rejected):** leave out all windows covered less than 50 % by the log. An existing test failed: a burst of errors at the very end of a log was lost, because its window was 48 % covered. A real crash at the end of a log would be hidden in the same way.
4. **Final design:** a window that the log covers less than 50 % can only under-count, so a **drop** there proves nothing, but a **rise** is real evidence. Only drops in partial windows are discarded (`without_unproven_drops` in `app/services/anomalies.py`). The setting `min_window_coverage` (0.5) is recorded in `job.parameters`. The value is not fitted: stubs have coverage near 0 and normal windows near 1.
5. **Not changed:** detector threshold, clustering threshold and ranking weights. Nothing in the evidence pointed at them, and tuning them on 3 false alarms would risk making other logs worse.
6. **Prediction written before the re-run** (false incidents 3 to 1, incident logs unchanged) matched the result.

## Problems we faced and how we solved them

| Problem | Solution |
|---|---|
| The old suite had no `memory_leak` logs (it was built before that scenario existed) | Rebuilt the suite into a fresh folder, `eval_suite`. |
| False incident at the end of two logs | Found by counting lines per minute, fixed with the partial-window rule (see above). |
| First fix broke an existing test | Did not edit the test. Read what it showed (a real cost of the rule) and changed the rule to ignore only drops. |
| Risk of tuning on the test logs | Dev and test seeds split in the manifest, `--confirm-final` flag, record file, and `inspect_incidents` refuses test logs. |

## Limitations (be honest about these)

- Only 6 scenarios from **one generator that we wrote**. The evaluation shows how well LogLens handles these kinds of incidents, not real logs.
- 3 logs per scenario and split. `3/3` is encouraging, not a statistical claim.
- The ranking signals and weights were designed after looking at logs like these, so a good score here is partly expected.
- A match needs only a time overlap with the answer key, not the right size of incident.
- **Confidence can't be judged:** rank 1 was never wrong, so the data can't say whether `high` is more reliable than `medium`.
- **Confidence is about separation, not reality.** It says how clearly one service stands out from the others, not whether the incident is real. Before the partial-window fix, a false incident in `normal_baseline_dev_2` was labeled `high`.
- **Background noise** (`Card declined`, `Slow query` bursts) can produce a low-severity incident on a healthy log (`normal_baseline_dev_1`). Left as a known limitation.
- **One unexplained false alarm on test** (`pipeline_normal_test_102`). We did not inspect it, so that the test result stays held-out.
- Plain-text logs without trace ids (`storage_outage`) can't separate downstream services, so the root cause is correct at rank 1 but confidence is capped at medium.
- A real incident that starts inside the very last partial window can only show as a rise, never as a drop.
- Logs are about 30 minutes. Speed and memory on large uploads are not measured here.
- CI does not run the dataset generator tests or the evaluation script. It runs the pure-logic tests of the metrics.

## How to reproduce

```powershell
cd "E:\My project\LogLens\loglens"
python datasets\generator\build_suite.py --out-dir datasets\generated\eval_suite
cd backend
python -m scripts.evaluate "..\datasets\generated\eval_suite" --output "..\datasets\generated\eval_dev.json"
```

The test split can't be re-run on the same suite folder (the record file blocks it). To measure later changes, build a new suite with new test seeds and label it as a second round.

## Interview notes

- **Why a dev/test split?** Decisions made while looking at results fit those results. A split keeps one set untouched, so the final number is an honest estimate. Ours is guarded in code, not just by promise.
- **Why counts and not percentages?** With 3 logs per scenario, one log changes a percentage by 33 points. `2/3` says how little data there is.
- **What did the evaluation find?** A bug that the sample logs never showed: logs that end mid-window produce a stub window, and the detector read it as a collapse. It only showed up on 30-minute logs.
- **Why only discard drops?** A partial window can only lose lines, so a drop there is uninformative while a rise is real evidence. My first idea, to drop the whole window, failed an existing test and would have hidden a crash at the end of a log.
- **Why not tune the thresholds?** Three false alarms in 18 logs aren't enough to tune on, and no evidence pointed at the thresholds.
- **What are the limits of this evaluation?** Synthetic logs from our own generator, few logs, signals designed after similar logs. It is a regression and sanity check, not proof of performance on real systems.
- **What would you do next with real data?** Check dataset licenses, label a small set by hand, and measure on it with the same dev/test discipline.