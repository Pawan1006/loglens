# M17 — Checking LogLens on real logs

## What this milestone is

Until now LogLens was only tested on logs that I generated myself. Those logs have a known
answer, but they also share my own assumptions, so passing them proves less than it seems.
M17 runs LogLens on real, public logs written by real systems, and checks the results against
labels that LogLens never sees.

## The data

All four come from Loghub, a public collection of system logs.

- OpenStack: three files (one "abnormal", two "normal") and a list of four VM instances
  that had anomalies injected on purpose.
- Apache: an error log, June 2005 to February 2006, 56,482 lines.
- SSH: a login log. I used the first 200,000 lines (21 MB).
- BGL: logs of a supercomputer. I used the first 500,000 lines. Every line carries a label
  saying whether it is an alert.

Licence and citation (required by Loghub). The datasets are free for research and academic
use, and any use must point to https://github.com/logpai/loghub and cite:

- Jieming Zhu, Shilin He, Pinjia He, Jinyang Liu, Michael R. Lyu. "Loghub: A Large
  Collection of System Log Datasets for AI-driven Log Analytics." ISSRE 2023. arXiv:2008.06448.
- For BGL also: Adam J. Oliner and Jon Stearley. "What Supercomputers Say: A Study of Five
  System Logs." DSN 2007.

I used them only for private evaluation. They are never committed to the repository and never
redistributed: the folder `datasets/external/` is git-ignored.

## How the test was set up

The rules were written down before the first result came in.

- LogLens never sees the labels. The converters write the labels into a separate answer-key
  file. A test checks that an alert label never appears in the file LogLens reads.
- OpenStack: an incident counts as correct if it overlaps the time range in which a labeled
  VM was touched. The two normal files should give few incidents.
- BGL: a one-minute window is "true" if it contains at least one alert line. A window is
  "flagged" if LogLens put an anomaly in it. I report precision, recall and F1.
- Two simple rivals were chosen before the run, so the numbers have something to be compared
  with: "flag every window" and "flag every window that has a logged error line".
- Root-cause ranking was not tested. These datasets do not say what the root cause was.

The split of BGL results by signal (error count, volume) was added after I saw the first
result. It explains a result, it does not prove anything on its own.

## First contact: nothing could be read

The first attempt, with no code changes, failed on every file.

- Apache, both OpenStack files, BGL: every line was rejected as unreadable.
- SSH: it parsed, then stopped with "This would create 525,595 windows".

None of this happened with my own logs.

## What I fixed, and why each fix is general

1. Apache error-log layout. The format `[Thu Jun 09 06:07:04 2005] [error] message` (and the
   Apache 2.4 variant with microseconds and `[module:level]`) is now read directly. This is a
   real, common format, so it is a fix to LogLens itself.
2. OpenStack and BGL need a conversion step, because the first columns of every line are a
   file name (OpenStack) or an alert label (BGL). I wrote converters in
   `backend/app/evaluation/real_logs.py`. They are tools for this test, not a change to what
   LogLens reads.
3. Crash found by BGL. The error-clustering step turns each message into a vector of words.
   A message with no words in it (only numbers or symbols) becomes an all-zero vector, and
   the distance measure is not defined for it, so the whole job failed with "unexpected
   error". It never happened on my logs. Such messages now get a cluster of their own and the
   rest are clustered as before.
4. Wrong year found by SSH. Syslog lines have no year. The code guessed the year line by line
   from the upload time, so a file running past the upload day was split across two years
   (a one-year span, hence 525,595 windows). The year is now worked out once per file: the
   first line gets the latest year that is not in the future, and later lines stay in it. A
   large jump in the month (December, then January) moves to the next year; a jump the other
   way (January, then December) is a late old line and gets the year before.

33 new tests were added: 6 for Apache, 8 for the converters, 9 for the scoring helpers,
3 for the clustering and 7 for the syslog year.

## Results (exactly as measured)

OpenStack, abnormal file (18,434 lines, 2.28 hours): 0 anomalies, 0 incidents. None of the 4
labeled VM ranges was found. I looked at why. In the labeled minutes the log has 110 to 141
lines and 1 to 2 warnings, while an ordinary minute has a median of 134 lines and about 1
warning. The injected problem is a slightly wrong sequence of ordinary events on one VM. LogLens
looks at rates for the whole system, so it cannot see that. This is a limit of the method, not a bug.

OpenStack, the two normal files:

- File 1 (6.4 hours): 1 incident, 2 anomalies. The flagged minute (03:19) has 23 ERROR lines
  from one Python traceback in nova-compute, against none in an ordinary minute.
- File 2 (20.8 hours): 8 incidents, 344 anomalies. I read the first flagged minute (16:30):
  again 23 ERROR lines from a traceback, against none at 16:10. I did not read the other
  seven incidents.
- So the one incident I could check in each file was a real error event, not a false alarm.
  "Normal" does not mean "free of errors".

BGL (first 500,000 lines, 258 hours, 15,492 one-minute windows with log lines):

- 474 windows (3.1%) contain an alert line.
- LogLens flagged 1,025 windows and 471 of them contain an alert. Precision 0.46, recall 0.99,
  F1 0.63.
- The simple rival "any window with a logged error line" flagged 543 windows, all 474 true
  ones among them. Precision 0.87, recall 1.00, F1 0.93.
- Flagging everything: precision 0.03, F1 0.06.
- LogLens did not beat the simple rule on this test.
- Split by signal, the error-count signal alone gives precision 0.87, recall 0.99, F1 0.92,
  almost the same as the rule. 489 windows were flagged only by the volume signal and just 4
  of them contain an alert. So the extra flags come from volume bursts.
- LogLens grouped the flags into 244 incidents (0.95 per hour). The labels cannot say whether
  those incidents are useful.
- Time: 188 s in the first run and 95 s in the second, for the same file. I do not know why
  they differ.

BGL's alert labels follow the log's own severity closely, and the log has more FATAL lines
(about 267,000) than alert lines (about 207,000). That favours the simple rule, and it means a
"false" window may still hold real trouble.

Apache (no labels): reads correctly now. 52,004 records plus 4,478 continuation lines (lines
with no timestamp, joined to the line before) make up all 56,482 lines. Levels: 38,081
error, 13,755 notice, 168 warn. LogLens found 1,149 incidents, 2,896 anomalies and 78 error
clusters; the pipeline took 30.3 s. I have not read those incidents. Most records are errors,
so that number may be too many.

SSH, 200,000 lines (no labels): all stages finish, the pipeline takes 40.8 s. There are no
level words in the log, so no error clusters were created and only the volume signal can fire.
618 incidents and 3,354 anomalies; their quality is not checked.

## What this proves, and what it does not

Proven:

- LogLens reads Apache, and with a converter OpenStack and BGL; it now survives the real SSH
  log and messages that have no words.
- It handles 500,000 real lines in a few minutes on an 8 GB machine without a GPU.
- On BGL its error-count signal matches a simple error-line rule, and it catches 99% of the
  alert windows.

Not proven:

- That root-cause ranking is correct. No dataset here has root-cause labels.
- That LogLens finds anomalies that are invisible in rates (the OpenStack case).
- That the incidents on Apache and SSH are useful. They were not checked.
- That any threshold is well chosen. I did not tune anything on this data, because that would
  turn the test data into training data.
- Anything about log types other than these four.

## Limits I will state honestly

- Rate-based detection misses sequence anomalies on one instance.
- The volume signal adds many flags without alerts on BGL.
- Logs without level words produce no error clusters.
- The conversion of OpenStack and BGL is a separate tool, not part of the upload.

## Interview notes

- "I tested on my own logs, they passed, so I checked on real public logs." It found three
  real bugs or gaps in the first hour. That is the point of the test.
- I wrote down the metric and the rival method before looking at any result, and the labels
  never reached the program (and a test checks that).
- The honest result is mixed: very good recall, a simple rule matches it on this data, and
  one kind of anomaly is invisible to the method. I report that, I do not hide it.
- I did not tune thresholds on the test data. Doing so would make the score meaningless.
- What I would do next: a per-instance sequence signal for cases like OpenStack, a test with a
  fault injected into a real application so the root cause is known, and reading a sample of
  the Apache and SSH incidents by hand.