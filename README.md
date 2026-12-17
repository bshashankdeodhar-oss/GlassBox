# GlassBox

An observable AI agent runtime and context debugging studio built with FastAPI,
React, TypeScript, and Gemini.

GlassBox records model calls, tool results, conversation state, token usage,
context-budget decisions, and failure recovery attempts. Its studio lets you
inspect a run step by step and compare context policies using a real 20-turn
agent evaluation.

## What works today

- **Persistent conversations:** messages and Living Memory are restored between
  requests and backend restarts. The browser remembers the selected session.
- **Per-call accounting:** planning, tool distillation, memory extraction,
  reflection, and synthesis each produce a saved usage record. Input, output,
  thinking, cached tokens, and usage provenance are recorded.
- **Enforced context budgets:** every production generation is checked using the
  provider's tokenizer, including system instructions, reserved output, and a
  safety margin. Optional context is omitted when necessary; oversized required
  input is rejected.
- **Execution inspection:** a waterfall, context breakdown, raw prompts,
  responses, tool payloads, memory snapshots, cost estimates, and a historical
  step scrubber.
- **Failure demonstrations:** injected noisy tool payloads and invalid tool
  arguments exercise sanitization, reflection, and diagnostic autopsies.
- **Real 20-turn benchmark:** two context policies run through the actual agent,
  with scored recall, corrections, calculations, unknown answers, and measured
  usage. Progress, reports, and execution traces are saved.

## Quick start

You need Python, Node.js/npm, and a Gemini API key with access to the configured
model and sufficient quota. Run commands from the repository root unless a
working directory is shown.

### 1. Install dependencies

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r server/requirements.txt pytest
npm --prefix client ci
```

Create `server/.env` using [server/.env.example](server/.env.example) as a guide:

```dotenv
GEMINI_API_KEY=your_api_key_here
BENCHMARK_MIN_CALL_INTERVAL_SECONDS=6
```

`server/.env` is ignored by Git. The configured model is `gemini-3.6-flash`.

### 2. Start the backend

In a terminal with the virtual environment activated:

```powershell
cd server
python -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```

### 3. Start the studio

In another terminal:

```powershell
cd client
npm run dev
```

Open [GlassBox Studio](http://localhost:3000).
The backend's [API documentation](http://127.0.0.1:8000/docs) is available while
it is running. Vite proxies `/api` requests to port 8000.

On Windows, `run.bat` can launch both processes after setup when the required
Python environment and npm are available in the launching terminal.

## How requests work

```mermaid
flowchart LR
    UI[React studio] --> API[FastAPI]
    API --> Agent[Agent workflow]
    Agent --> Plan[Planning]
    Plan --> Tools[Tool execution and distillation]
    Tools --> Memory[Living Memory extraction]
    Memory --> Budget[Context assembly and token preflight]
    Budget --> Answer[Gemini synthesis]
    Agent --> Trace[JSON traces and conversation state]
    Trace --> UI
```

The orchestrator uses a fixed workflow and keyword-based tool selection. The
financial research tools read local fictional fixtures; they do not query live
financial databases, SEC filings, or a vector index. Gemini handles model calls.
The benchmark supplies its own versioned fictional evidence through the same
agent tool interface.

### Context and usage

The default managed policy supplies six previous messages plus Living Memory.
The saved conversation archive remains complete when working context is omitted.
Every production generation must satisfy:

```text
provider-counted input + reserved output + 32 safety tokens <= 4,000
```

Synthesis reserves 800 output tokens, leaving at most 3,168 input tokens. If the
current message and required instructions cannot fit, the API returns HTTP 422.
If token counting is unavailable, generation is blocked with HTTP 503.

Costs are backend list-price estimates, not provider invoices. Missing usage is
labeled estimated or unavailable. Local fallback text does not create invented
provider token usage. Historical traces can contain incomplete legacy totals.

Read [SESSION_MEMORY.md](SESSION_MEMORY.md) and
[TOKEN_ACCOUNTING.md](TOKEN_ACCOUNTING.md) for implementation details.

## Run the real benchmark

Select **20-Turn Benchmark → Run live benchmark** in Studio, or run this from
`server` with the Python environment activated:

```powershell
python run_benchmark.py --seed 42
```

| Policy | Context | Generation calls per turn |
| --- | --- | --- |
| History baseline | Available history, current distilled evidence, no learned memory | 3 |
| Managed memory | Six previous messages, current distilled evidence, Living Memory | 4 |

Both policies use the same model, questions, evidence, and 4,000-token limit.
A complete run normally makes **140 generation calls**, plus token-count
preflights. These consume API quota and may incur charges. Default pacing can
make a run take **15 minutes or longer**. Adjust
`BENCHMARK_MIN_CALL_INTERVAL_SECONDS` between 0 and 60 to match available quota.

The seeded dataset tests delayed recall, a private code, superseded facts,
financial calculations, and explicit unknown answers. Expected answers are kept
outside the agent's prompts. JSON field and schema checks produce inspectable
factual-quality scores; they do not measure general writing quality.

Token savings include every model invocation and memory-extraction overhead.
Negative savings remain negative. Savings are published only when both policies
finish with provider-measured usage and no fallbacks. Reading benchmark reports
never starts a run or makes model calls.

**Live validation status:** the December 15, 2026 network-enabled attempt reached
Gemini and scored its first baseline answer correctly, then hit HTTP 429 quota
errors. No complete live savings or recall result has been verified. The old
71.8% demo figure came from a simulation and is not a result of this benchmark.

See [BENCHMARK.md](BENCHMARK.md) for the rubric, validity rules, pacing,
reproducibility, and report format.

## Tests and build

Backend checks use offline model fixtures and a mock SDK transport; they do not
make live Gemini calls. Configure `server/.env` before importing the runtime.

```powershell
# From server, with the Python environment activated
python -m pytest tests -q

# From client
npx --no-install tsc --noEmit
npm run build
```

The suite covers persistence across runtime restarts, session isolation, complete
usage accounting, context-budget boundaries, recall scoring, invalid comparisons,
background benchmark jobs, and read-only benchmark traces. The last verified
backend run passed **48 tests**; TypeScript checking and the frontend build passed.

## Storage and API

| Location | Contents |
| --- | --- |
| `server/traces/<session_id>.json` | Conversation archive, Living Memory, execution steps, and per-call usage |
| `server/benchmarks/<benchmark_id>.json` | Benchmark configuration, progress, answers, scores, errors, and trace IDs |
| Browser local storage: `glassbox.sessionId` | Selected session ID |

Generated trace/report JSON and local credentials are ignored by Git. Writes use
atomic file replacement. Session locks and the benchmark worker operate within
one backend process; multiple workers need shared transactional storage or
cross-process locking. The server is intended for local development and has no
authentication or access-control layer.

| Endpoint | Purpose |
| --- | --- |
| `POST /api/chat` | Execute a message in a conversation |
| `GET /api/traces` | List saved trace summaries |
| `GET /api/traces/{session_id}` | Inspect a saved conversation and execution |
| `POST /api/scenarios/clean` | Run the financial fixture demonstration |
| `POST /api/scenarios/failure` | Run the injected payload-recovery demonstration |
| `POST /api/scenarios/benchmark` | Start a background benchmark; returns 202, or 409 if one is active |
| `GET /api/benchmarks/latest` | Read the latest report; returns 404 if none exists |
| `GET /api/benchmarks/{benchmark_id}` | Read a specific report |

Benchmark trace sessions are read-only through the chat API. The historical
scrubber browses recorded state; checkpoint resumption and branching are future
work. [PROJECT_EXPLAINER.md](PROJECT_EXPLAINER.md) preserves historical hackathon
notes and contains descriptions superseded by the current implementation guides.
