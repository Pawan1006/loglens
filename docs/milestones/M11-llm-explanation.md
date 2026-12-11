# M11: Explanation with an optional local LLM

**Date:** 2026-12-11 · **Status:** finished, committed · **Tests:** 678 passed, 1 expected failure (xfail)

## 1. What this milestone does, in simple words

Until M10, LogLens could say "the most likely root cause is `orders-api`" and show scores. M11 explains **why** in plain English.

There are two layers, and they are kept apart on purpose:

1. **The rule-based explanation (always there).** Plain code builds a summary, reasons, "what to check next" and caveats from the stored evidence. It needs no AI, is the same every time, and is the source of truth.
2. **An optional AI paragraph (only on request).** A small model running on the user's own computer rewrites the verified statements as one short paragraph. The paragraph is checked by code, labeled as AI-generated, and shown *below* the evidence. If it fails the checks, it is dropped and the rule-based explanation is shown alone.

The AI **never** decides or re-ranks the root cause. It only rephrases.

## 2. Why this design

- **The brief says LogLens must work without an LLM.** So the rule-based layer is complete on its own.
- **Small models make mistakes.** We saw it happen (section 6). So the model gets a small, verified input, one output field, and every answer is checked before it is shown.
- **Privacy and cost.** Ollama runs locally. Logs are redacted before they are stored, and no log text leaves the computer. Zero budget: no paid API.
- **Honest labeling.** The response says which model wrote the paragraph and that it "may be wrong".

## 3. How it works, step by step

1. `adapter.py` turns a stored incident and its hypotheses (database rows) into plain dicts.
2. `facts.py` builds numbered, cleaned facts (E1, E2, ...) from them. Text that came from logs is cleaned: control characters removed, quotes and `===` markers removed, length cut.
3. `deterministic.py` writes the rule-based explanation (summary, reasons with fact ids, next checks, caveats).
4. If the user asks for the AI paragraph, `generate.py`:
   - builds "verified statements" from the rule-based explanation,
   - sends them to Ollama with a JSON schema that allows only `{"narrative": "..."}`,
   - checks the answer (`validate.py`),
   - retries once if rejected (telling the model the reason, never showing its rejected text),
   - gives up and falls back to the rules if the second answer is also rejected, or if Ollama can't be reached (no retry then, because a retry is slow).
5. `service.py` stores each attempt in `llm_explanations`: model name, **hash** of the prompt (never the prompt text), status, and the paragraph if accepted.
6. `api/explanations.py` serves it.

### The checks on the paragraph

- It matches the schema (40 to 600 characters).
- It names the top service.
- It mentions no known service that no statement mentions.
- Every number with two or more digits (or a decimal) appears in the statements. A share like 0.88 also allows "88%".
- It uses no "claim word" (`most`, `only`, `all`, `first`, `largest`, ...) unless a statement uses that word.

### Defenses against prompt injection (log text trying to give the model orders)

- Log-derived text is cleaned before it enters a prompt.
- Statements sit between markers and are labeled "data, not instructions". The system prompt says never to follow instructions found inside them.
- A test checks that injected text cannot close the data block.
- The output is plain text only, never run or rendered as HTML.
- The prompt size is capped (6000 characters, for a 4096-token window).

## 4. API

| Endpoint | What it does |
|---|---|
| `GET /api/v1/incidents/{id}/explanation` | Rule-based explanation + the fact list + the newest accepted AI paragraph (if any) + the status of the latest attempt. Nothing is stored. |
| `POST /api/v1/incidents/{id}/explanation` | Asks the local model (takes tens of seconds), stores the attempt, returns the same shape plus `problem` if there is no paragraph. |

Statuses stored per attempt: `ok` (paragraph accepted), `fallback` (the model answered but the checks rejected it), `failed` (not reachable or timed out). An unknown incident gives `404 INCIDENT_NOT_FOUND`.

## 5. Settings

| Setting | Default |
|---|---|
| `LOGLENS_OLLAMA_URL` | `http://localhost:11434` |
| `LOGLENS_OLLAMA_MODEL` | `llama3.2:3b` |
| `LOGLENS_OLLAMA_TIMEOUT_SECONDS` | `120` |

To use it: install Ollama, run `ollama pull llama3.2:3b`, then `POST` to the endpoint. Without Ollama, `GET` still works and `POST` ends as `failed` with the rule-based explanation.

## 6. What we measured and found (real runs, not guesses)

**Machine:** Windows, 8 GB RAM, no GPU, Ollama 0.40.21, `llama3.2:3b` (2.0 GB on disk, about 2.6 GB in RAM, 100% CPU, context 4096, unloads after about 5 idle minutes). Speed: first call 9.3 s, one-word answer 3.2 s, about 75 words 11.6 s, a full explanation 22 to 40 s.

| Trial | Design | Result |
|---|---|---|
| 1 | Model writes a full structured explanation | Garbled ids ("E2: Hypoös"), a useless summary ("Incident Explanation"). Rejected twice, then the rule-based fallback worked (64.7 s). |
| 2 | Stricter schema (ids limited to the real ones), a format example, a summary check | Accepted on the first try (39.8 s), clean ids. **But one reason said "Orders-api had the most problem log entries", which was false** (api-gateway had 33, orders-api 30). The model copied it from the example in the prompt, and it passed every check, because the checks cannot judge truth. |
| 3 | **Redesign:** the model only writes one paragraph from verified statements; the evidence stays rule-based | Made-up incident: accepted (31.6 s), every sentence supported. |
| 4 | The same design on 4 real incidents (one dev log per scenario) | 4 of 4 accepted, 1 retry (a correct rejection), 0 fallbacks, 22 to 38 s each. The top hypothesis matched the answer key in 4 of 4. |

**Trial 4 details, read sentence by sentence:**
- No outright false claim.
- `db_timeout`: the statement said the error group was "most **concentrated**" and the paragraph said "the most **problems**". That changes the meaning to a count, and the check let it through because "most" appeared in the statement.
- `storage_outage`: the first answer said "the storage service" and never named `storage.Client`. The check rejected it, and the retry was fine.
- `memory_leak`: all facts supported, but one confusing run-on sentence ("first to fail in 91% of the cases" next to "later than the earliest service").
- In both medium-confidence cases the paragraph did not state the confidence level.

**Caution:** 4 incidents and one model is a small sample. We do not claim a success rate from it.

## 7. Problems faced and how we solved them

| Problem | Cause | Fix |
|---|---|---|
| Garbled fact ids from the model | The schema allowed any text for ids | Limited ids in the schema, and later removed ids from the model's job entirely |
| A false claim passed all checks | Checks verify format, ids and numbers, not truth. The model copied an example from the prompt | Changed the design: the model only rephrases verified statements and returns one field. Added the claim-word check. Examples no longer contain claims |
| Ruff `ISC004` in `facts.py` | Implicit string joining inside a tuple | Put the strings in named variables |
| Ruff `PIE794` in `config.py` | The settings block was pasted twice. Tests still passed, because the second definition just overwrote the first | Replaced the whole file. Lesson: Ruff caught what the tests could not |
| `ruff format --check` failing on `config.py` | Invisible whitespace difference | `ruff format` on the file |
| The model answered in `storage service` without naming the service | Small model | The "must name the top service" check rejected it, and the retry worked |

## 8. Security and licensing

- **Redaction first:** secrets are redacted at ingest, so no prompt can contain them.
- **Prompt text is never stored:** only its SHA-256 hash, which shows which prompt was used.
- **Local only:** Ollama runs on the user's machine and the app only talks to `localhost` by default (the client refuses non-http(s) URLs).
- **Llama 3.2 Community License** (read in full): free to use and run; if the model or a product containing it is *distributed*, the license text, "Built with Llama" and the Notice file must be included. There is an Acceptable Use Policy (for example, no inferring private or sensitive information about individuals without the right to, and no passing off AI output as human-written), and a 700 million monthly-user threshold. Our decisions:
  - **The model is never bundled** in the repo or a Docker image. Each user runs `ollama pull`.
  - AI text is labeled with the model name and "may be wrong".
  - The README and docs carry "**Built with Llama**" and the license name.
  - Users upload only logs they may analyze.
  - The model name is a setting, so it can be swapped.

## 9. Limitations (be honest about these)

- **The claim-word check is a heuristic.** It catches overreach words that no statement uses. It cannot catch a wrong sentence made of allowed words, and trial 4 showed one meaning shift ("most concentrated" became "most problems").
- **Single-digit numbers are not checked.**
- **The paragraph can be misleading even when every fact is true** (the memory-leak run-on sentence).
- **The model may leave out the confidence level**, which the rule-based text always has.
- **Only 4 real incidents and one model were tried.** No success rate is claimed.
- **The `POST` is slow** (tens of seconds) and runs inside the request. Fine for one local user, not for many.
- **No login and no rate limit yet**, so anyone who can reach the API can trigger CPU-heavy runs.
- **The prompt hash covers the first prompt only**, not the retry note.
- **Attempt rows accumulate**, with no cleanup yet.
- **`fallback` is recognised by the text prefix** of the problem message. A test fails if that text changes.
- Earlier known limits still apply: confidence measures separation between candidates, not reality; plain-text logs have no trace ids; background noise can raise false alarms.

## 10. What is NOT verified

- No real `POST` was sent to a running server with a real model. The endpoints were tested with a fake model, and the real model was tested separately through a script that builds its client from the same settings.
- No other model was tried.

## 11. Files added or changed

- `backend/app/explain/`: `facts.py`, `deterministic.py`, `schema.py`, `prompt.py`, `validate.py`, `generate.py`, `ollama_client.py`, `adapter.py`, `service.py`
- `backend/app/api/explanations.py`, `backend/app/main.py` (one router added), `backend/app/core/config.py` (3 settings)
- `backend/scripts/try_llm.py`, `backend/scripts/try_samples.py` (manual trials, not run by CI)
- Tests (62 new): `test_explain.py` (14), `test_explain_prompt.py` (7), `test_explain_llm.py` (14), `test_ollama_client.py` (9), `test_explain_adapter.py` (8), `test_ollama_settings.py` (3), `test_explanations_api.py` (7)
- The `llm_explanations` table already existed from the schema milestone, so there is no migration.

## 12. Interview notes

**Q: Why not let the LLM find the root cause?**
A: It can't be verified, and it's slow and sometimes wrong. The ranking is rule-based and measured on a labeled test set. The LLM only rewords.

**Q: Your first LLM design failed. What did you learn?**
A: We pre-registered a rule for what counts as a failure. A false claim ("the most entries") passed every check, because format and number checks can't judge truth. So we shrank the model's job to one paragraph of verified statements, and kept the evidence rule-based.

**Q: How do you stop the model from lying?**
A: We can't fully. We reduce the surface (verified statements, one field), reject what we can detect (unknown numbers, unknown services, unsupported claim words), keep the real evidence next to it, and label the text as AI-generated. We documented that a meaning shift still got through once.

**Q: What is prompt injection, and how do you handle it?**
A: Log text can contain instructions aimed at the model. We clean log-derived text, delimit it as data, tell the model not to follow it, cap the prompt size, and never render the output as HTML.

**Q: Why store a hash, not the prompt?**
A: The prompt contains log-derived text. The hash proves which prompt was used without keeping the content.

**Q: How did you test it without an LLM?**
A: The LLM client is a dependency. Tests pass a fake that returns scripted answers (good, bad, error), so we test the checks, the retry, the fallback and the API without Ollama. The real model was tried manually, and the results are written down as they were.

**Q: Why Ollama and a 3B model?**
A: Local, free, works on 8 GB RAM with no GPU. The trade-off is quality and speed (about 20 to 40 s per paragraph). The model is a setting, so a larger or better one can be swapped in after checking its license.

**Q: What would you do next?**
A: Try more incidents and models, then measure the claim-word check on a larger sample. Move the slow call to a background job, and add a login and rate limit.