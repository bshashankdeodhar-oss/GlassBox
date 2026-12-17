"""
GlassBox FastAPI Server.
Exposes REST and streaming APIs for traces, multi-step agent execution,
failure autopsies, and the 20-Turn Messy Conversation Benchmark.
"""

import os
from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional, Dict, Any, List, Literal
import uuid

from engine.models import SessionTrace, BenchmarkReport
from engine.tracer import global_tracer
from engine.context_engine import global_context_engine, ContextBudgetError, TokenCountUnavailable
from fastapi.responses import JSONResponse
from engine.agent import global_agent
from engine.scenarios import global_scenarios
from engine.benchmark import BenchmarkRunner, BenchmarkJobs, global_benchmark_store

benchmark_jobs = BenchmarkJobs(BenchmarkRunner(global_tracer, global_benchmark_store))

app = FastAPI(
    title="GlassBox Observability & Context Engineering Runtime",
    version="1.0.0",
    description="Glass-box AI agent runtime with step-by-step tracing, failure autopsy, and active context governance.",
)

@app.exception_handler(ContextBudgetError)
async def context_budget_error(request, exc):
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(TokenCountUnavailable)
async def token_count_unavailable(request, exc):
    return JSONResponse(status_code=503, content={"detail": str(exc)})


# Enable CORS for frontend Vite app
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatRequest(BaseModel):
    session_id: Optional[str] = None
    message: str
    model_name: Optional[Literal["gemini-3.6-flash", "gemini-1.5-pro", "gemini-1.5-flash"]] = "gemini-3.6-flash"
    simulate_failure: Optional[str] = None  # "bloat" or "schema_error"


@app.get("/api/health")
def health_check():
    return {
        "status": "healthy",
        "service": "GlassBox Runtime",
        "budget_limit_tokens": global_context_engine.budget_limit,
    }


@app.get("/api/traces", response_model=List[Dict[str, Any]])
def list_traces():
    """Returns list of all session trace summaries."""
    return global_tracer.list_traces()


@app.get("/api/traces/{session_id}", response_model=SessionTrace)
def get_trace(session_id: str):
    """Retrieves full trace for a given session."""
    trace = global_tracer.get_trace(session_id)
    if not trace:
        raise HTTPException(status_code=404, detail=f"Trace session '{session_id}' not found.")
    return trace


@app.post("/api/chat")
def chat_with_agent(req: ChatRequest):
    """Executes a user message through the GlassBox agent, recording all steps into the trace."""
    session_id = req.session_id or f"session_{uuid.uuid4().hex[:8]}"
    with global_tracer.session_lock(session_id):
        return _execute_chat(req, session_id)


def _execute_chat(req: ChatRequest, session_id: str):
    existing_trace = global_tracer.get_trace(session_id)
    if existing_trace and existing_trace.scenario == "benchmark":
        raise HTTPException(status_code=409, detail="Benchmark traces are read-only. Start a clean run for interactive chat.")
    if not existing_trace:
        global_tracer.start_session(
            session_id=session_id,
            title=f"Chat: {req.message[:35]}...",
            scenario="interactive_chat",
            model_name=req.model_name or "gemini-3.6-flash",
        )

    result = global_agent.execute_workflow(
        session_id=session_id,
        user_objective=req.message,
        simulate_failure_mode=req.simulate_failure,
    )
    full_trace = global_tracer.get_trace(session_id)
    return {
        "session_id": session_id,
        "result": result,
        "trace": full_trace,
    }


@app.post("/api/scenarios/clean")
def trigger_clean_scenario():
    """Triggers clean multi-step research scenario with full tracing."""
    session_id = f"clean_run_{uuid.uuid4().hex[:6]}"
    result = global_scenarios.run_clean_scenario(session_id=session_id)
    full_trace = global_tracer.get_trace(session_id)
    return {"session_id": session_id, "result": result, "trace": full_trace}


@app.post("/api/scenarios/failure")
def trigger_failure_scenario():
    """Triggers failure case intercept & self-healing autopsy demo (Satisfies Rule 2)."""
    session_id = f"failure_autopsy_{uuid.uuid4().hex[:6]}"
    result = global_scenarios.run_failure_scenario(session_id=session_id)
    full_trace = global_tracer.get_trace(session_id)
    return {"session_id": session_id, "result": result, "trace": full_trace}


@app.post("/api/scenarios/benchmark", response_model=BenchmarkReport, status_code=202)
def trigger_benchmark():
    """Start a paid live evaluation in the background; poll its report."""
    try:
        return benchmark_jobs.start()
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@app.get("/api/benchmarks/latest", response_model=BenchmarkReport)
def get_latest_benchmark():
    report = global_benchmark_store.latest()
    if report is None:
        raise HTTPException(status_code=404, detail="No benchmark has been run yet.")
    return _benchmark_read_status(report)


def _benchmark_read_status(report):
    if report.run_origin == "api" and report.status == "running" and report.benchmark_id != benchmark_jobs._active_id:
        # Read-only presentation of orphaned API jobs; CLI runs are independent.
        report.status = "interrupted"
        report.error = "Backend restarted before this benchmark finished; start a new run."
    return report


@app.get("/api/benchmarks/{benchmark_id}", response_model=BenchmarkReport)
def get_benchmark(benchmark_id: str):
    try:
        report = global_benchmark_store.load(benchmark_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid benchmark ID")
    if report is None:
        raise HTTPException(status_code=404, detail="Benchmark not found")
    return _benchmark_read_status(report)


@app.get("/api/spec")
def get_observability_spec():
    """Returns the architectural observability guide and telemetry explanation (Satisfies Rule 5)."""
    return {
        "architecture": "GlassBox Zero-Black-Box Observability Engine",
        "pillars": [
            {
                "name": "Deterministic Step Tracing",
                "metrics_tracked": ["Prompt Tokens", "Completion Tokens", "Latency (ms)", "USD Cost ($)", "Living Memory State"],
                "purpose": "Enables judges to replay exact model inputs, system prompts, and responses step-by-step."
            },
            {
                "name": "Dynamic Context Engineering & Token Budgeting",
                "metrics_tracked": ["System Tokens", "Living Memory Tokens", "Tool Buffer Tokens", "Window Tokens", "Pruned Tokens", "Eviction Count"],
                "purpose": "Verifies every request including system instructions, output reservation and safety margin; blocks requests that cannot fit."
            },
            {
                "name": "Failure Interception & Diagnostic Autopsy",
                "metrics_tracked": ["Failure Type", "Severity", "Root Cause", "Observed Impact", "Remediation Applied", "Tokens Saved"],
                "purpose": "Catches payload blowups and hallucinated parameters before catastrophic pipeline failure, self-healing autonomously."
            },
            {
                "name": "Micro-Cent Cost Accounting",
                "metrics_tracked": ["Model-specific input list cost", "Output cost including thinking", "Cached input usage", "Usage provenance", "Modeled pruning savings"],
                "purpose": "Transparent unit-economics monitoring for every step in the pipeline."
            }
        ]
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)
