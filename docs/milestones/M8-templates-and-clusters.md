# Milestone 8: Message templates and error clusters

## What this milestone does (in simple words)

Logs repeat themselves. "Timeout after 5 ms" and "Timeout after 9 ms" are the same message
with a different number. This milestone teaches LogLens to see that.

1. **Templates.** Every log message is turned into a *template* by replacing the parts that
   change (numbers, IDs, IP addresses, key=value values) with placeholders.
   `Connection timeout after 5012 ms (table=orders)` becomes
   `Connection timeout after <NUM> ms (table=<VAL>)`. Each entry points to its template.
2. **Error clusters.** Templates of warnings and errors are grouped by similar wording, so
   "Failed to load products for category kitchen: ..." and the same line for shoes, books and
   phones become one problem.
3. **New templates per window.** The window features now count how many templates appear for
   the first time in each time window. A burst of never-seen messages is a typical sign of a
   new problem.

## Why we did it

- Thousands of lines become a short list of distinct messages. A person (and later the root
  cause ranking) can reason about 20 templates, not 2,800 lines.
- Root cause analysis needs to know *what* went wrong, not only *when*. Templates and clusters
  are the "what".
- Everything is rule-based and works without an LLM, as required.

## How it works

### Templates (`app/logtemplates/extract.py`)
- A list of regular-expression rules is applied in a fixed order: UUID, IPv4, hex values
  (`0x...` and long hex strings), mixed letter-and-digit IDs of 8+ characters, `key=value`
  values, then plain numbers. Order matters: UUIDs and IPs must be masked before the number
  rule would break them into pieces.
- Redaction placeholders written at ingest (`[EMAIL]`, `[SECRET]`, ...) are left alone.
- The patterns use lookbehinds so they run in linear time (no catastrophic backtracking on
  hostile input).
- `template_hash` is the SHA-256 hex digest of the template text (64 characters).

### Storing templates (`app/services/templates.py`)
- Entries are read in chunks of 5,000 (keyset pagination by id), so a big log never sits in
  memory at once.
- Templates belong to the upload. Re-analysing an upload replaces its templates.
- Safety cap: at most 5,000 distinct templates per upload. After that, new messages share one
  overflow template, `<too many different messages>`. Without this, a log where every line is
  different would create a template per line.
- `occurrences` is written at the end.

### Clusters (`app/clustering/agglomerative.py`, `app/services/clusters.py`)
- Only templates that have WARNING, ERROR or CRITICAL entries are clustered. (The memory-leak
  root cause is only a WARNING, so an ERROR-only filter would miss it.)
- Placeholders are removed, the text is lower-cased, and each template becomes a TF-IDF vector
  (words that appear everywhere weigh little, rare words weigh a lot).
- Agglomerative clustering with cosine distance and average linkage merges the closest groups
  until the closest pair is further apart than the threshold, **0.5** (an untuned starting
  value).
- A cluster stores: size (number of warning/error/critical *entries*, INFO entries of mixed
  templates are not counted), first and last seen, a representative text (the member with the
  most problem entries), and links to its templates. The biggest cluster gets the lowest id.
- The job's `parameters` records the algorithm and the threshold, so a result says how it was
  made.
- Safety cap: at most 2,000 templates are compared (the cost grows with the square of the
  number of templates). Rarer ones beyond that stay alone.

### Pipeline
Stages are now: parsing, templates, clusters, features, anomalies (progress 0, 20, 40, 60, 80%).

## Results on the sample logs (real numbers)

| Sample | Distinct templates | Templates with warnings or errors | Clusters at 0.5 | Clusters at 0.3 / 0.5 / 0.7 |
|---|---|---|---|---|
| bad_deploy | 19 | 4 | 4 | 4 / 4 / 4 |
| db_timeout | 23 | 12 | 7 | 8 / 7 / 5 |
| memory_leak | 18 | 6 | 5 | 6 / 5 / 4 |
| normal_baseline | 15 | 3 | 3 | 3 / 3 / 3 |
| storage_outage | 14 | 8 | 8 | 8 / 8 / 6 |

- In every incident sample, the answer key's root-cause pattern is exactly one template and
  one cluster of its own, not merged with anything else (18, 82, 55 and 37 entries).
- In `db_timeout`, five `Failed to load products for category X` templates merged into one
  cluster of 64 entries.
- In `memory_leak`, the root cause (garbage collection pauses, WARNING level only) is the
  largest cluster.
- The healthy log has 3 background clusters (gateway "completed" lines, `Card declined`,
  `Slow query`). `Card declined` also shows up in three incident logs.

## Problems we faced and how we solved them

| Problem | Solution |
|---|---|
| The key=value rule turned `password=[SECRET]` into `password=<VAL>]`, destroying the redaction placeholder. | The rule skips values that start with `<` or `[`. A test (`test_redaction_placeholders_survive`) keeps it fixed. |
| Regular expressions on hostile text can take very long. | Patterns use lookbehinds and bounded forms so they run in linear time. |
| A log where every line differs would create a template per line. | Cap of 5,000 templates plus an overflow template. |
| Clustering cost grows with the square of the number of templates. | Cap of 2,000 clustered templates. |
| SQLite returns datetimes without a time zone. | `as_utc` makes them timezone-aware before comparing. |
| Cluster expectations in the tests were hand-calculated. | The tests passed on the first run. The sample tests use only numbers read from the real report. |

## Limitations

- The masking rules cannot know that a plain word varies (a category name). Clustering
  repairs this for errors, but templates themselves stay separate.
- HTTP status values are masked, so a 200 and a 500 line share one template.
- Clustering looks at wording only. Two different problems with similar sentences can merge,
  and one problem with different sentences (`Failed to create order ...: database connection
  timeout`) stays apart. Linking those is the job of correlation (M9).
- The distance threshold 0.5 is not tuned. If it is tuned later, it must be on the dev seeds
  of the generated suite, not on the five sample files.
- Cluster size alone cannot find the root cause: in `db_timeout` two clusters have 82 entries
  and in `storage_outage` three have 37. The earliest line is not always the labeled pattern
  either. M10 has to use timing, services and trace ids.
- English text only. Templates belong to one upload, they are not shared between uploads.
- The first window of each service shows all its initial templates as "new".

## How to check it

```
cd backend
pytest -q                # [TOTAL] passed, 1 xfailed
ruff check . ; ruff format --check .
python -m scripts.template_report "..\datasets\samples"
python -m scripts.cluster_report "..\datasets\samples"
```

## Interview notes

**What is a log template and why do you need it?**
The constant part of a message with the variable parts replaced by placeholders. It reduces
thousands of lines to a short list of message types, which can be counted, compared over time
and clustered.

**Why rules instead of a learned parser like Drain?**
Rules are simple, fast, have no training step and are easy to explain and test. The cost is
that they cannot know a plain varying word. A learned parser is a possible later upgrade.

**Why cluster templates and not raw messages?**
There are far fewer templates than lines, so clustering is cheap, and the masking has already
removed the noise that would hide the similarity.

**How does the clustering work?**
TF-IDF turns each template into a vector. Cosine distance measures how different two vectors
are. Agglomerative clustering with average linkage starts with each template alone and keeps
merging the two closest groups until the closest pair is further apart than the threshold.

**Why agglomerative and not k-means?**
We do not know how many problems there are. With a distance threshold the number of clusters
comes out of the data. K-means needs it in advance.

**How did you choose the threshold?**
We did not tune it: 0.5 is a starting value. We checked how the cluster count changes at 0.3
and 0.7 and wrote that down. Any tuning must use the dev seeds, and the test seeds stay for the
final evaluation.

**How do you know the clusters are useful?**
On the samples, each answer-key root cause is one clean cluster, similar messages merge, and a
healthy log has only a few background clusters. The tests also state the limits openly.

**What can go wrong?**
Different problems with similar wording merge, one problem with varied wording stays split,
and a cluster's size is not a ranking. That is why the root cause ranking in a later milestone
uses timing and services as evidence as well.