# Token accounting and context budgets

All production model calls pass through `GlassBoxAgent._generate` and
`LLMClient.generate`. This includes planning, each tool-result distillation,
memory extraction, schema reflection, and synthesis.

## Accounting

Each invocation is immediately persisted as an `LLM_CALL` step in
`server/traces/<session_id>.json`. Its `llm_calls` entry records the actual
prompt, external system instruction, response, model, latency, input tokens,
output tokens including thinking, cached input, usage provenance, and input/output
cost estimates. Workflow summary steps add no usage or cost. Earlier usage stays
recorded even if a later step is rejected by the budget gate.

Provider usage metadata is preferred. Missing usage is labeled `estimated`;
failed generations with local fallback text are labeled `unavailable` and WARNING.
They contribute no **confirmed** usage. Zero recorded cost in that case does not
prove that the provider charged nothing. Local fallback output is not charged
as if Gemini generated it. Token-count service failures block generation entirely.

Costs are backend list-price estimates, not invoices. The calculation is:

```
input cost = ((input - cached input) * input rate + cached input * cached rate) / 1,000,000
output cost = (visible output + thinking tokens) * output rate / 1,000,000
```

Rates live in `server/engine/tracer.py`, in `PRICING_TABLE` and `get_pricing`.
Gemini 3.6 Flash standard paid-tier rates were verified on December 14, 2026:
$0.75 input, $3.75 output, $0.075 cached input per million tokens. The published
January 1, 2027 rates are selected automatically at twice those rates (UTC date).
Free tiers, credits, taxes, cache storage, and other non-token charges are excluded.
The frontend renders persisted backend costs rather than applying its own rates.
Costs retain 12 decimal places when accumulating, avoiding per-call micro-dollar
rounding losses. Unknown models do not silently borrow another model's pricing.

Source: [Google Gemini API pricing](https://aistudio.google.com/docs/pricing#gemini-3.6-flash).

Historical trace totals are preserved. Missing historical invocations cannot be
reconstructed, so earlier sessions can contain incomplete legacy accounting.
The 20-turn benchmark now runs the actual agent under two context policies,
uses runtime usage records, and scores recall and factual answer quality. See
[BENCHMARK.md](BENCHMARK.md) for its dataset, validity gates, and limitations.

## Budget enforcement

The application limit is configured with `ContextEngine(budget_limit=4000)` in
`server/engine/context_engine.py`. It is an application policy, not Gemini's
native context window. Every production call must satisfy:

```
provider-counted complete input + max_output_tokens + 32 safety tokens <= 4000
```

Synthesis reserves 800 output tokens, leaving at most 3,168 input tokens. Other
calls use their own output reservations. System instructions are included once
as external system instructions; they are no longer duplicated in synthesis.

`fit_prompt` preserves the current user request and required instructions. When
needed it omits optional items in this order: tool buffers, oldest conversation
messages, then memory entries. It removes whole items, recounting until the
request fits. This is a deterministic omission policy, not a guarantee that
every important fact survives. Saved conversation and memory remain intact.
The existing distillation input preview is explicitly labeled when truncated.

Production uses Gemini's `countTokens` service on the complete
`generateContentRequest`, including system instructions, via the SDK's public
`HttpOptions.extra_body` support. Generation independently checks the budget
again. The guard does not use the character heuristic. Component sizes in the
context chart remain labeled estimates; the request total is provider counted.

If required input cannot fit, the API returns HTTP 422 and records a failed
budget step. If token counting is unavailable, it returns HTTP 503 without
sending generation. The studio displays the error. Token preflight adds service
requests and latency; these are not generation completions.

Each invocation's `context_breakdown` stores its reservation, count source,
omission count and pruned tokens. Session pruning totals count these once per
invocation, never again for reused workflow snapshots. `cost_saved_usd` is the
modeled list-price value of omitted input, not a measured invoice saving.

## Validation

Run `python -m pytest tests -q` from `server`, then `npx --no-install tsc --noEmit`
and `npm run build` from `client`. Tests use offline provider-shaped responses
and a real SDK client with a mock HTTP transport. They cover complete call totals,
thinking/cache accounting, fallback/missing metadata, exact budget boundaries,
large user/system/Unicode inputs, history and memory eviction without archive
loss, count-service outages, and preserving usage before later failures.

The changes improve request bounds and measurement. They do not train the model
or demonstrate improved answer accuracy; that requires a separate quality and
recall evaluation.
