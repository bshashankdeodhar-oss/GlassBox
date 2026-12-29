# Session memory implementation

Each session is stored locally in `server/traces/<session_id>.json`.
The path is resolved relative to the backend code, so changing the launch
directory does not change the global tracer's storage location. These generated
files are excluded from Git by `.gitignore`.

The session document contains:

- `conversation_turns`: the full ordered archive of completed user/assistant
  exchanges, with `role` and `content` for each message.
- `living_memory`: structured facts extracted by the model, merged into the
  session's previous memory.
- `steps`: execution details, including prompts and independent memory snapshots.

## Request lifecycle

1. The chat handler finds or creates the session identified by `session_id`.
2. The agent loads its saved memory and conversation, then appends the current
   user message to a working copy.
3. Planning receives the six most recent previous messages and saved memory. Fact extraction receives
   the conversation and tool summaries. Synthesis receives conversation context
   through the existing context assembly engine.
4. After synthesis returns, the user message and assistant answer are appended
   to the full conversation archive and saved alongside the updated memory.
5. A new backend process can load the same JSON file on the next request.

The browser keeps only the selected session ID in local storage under
`glassbox.sessionId`. On refresh it fetches that session from the backend.
Conversation contents remain in the backend session file and the rendered app
state; local storage is not the conversation database.

The chat component displays all archived exchanges in order. Older trace files
without `conversation_turns` still load: their memory remains available, and
their recorded synthesis outputs are displayed. Missing historical user messages
cannot be reconstructed from those old files.

## Persistence details

Writes use a temporary file in the trace directory and an atomic replacement of
the session document. Per-session locks serialize requests within one backend
process. Memory snapshots use deep copies so later updates cannot change an
earlier step's snapshot. This storage design supports a single backend process;
multiple worker processes would need shared transactional storage or file locks.

## Effect on the model

This changes the context sent with each request. It does not train or modify
Gemini's weights. Follow-up questions can refer to earlier messages, answers,
and retained facts, including after a backend restart. Extracted facts can still
be wrong; this change does not establish factual accuracy or perfect recall.

The archive remains complete when optional context is omitted from a working
prompt. Every model call now verifies its input plus reserved output against the
configured budget. See [TOKEN_ACCOUNTING.md](TOKEN_ACCOUNTING.md) for accounting,
pruning, provider-count verification, and remaining evaluation limits.

## Validation

Run `python -m pytest tests -q` from `server`. Conversation regression tests use
a recording model without calling Gemini. They check recall after a topic change
and a fresh backend runtime, session isolation, legacy file compatibility,
concurrent updates, and independent historical snapshots.

From `client`, run `npx --no-install tsc --noEmit` and `npm run build`.
The replay component's callback was also corrected so TypeScript checking passes.


The default agent now uses selective memory extraction. New evidence and explicit
user facts/corrections trigger extraction; repeated evidence and recall-only
turns can skip it. Decision fingerprints persist in `memory_update_state`, separate
from Living Memory. See BENCHMARK.md for policy comparison and limitations.
