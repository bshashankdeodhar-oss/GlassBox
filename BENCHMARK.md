# The real 20-turn benchmark

This benchmark runs 20 requests through the real `GlassBoxAgent` workflow twice.
It does not supply prerecorded assistant answers or generate token curves from
formulas. Both policies use the same Gemini model, tool fixtures, user questions,
output limits, and 4,000-token application budget.

## What differs between the policies

| Policy | Context | Additional model work |
| --- | --- | --- |
| History baseline (`recent_history`) | Available conversation history and current distilled tool evidence; oldest messages are omitted only when the budget requires it. No learned Living Memory. | Planning, tool distillation, synthesis |
| Managed memory (`managed`) | Six previous messages, current distilled tool evidence, and accumulated Living Memory; the same budget guard can omit optional items. | Planning, tool distillation, memory extraction, synthesis |

The managed policy is also the ordinary chat policy. Policy selection uses the
same agent implementation; the benchmark subclass only selects the fixture tool
instead of the demo finance/search tools. It has no access to expected answers.
All memory-generation overhead, thinking tokens, cached input, and failed-call
usage records are included in accounting. A complete run normally makes 140
generation calls: 60 baseline and 80 managed. Token-count preflights add requests.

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

Both policies must finish all 20 turns with provider-measured usage and no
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
see both answers, expected/actual values, errors, and an execution-trace button.

Alternatively, from `server`:

```powershell
python run_benchmark.py --seed 42
```

Live runs require valid Gemini credentials and sufficient quota. Generation
starts are paced at a minimum of six seconds apart by default; a complete run
can take 15 minutes or longer. Set `BENCHMARK_MIN_CALL_INTERVAL_SECONDS` (0–60)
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

The tests run all 40 evaluations through the production workflow using an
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
and fail-fast changes. No full live savings or quality result has been verified.
