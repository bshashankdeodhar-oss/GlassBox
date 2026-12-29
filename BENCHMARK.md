# The real 20-turn benchmark

This benchmark runs 20 requests through the real `GlassBoxAgent` workflow under each selected context policy.
It does not supply prerecorded assistant answers or generate token curves from
formulas. All selected policies use the same Gemini model, tool fixtures, user questions,
output limits, and 4,000-token application budget.

## What differs between the policies

| Policy | Context | Additional model work |
| --- | --- | --- |
| History baseline (`recent_history`) | Available conversation history and current distilled tool evidence; oldest messages are omitted only when the budget requires it. No learned Living Memory. | Planning, tool distillation, synthesis |
| Always-update memory (`managed`) | Six previous messages, current distilled tool evidence, and accumulated Living Memory; the same budget guard can omit optional items. | Planning, tool distillation, memory extraction, synthesis |

A third policy, `selective`, uses the same six-message window and extraction prompt
as `managed`, but invokes extraction only for new evidence or explicit user facts
and corrections. It is now the ordinary chat policy. `managed` remains available
as the unchanged always-update control. The studio runs all three policies. Policy selection uses the
same agent implementation; the benchmark subclass only selects the fixture tool
instead of the demo finance/search tools. It has no access to expected answers.
All memory-generation overhead, thinking tokens, cached input, and failed-call
usage records are included in accounting. A complete run normally makes 140
generation calls for the original two-policy comparison: 60 baseline and 80 always-update. A three-policy run adds up to 80 selective calls (73 in the offline dataset). Token-count preflights add requests.

## Dataset and answer quality

`server/engine/benchmark_dataset.py` defines `asterworks-v1`, a fictional company
evaluation. A recorded seed determines financial values and a private review code.
The seed reproduces the dataset, not Gemini's stochastic outputs.

The 20 turns cover financial facts, an acquisition, review preferences, security,
market information, R&D, customer metrics, a corrected churn value, ESG,
liquidity, and an unknown lawsuit amount. Delayed recall is tested on turns
7, 10, and 16–20. Later recall tools do **not** return the old facts again.
The private code first appears in the user's turn 2; recall prompts do not reveal
it. The churn correction must replace the earlier number. Margin and net cash
questions require arithmetic from supplied facts.

Tool evidence and the scoring oracle are separate. Expected values enter the
scorer only after the agent has answered. Final answers must be JSON with the
requested fields. The deterministic rubric checks:

- Each required value against the evidence: numbers allow 0.05 percentage points
  for `_pct` fields and 0.001 in the stated units otherwise.
- Strings after case/punctuation normalization, and exact boolean values.
- Explicit `null` for unknown values; an omitted field does not pass.
- One schema check requiring exactly the requested fields, with no extra claims.

Answer accuracy is passed checks divided by all checks, including schema checks.
Recall accuracy counts only factual fields on recall turns. These are narrow,
inspectable factual/format scores. They do not assess prose style, general
reasoning ability, or every possible hallucination. A wrong answer can receive
partial credit for correctly answered fields. No extra judge-model calls are used.

## Savings and validity

For a valid completed live run:

```
token savings % = 100 × (baseline total tokens − managed total tokens) / baseline total tokens
cost difference = baseline list-price estimate − managed list-price estimate
```

Totals come from actual per-invocation usage records, including memory extraction.
Negative savings remain negative. `quality_preserved` means managed answer and
recall accuracy are both at least the baseline's scores; it does not mean either
score is perfect. Costs remain list-price estimates, not provider invoices.

All selected policies must finish all 20 turns with provider-measured usage and no
fallbacks before a savings percentage is published. Budget rejection, unavailable
token counting, estimated usage, model mismatch, or provider fallback invalidates
the comparison. Failed/skipped turns receive failed checks, not assumed success.
Provider failures stop further calls for that policy. Known incurred usage is
still recorded. Offline fixture tests never qualify as live evidence.

One run is a paired sample, not statistical proof. Repeat with several seeds and
inspect recall failures before drawing broad conclusions about the policy.

## Running it

In Studio, select **20-Turn Benchmark**, then **Run live benchmark**. The backend
returns a job immediately and the UI polls its saved progress. Expand a turn to
see each policy's answer, expected/actual values, errors, and an execution-trace button.

Alternatively, from `server`:

```powershell
python run_benchmark.py --seeds 42 43 44 --model gemini-3.5-flash-lite
```

Live runs require valid Gemini credentials and sufficient quota. Generation
starts are paced at a minimum of six seconds apart by default; a three-policy, three-seed suite can take an hour or longer. Set `BENCHMARK_MIN_CALL_INTERVAL_SECONDS` (0–60)
before launching the backend or CLI to suit your provider quota. Pacing does not
override daily or token limits. A quota failure is a failed evaluation, not a
successful answer produced by the demo fallback.

API endpoints:

- `POST /api/scenarios/benchmark`: starts a job (202); an active job returns 409.
- `GET /api/benchmarks/latest`: reads the latest report, or returns 404. It never
  starts a run or makes model calls.
- `GET /api/benchmarks/{id}`: reads a particular report.

Reports are atomically saved after each policy-turn evaluation to
`server/benchmarks/<benchmark_id>.json`. Execution traces are saved separately to
`server/traces/<benchmark_id>_<policy>.json`. Both locations are ignored by Git.
Reports record seed, dataset version, model, policy definitions, pacing, scores,
per-turn errors and answers, usage, and trace session IDs. Existing reports are
never overwritten by a new run.
Benchmark trace sessions are read-only through the chat API, so inspecting one
cannot change the conversation being evaluated.

Only one API benchmark runs at a time within the single backend process.
Restarting the backend interrupts an active API job; partial reports and traces
remain inspectable. Jobs do not resume automatically. CLI runs are independent
and should not be started concurrently with another live run if quota is limited.

## Verification performed

The tests run both 40-evaluation and 60-evaluation comparisons through the production workflow using an
explicit offline model double that reads only its submitted context. They verify
usage totals against traces, memory-extraction overhead, recall after topic
changes, corrections, null answers, malformed output, negative savings, quality
regressions, fallback rejection, report persistence, and background job behavior.

```powershell
cd server
python -m pytest tests -q
```

A network-enabled live attempt on December 15, 2026 reached Gemini and scored
the first baseline answer correctly, then encountered HTTP 429 quota errors.
That partial attempt is invalid for savings or recall conclusions. It is saved
as `server/benchmarks/benchmark_18a20331b9ea.json`; it predates the final pacing
and fail-fast changes. A later two-policy seed-42 run completed successfully:
memory improved recall from 12/18 to 18/18 and answer checks from 52/62 to 60/62,
while using 8.38% more tokens. The selective-policy multi-seed suite is a separate
experiment; its results must not be inferred from that earlier run.


## Selective updates and multiple seeds

The gate in `server/engine/memory_policy.py` runs locally without a model call.
It fingerprints structured tool evidence after excluding source/status/appendix
metadata, and recognizes explicit user facts, preferences, and corrections.
Repeated evidence, empty evidence and recall-only questions reuse memory.
Fingerprints are committed only after valid non-fallback JSON extraction and
persist in `SessionTrace.memory_update_state`; they are not sent to the model.
Each selective decision is inspectable as a `STATE_UPDATE` trace step.

These are conservative heuristics, not semantic novelty proofs. Unstructured
noise or ambiguous user wording can cause unnecessary updates or missed cues.
No turn numbers or expected benchmark answers are used by the gate. The rubric
and extraction prompt are identical for selective and always-update policies.

The CLI accepts `--seed` or `--seeds`, `--model`, `--policies`, and `--interval`.
Three-policy reports contain 60 evaluations per seed. Policy order rotates each
turn. Costs and tokens include all auxiliary calls. The primary saved comparison
uses selective memory when present; `comparisons` preserves each memory policy's
comparison with baseline. Earlier two-policy reports remain readable.

Suite manifests in `server/benchmark_suites/suite_<id>.json` link individual seed
reports and aggregate totals. Pooled scores divide summed passed checks by summed
checks; tokens and costs are averaged per conversation. Per-seed ranges show
variation. Aggregate results are withheld if any requested run is invalid, rather
than silently dropping unfavorable or failed seeds. Three seeds are exploratory,
not evidence of a statistically established general improvement.


Live benchmarks retry transient HTTP 502/503/504 and connection failures at most twice,
including token-count preflights, with bounded delays. Each successful or final failed call records `generation_attempts`
and the earlier `provider_errors`; outcome summaries expose `provider_retries`.
Only the final provider response supplies token usage. Costs remain estimates of
reported usage, not an assertion that transient failed requests were unbilled.
Persistent outages still invalidate the comparison. Windows atomic replacements
also have a bounded retry for transient file locks; permanent write failures are
surfaced rather than treated as model-quality failures.
