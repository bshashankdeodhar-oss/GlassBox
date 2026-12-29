# Selective-memory live benchmark

Selective memory is implemented and verified by 57 backend tests, TypeScript
checking, and a production frontend build. The live three-seed suite did not
produce a valid aggregate comparison: only seed 42 completed with valid usage
for all policies. Do not advertise these results as three-seed validation.

Suite: `server/benchmark_suites/suite_b7dd0ff79c01.json`.
Model: `gemini-3.5-flash-lite`; budget: 4,000 tokens per invocation;
seeds: 42, 43, 44; generation pacing: six seconds minimum.
The seed changes the fixture dataset, not the provider's stochastic generation.

| Seed | Report | Valid comparison | Outcome |
| --- | --- | --- | --- |
| 42 | `benchmark_d59119226b2c` | Yes | All three policies completed all 20 turns |
| 43 | `benchmark_a4e9842da609` | No | History policy's turn-19 token-count preflight failed; generation was withheld |
| 44 | `benchmark_c5480836a3be` | No | Gemini returned HTTP 429 quota errors from turns 7–8 |

Reports are under `server/benchmarks/`; linked execution traces are under
`server/traces/`. Both are local artifacts ignored by Git. Earlier interrupted
attempts remain separate and are excluded from this comparison.

## Valid seed 42 only

| Measure | History baseline | Always-update memory | Selective memory |
| --- | ---: | ---: | ---: |
| Delayed recall | 16/18 (88.89%) | 18/18 (100%) | 18/18 (100%) |
| Answer checks | 57/62 (91.94%) | 60/62 (96.77%) | 61/62 (98.39%) |
| Total tokens | 49,012 | 58,454 | 45,848 |
| Logical generation calls | 60 | 80 | 73 |
| Memory extraction calls | 0 | 20 | 13 |
| Estimated cost | $0.0206656 | $0.0254804 | $0.0213752 |
| Recorded provider retries | 1 | 1 | 1 |

Selective memory used 21.57% fewer tokens and cost 16.11% less than always-update
memory. It eliminated seven of twenty memory extraction calls (35%). Compared
with history alone, selective memory used 6.46% fewer tokens but cost $0.0007096
more (3.43%): the mix included more expensive output tokens. Token savings do
not automatically imply cost savings.

These totals include planning, tool distillation, extraction when requested,
and synthesis, using provider-reported usage. Prices configured for this suite
were $0.30 per million input tokens, $2.50 per million output tokens, and $0.03
per million cached input tokens. Estimates are not invoices and do not establish
whether transient failed attempts without returned usage were billed.

Selective memory's one failed check initially represented the review code as a
number and dropped its `MICA-` prefix. Its later recall of the complete code
passed. The rubric uses strict factual/format checks; equivalent expanded
wording can fail. Scores do not assess general prose quality.

## How selective updates work

`server/engine/memory_policy.py` locally fingerprints meaningful structured tool
evidence and recognizes explicit user facts, preferences, and corrections.
New evidence triggers the existing extraction call; repeated or empty evidence
and recall-only requests reuse saved memory. Valid updates commit fingerprints
to persisted session state. Every decision is visible in the trace.

The gate makes no additional model call and has no access to benchmark answers.
It uses conservative language heuristics rather than semantic novelty detection,
so unfamiliar wording can still cause unnecessary updates or missed facts.
Gemini's weights are unchanged; GlassBox changes the context it supplies.

The next live verification requires working Gemini quota and reliable token-count
access. Repeat the unsuccessful seeds and retain every outcome. Until all planned
seeds are valid, there is no multi-seed claim of consistent recall or cost gains.
