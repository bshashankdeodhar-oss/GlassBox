"""
GlassBox Tracing and Telemetry Engine.
Logs and tracks every LLM call, tool call, step, token usage, latency, and cost.
Generates Failure Autopsies and provides complete deterministic replay traces.
"""

import os
from .persistence import replace_file
import json
import time
from copy import deepcopy
import tempfile
from threading import Lock, RLock
from typing import Dict, Any, List, Optional
from datetime import datetime, date, timezone
from decimal import Decimal
from .models import (
    SessionTrace,
    StepRecord,
    StepStatus,
    ToolCallRecord,
    FailureAutopsy,
    ContextBreakdown,
    LLMCallRecord,
)

# Model pricing table per 1M tokens (USD)
PRICING_TABLE = {
    "gemini-3.5-flash-lite": {"input_per_million": 0.30, "output_per_million": 2.50, "cached_per_million": 0.03},
    # Standard paid-tier list rates verified 2026-12-14. Not an invoice;
    # free tiers, promotions, taxes and other provider charges are excluded.
    "gemini-3.6-flash": {"input_per_million": 0.75, "output_per_million": 3.75, "cached_per_million": 0.075},
    "gemini-1.5-pro": {"input_per_million": 3.50, "output_per_million": 10.50},
    "gemini-1.5-flash": {"input_per_million": 0.075, "output_per_million": 0.30},
    "gpt-4o": {"input_per_million": 2.50, "output_per_million": 10.00},
}


def get_pricing(model_name: str, on_date=None):
    if model_name not in PRICING_TABLE:
        raise ValueError(f"No configured pricing for model {model_name}")
    pricing = dict(PRICING_TABLE[model_name])
    # Published end of introductory rates; persist computed costs on each call.
    if model_name == "gemini-3.6-flash" and (on_date or datetime.now(timezone.utc).date()) >= date(2027, 1, 1):
        pricing = {key: value * 2 for key, value in pricing.items()}
    return pricing


def estimate_tokens(text: str) -> int:
    """Character heuristic for display/fixtures, never a production budget gate."""
    if not text:
        return 0
    # Average ~3.8 characters per token for typical English text + code/JSON
    return max(1, int(len(text) / 3.8))


class Tracer:
    def __init__(self, trace_dir: str = "traces"):
        self.trace_dir = trace_dir
        os.makedirs(self.trace_dir, exist_ok=True)
        self.active_sessions: Dict[str, SessionTrace] = {}
        self._session_locks = {}
        self._locks_guard = Lock()

    def session_lock(self, session_id: str):
        """Serialize updates to a conversation within this server process."""
        with self._locks_guard:
            return self._session_locks.setdefault(session_id, RLock())

    def start_session(
        self,
        session_id: str,
        title: str,
        scenario: str = "custom",
        model_name: str = "gemini-1.5-pro",
    ) -> SessionTrace:
        """Initializes a new traceable session."""
        pricing = get_pricing(model_name)
        pricing_str = f"{model_name} (${pricing['input_per_million']:.2f}/1M in, ${pricing['output_per_million']:.2f}/1M out)"
        
        session = SessionTrace(
            session_id=session_id,
            title=title,
            scenario=scenario,
            model_name=model_name,
            pricing_model=pricing_str,
            steps=[],
            living_memory={},
        )
        self.active_sessions[session_id] = session
        self.save_trace(session)
        return session

    def calculate_cost(
        self, model_name: str, prompt_tokens: int, completion_tokens: int
    ) -> float:
        """Calculates exact cost in USD based on token counts."""
        pricing = get_pricing(model_name)
        cost_in = (prompt_tokens / 1_000_000.0) * pricing["input_per_million"]
        cost_out = (completion_tokens / 1_000_000.0) * pricing["output_per_million"]
        return round(cost_in + cost_out, 12)

    def record_step(
        self,
        session_id: str,
        step_type: str,
        title: str,
        description: str,
        status: StepStatus = StepStatus.SUCCESS,
        raw_prompt: Optional[str] = None,
        raw_response: Optional[str] = None,
        tool_calls: Optional[List[ToolCallRecord]] = None,
        context_breakdown: Optional[ContextBreakdown] = None,
        autopsy: Optional[FailureAutopsy] = None,
        latency_ms: float = 0.0,
        living_memory: Optional[Dict[str, Any]] = None,
        prompt_tokens_override: Optional[int] = None,
        completion_tokens_override: Optional[int] = None,
        llm_calls: Optional[List[LLMCallRecord]] = None,
    ) -> StepRecord:
        """Records an immutable step into the session trace."""
        session = self.active_sessions.get(session_id)
        if not session:
            session = self.start_session(session_id, title=title)

        step_number = len(session.steps) + 1
        step_id = f"{session_id}_step_{step_number}"

        prompt_tokens = prompt_tokens_override if prompt_tokens_override is not None else estimate_tokens(raw_prompt or "")
        completion_tokens = completion_tokens_override if completion_tokens_override is not None else estimate_tokens(raw_response or "")
        step_cost = self.calculate_cost(
            session.model_name, prompt_tokens, completion_tokens
        )
        input_cost = output_cost = None
        cost_basis = "legacy_estimate"
        if llm_calls is not None:
            prompt_tokens = sum(c.prompt_tokens for c in llm_calls)
            completion_tokens = sum(c.completion_tokens for c in llm_calls)
            for call in llm_calls:
                pricing = get_pricing(call.model)
                cached = min(call.cached_input_tokens, call.prompt_tokens)
                call.input_cost_usd = float((
                    Decimal(call.prompt_tokens-cached)*Decimal(str(pricing['input_per_million']))
                    + Decimal(cached)*Decimal(str(pricing.get('cached_per_million', pricing['input_per_million'])))
                ) / Decimal(1_000_000))
                call.output_cost_usd = float(Decimal(call.completion_tokens)*Decimal(str(pricing['output_per_million']))/Decimal(1_000_000))
            input_cost = round(sum(c.input_cost_usd for c in llm_calls), 12)
            output_cost = round(sum(c.output_cost_usd for c in llm_calls), 12)
            step_cost = round(input_cost + output_cost, 12)
            cost_basis = "list_price_estimate" if all(c.usage_source == "provider" for c in llm_calls) else "incomplete_or_estimated_usage"
        cumulative_cost = round(session.total_cost_usd + step_cost, 12)

        if context_breakdown is None:
            context_breakdown = ContextBreakdown(
                total_tokens=prompt_tokens,
                active_window_tokens=prompt_tokens,
            )

        if living_memory is not None:
            session.living_memory = deepcopy(living_memory)

        step = StepRecord(
            step_id=step_id,
            step_number=step_number,
            step_type=step_type,
            title=title,
            description=description,
            status=status,
            latency_ms=round(latency_ms, 2),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            step_cost_usd=step_cost,
            cumulative_cost_usd=cumulative_cost,
            raw_prompt=raw_prompt,
            raw_response=raw_response,
            tool_calls=tool_calls or [],
            context_breakdown=context_breakdown,
            autopsy=autopsy,
            living_memory_snapshot=deepcopy(session.living_memory),
            llm_calls=llm_calls or [], input_cost_usd=input_cost,
            output_cost_usd=output_cost, cost_basis=cost_basis,
        )

        session.steps.append(step)
        session.total_steps = len(session.steps)
        session.total_prompt_tokens += prompt_tokens
        session.total_completion_tokens += completion_tokens
        session.total_tokens += prompt_tokens + completion_tokens
        session.total_cost_usd = cumulative_cost
        session.total_latency_ms = round(session.total_latency_ms + latency_ms, 2)

        # Count each prepared model request once. Workflow summaries may reuse
        # context breakdowns, so those snapshots must never increment savings.
        if llm_calls:
            for call in llm_calls:
                saved = call.context_breakdown.pruned_tokens
                session.tokens_saved += saved
                rate = get_pricing(call.model)["input_per_million"]
                session.cost_saved_usd = round(session.cost_saved_usd + saved/1_000_000*rate, 12)

        self.save_trace(session)
        return step

    def create_failure_autopsy(
        self,
        failure_id: str,
        step_number: int,
        failure_type: str,
        root_cause: str,
        observed_impact: str,
        intercept_mechanism: str,
        remediation_applied: str,
        tokens_saved: int = 0,
        severity: str = "HIGH",
    ) -> FailureAutopsy:
        """Builds a comprehensive diagnostic autopsy for a pipeline failure."""
        return FailureAutopsy(
            failure_id=failure_id,
            step_number=step_number,
            failure_type=failure_type,
            severity=severity,
            root_cause=root_cause,
            observed_impact=observed_impact,
            intercept_mechanism=intercept_mechanism,
            remediation_applied=remediation_applied,
            tokens_saved=tokens_saved,
            healed=True,
        )

    def get_trace(self, session_id: str) -> Optional[SessionTrace]:
        """Retrieves trace from memory or persisted file."""
        if session_id in self.active_sessions:
            return self.active_sessions[session_id]
        file_path = os.path.join(self.trace_dir, f"{session_id}.json")
        if os.path.exists(file_path):
            with open(file_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                session = SessionTrace(**data)
                self.active_sessions[session_id] = session
                return session
        return None

    def list_traces(self) -> List[Dict[str, Any]]:
        """Returns metadata for all available sessions."""
        summaries = []
        # Check files
        for fname in os.listdir(self.trace_dir):
            if fname.endswith(".json"):
                fpath = os.path.join(self.trace_dir, fname)
                try:
                    with open(fpath, "r", encoding="utf-8") as f:
                        data = json.load(f)
                        summaries.append(
                            {
                                "session_id": data.get("session_id"),
                                "title": data.get("title"),
                                "scenario": data.get("scenario"),
                                "created_at": data.get("created_at"),
                                "total_steps": data.get("total_steps", 0),
                                "total_tokens": data.get("total_tokens", 0),
                                "total_cost_usd": data.get("total_cost_usd", 0.0),
                                "tokens_saved": data.get("tokens_saved", 0),
                            }
                        )
                except Exception:
                    continue
        return sorted(summaries, key=lambda x: x.get("created_at", ""), reverse=True)

    def save_trace(self, session: SessionTrace):
        """Persists session trace to JSON file."""
        file_path = os.path.join(self.trace_dir, f"{session.session_id}.json")
        # Replace the complete document so an interrupted write cannot truncate it.
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.trace_dir,
                                             suffix=".tmp", delete=False) as f:
                temp_path = f.name
                f.write(session.model_dump_json(indent=2))
            replace_file(temp_path, file_path)
        finally:
            if temp_path and os.path.exists(temp_path):
                os.remove(temp_path)


# Global Tracer singleton
global_tracer = Tracer(trace_dir=os.path.join(os.path.dirname(__file__), "..", "traces"))
