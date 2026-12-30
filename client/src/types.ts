export type StepStatus = 'SUCCESS' | 'WARNING' | 'FAILED' | 'HEALED';

export interface LocalAudit {
  report: {
    summary: {
      model_calls: number; token_subtotal: number; token_records_complete: boolean;
      recorded_cost_subtotal_usd: number; cost_records_complete: boolean;
      memory_extraction_calls: number;
    };
    findings: { code: string; reference: string; detail: string }[];
    limitations: string[];
  };
  markdown: string;
}

export interface ContextBreakdown {
  reserved_output_tokens?: number;
  safety_margin_tokens?: number;
  count_source?: string;
  dropped_context_items?: number;
  system_tokens: number;
  memory_tokens: number;
  tool_buffer_tokens: number;
  active_window_tokens: number;
  total_tokens: number;
  budget_limit: number;
  pruned_tokens: number;
  evicted_tool_payload_tokens: number;
  utilization_pct: number;
}

export interface ToolCallRecord {
  tool_name: string;
  tool_args: Record<string, any>;
  raw_output: any;
  distilled_output?: string;
  raw_tokens: number;
  distilled_tokens: number;
  latency_ms: number;
  status: string;
  error_message?: string;
}

export interface FailureAutopsy {
  failure_id: string;
  step_number: number;
  failure_type: string;
  severity: string;
  root_cause: string;
  observed_impact: string;
  intercept_mechanism: string;
  remediation_applied: string;
  tokens_saved: number;
  healed: boolean;
  timestamp: string;
}

export interface StepRecord {
  memory_update_decision?: {requested: boolean; applied: boolean; reason: string};
  input_cost_usd?: number;
  output_cost_usd?: number;
  cost_basis?: string;
  llm_calls?: {
    generation_attempts?: number; provider_errors?: string[];
    purpose: string; model: string; raw_prompt: string;
    system_instruction?: string; raw_response: string;
    prompt_tokens: number; completion_tokens: number; thinking_tokens: number;
    cached_input_tokens: number; usage_source: string; is_fallback: boolean;
    fallback_reason?: string;
  }[];
  step_id: string;
  step_number: number;
  step_type: string;
  title: string;
  description: string;
  status: StepStatus;
  latency_ms: number;
  prompt_tokens: number;
  completion_tokens: number;
  step_cost_usd: number;
  cumulative_cost_usd: number;
  raw_prompt?: string;
  raw_response?: string;
  tool_calls: ToolCallRecord[];
  context_breakdown: ContextBreakdown;
  autopsy?: FailureAutopsy;
  living_memory_snapshot: Record<string, any>;
}

export interface SessionTrace {
  session_id: string;
  title: string;
  scenario: string;
  created_at: string;
  model_name: string;
  pricing_model: string;
  total_steps: number;
  total_tokens: number;
  total_prompt_tokens: number;
  total_completion_tokens: number;
  total_cost_usd: number;
  total_latency_ms: number;
  tokens_saved: number;
  cost_saved_usd: number;
  drift_score: number;
  steps: StepRecord[];
  living_memory: Record<string, any>;
  conversation_turns?: { role: 'user' | 'assistant'; content: string }[];
}

export interface BenchmarkCheck {
  field: string; expected: any; actual: any; passed: boolean; reason: string;
}
export interface BenchmarkOutcome {
  policy: string; session_id: string; answer: string; status: string;
  error?: string; usage_valid: boolean; prompt_tokens: number;
  completion_tokens: number; total_tokens: number; cost_usd: number;
  latency_ms: number; model_calls: number; peak_input_tokens: number;
  omitted_items: number; checks: BenchmarkCheck[];
}
export interface BenchmarkTurn {
  turn_number: number; user_query: string; topic: string; recall: boolean;
  outcomes: Record<string, BenchmarkOutcome>;
}
export interface BenchmarkPolicySummary {
  memory_updates: number;
  provider_retries?: number;
  total_tokens: number; prompt_tokens: number; completion_tokens: number;
  cost_usd: number; latency_ms: number; model_calls: number;
  successful_turns: number; passed_checks: number; total_checks: number;
  recall_passed: number; recall_checks: number;
  answer_accuracy_pct: number; recall_accuracy_pct: number;
}
export interface BenchmarkReport {
  policies?: string[];
  comparisons?: Record<string, {token_savings_percent: number; cost_savings_usd: number; recall_delta_pp: number; answer_delta_pp: number}>;
  benchmark_id: string; title: string; dataset_version: string; seed: number;
  model: string; budget_limit: number; execution_mode: string; status: string;
  min_call_interval_seconds: number; policy_definitions: Record<string, string>;
  created_at: string; completed_at?: string; total_turns: number;
  completed_evaluations: number; comparison_valid: boolean;
  token_savings_percent?: number; cost_savings_usd?: number;
  quality_preserved?: boolean; error?: string;
  summaries: Record<string, BenchmarkPolicySummary>; turns: BenchmarkTurn[];
}
