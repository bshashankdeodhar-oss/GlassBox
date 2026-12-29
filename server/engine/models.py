"""
Data models and schemas for GlassBox Observability and Context Engineering.
"""

from enum import Enum
from typing import List, Dict, Any, Optional
from pydantic import BaseModel, Field
from datetime import datetime, timezone


class StepStatus(str, Enum):
    SUCCESS = "SUCCESS"
    WARNING = "WARNING"
    FAILED = "FAILED"
    HEALED = "HEALED"


class EventType(str, Enum):
    LLM_CALL = "llm_call"
    TOOL_CALL = "tool_call"
    CONTEXT_PRUNE = "context_prune"
    CONTEXT_EVICT = "context_evict"
    FAILURE_INTERCEPT = "failure_intercept"
    SELF_HEAL = "self_heal"
    STATE_UPDATE = "state_update"


class ContextBreakdown(BaseModel):
    reserved_output_tokens: int = 0
    safety_margin_tokens: int = 32
    count_source: str = "estimated"
    dropped_context_items: int = 0
    system_tokens: int = 0
    memory_tokens: int = 0
    tool_buffer_tokens: int = 0
    active_window_tokens: int = 0
    total_tokens: int = 0
    budget_limit: int = 4000
    pruned_tokens: int = 0
    evicted_tool_payload_tokens: int = 0
    utilization_pct: float = 0.0


class ToolCallRecord(BaseModel):
    tool_name: str
    tool_args: Dict[str, Any] = Field(default_factory=dict)
    raw_output: Any = None
    distilled_output: Optional[str] = None
    raw_tokens: int = 0
    distilled_tokens: int = 0
    latency_ms: float = 0.0
    status: str = "OK"  # OK, ERROR, INTERCEPTED
    error_message: Optional[str] = None


class FailureAutopsy(BaseModel):
    failure_id: str
    step_number: int
    failure_type: str  # e.g., "PAYLOAD_BLOAT_OVERFLOW", "HALLUCINATED_TOOL_PARAM", "DRIFT_POISONING"
    severity: str = "HIGH"
    root_cause: str
    observed_impact: str
    intercept_mechanism: str
    remediation_applied: str
    tokens_saved: int = 0
    healed: bool = True
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class LLMCallRecord(BaseModel):
    provider_errors: List[str] = Field(default_factory=list)
    generation_attempts: int = 1
    preflight_retries: int = 0
    purpose: str
    model: str
    raw_prompt: str
    system_instruction: Optional[str] = None
    raw_response: str
    prompt_tokens: int = 0
    completion_tokens: int = 0  # Visible output plus thinking tokens.
    thinking_tokens: int = 0
    cached_input_tokens: int = 0
    usage_source: str = "provider"
    is_fallback: bool = False
    fallback_reason: Optional[str] = None
    latency_ms: float = 0.0
    input_cost_usd: float = 0.0
    output_cost_usd: float = 0.0
    context_breakdown: ContextBreakdown = Field(default_factory=ContextBreakdown)


class StepRecord(BaseModel):
    memory_update_decision: Optional[Dict[str, Any]] = None
    llm_calls: List[LLMCallRecord] = Field(default_factory=list)
    input_cost_usd: Optional[float] = None
    output_cost_usd: Optional[float] = None
    cost_basis: str = "legacy_estimate"
    step_id: str
    step_number: int
    step_type: str  # PLAN, TOOL_EXECUTION, CONTEXT_MAINTENANCE, REASONING_SYNTHESIS, FAILURE_RECOVERY
    title: str
    description: str
    status: StepStatus = StepStatus.SUCCESS
    latency_ms: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    step_cost_usd: float = 0.0
    cumulative_cost_usd: float = 0.0
    raw_prompt: Optional[str] = None
    raw_response: Optional[str] = None
    tool_calls: List[ToolCallRecord] = Field(default_factory=list)
    context_breakdown: ContextBreakdown = Field(default_factory=ContextBreakdown)
    autopsy: Optional[FailureAutopsy] = None
    living_memory_snapshot: Dict[str, Any] = Field(default_factory=dict)


class ConversationMessage(BaseModel):
    role: str
    content: str


class SessionTrace(BaseModel):
    session_id: str
    title: str
    scenario: str
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    model_name: str = "gemini-1.5-pro"
    pricing_model: str = "gemini-1.5-pro ($3.50/1M in, $10.50/1M out)"
    total_steps: int = 0
    total_tokens: int = 0
    total_prompt_tokens: int = 0
    total_completion_tokens: int = 0
    total_cost_usd: float = 0.0
    total_latency_ms: float = 0.0
    tokens_saved: int = 0
    cost_saved_usd: float = 0.0
    drift_score: float = 0.0  # 0.0 (perfect alignment) to 1.0 (severe drift)
    steps: List[StepRecord] = Field(default_factory=list)
    living_memory: Dict[str, Any] = Field(default_factory=dict)
    # Full completed exchanges; prompt compaction must not erase this archive.
    conversation_turns: List[ConversationMessage] = Field(default_factory=list)
    memory_update_state: Dict[str, Any] = Field(default_factory=dict)


class BenchmarkCheck(BaseModel):
    field: str
    expected: Any = None
    actual: Any = None
    passed: bool
    reason: str


class BenchmarkOutcome(BaseModel):
    provider_retries: int = 0
    memory_updates: int = 0
    policy: str
    session_id: str
    answer: str = ""
    status: str = "pending"
    error: Optional[str] = None
    usage_valid: bool = False
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: float = 0.0
    model_calls: int = 0
    peak_input_tokens: int = 0
    omitted_items: int = 0
    checks: List[BenchmarkCheck] = Field(default_factory=list)


class BenchmarkTurn(BaseModel):
    turn_number: int
    user_query: str
    topic: str
    recall: bool = False
    outcomes: Dict[str, BenchmarkOutcome] = Field(default_factory=dict)


class BenchmarkPolicySummary(BaseModel):
    provider_retries: int = 0
    memory_updates: int = 0
    total_tokens: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: float = 0.0
    model_calls: int = 0
    successful_turns: int = 0
    passed_checks: int = 0
    total_checks: int = 0
    recall_passed: int = 0
    recall_checks: int = 0
    answer_accuracy_pct: float = 0.0
    recall_accuracy_pct: float = 0.0


class BenchmarkReport(BaseModel):
    policies: List[str] = Field(default_factory=lambda: ["recent_history", "managed"])
    comparisons: Dict[str, Any] = Field(default_factory=dict)
    run_origin: str = "cli"
    min_call_interval_seconds: float = 0
    policy_definitions: Dict[str, str] = Field(default_factory=dict)
    benchmark_id: str
    title: str = "20-turn agent evaluation"
    dataset_version: str = "asterworks-v1"
    seed: int
    model: str
    budget_limit: int = 4000
    execution_mode: str = "live"
    status: str = "running"
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    completed_at: Optional[str] = None
    total_turns: int = 20
    completed_evaluations: int = 0
    comparison_valid: bool = False
    token_savings_percent: Optional[float] = None
    cost_savings_usd: Optional[float] = None
    quality_preserved: Optional[bool] = None
    error: Optional[str] = None
    summaries: Dict[str, BenchmarkPolicySummary] = Field(default_factory=dict)
    turns: List[BenchmarkTurn] = Field(default_factory=list)
