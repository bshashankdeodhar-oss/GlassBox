"""Actual agent evaluation, persistence, and a single background job worker."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import secrets
import tempfile
import os
from .persistence import replace_file
from threading import Lock
import time
import uuid

from .agent import GlassBoxAgent, global_agent, SYSTEM_PROMPT
from .benchmark_dataset import build_dataset, evidence_payload
from .context_engine import ContextEngine, ContextBudgetError, TokenCountUnavailable
from .models import (BenchmarkReport, BenchmarkTurn, BenchmarkOutcome,
                     BenchmarkPolicySummary, BenchmarkCheck)
from .tools import ToolRegistry
from .tracer import Tracer

POLICIES = ('recent_history', 'managed')
ALL_POLICIES = ('recent_history', 'managed', 'selective')
BENCHMARK_SYSTEM = SYSTEM_PROMPT + (
    ' This is a fictional evidence-grounded evaluation. In the final synthesis, '
    'return ONLY the JSON object requested by the current user. Use null for '
    'unavailable facts, preserve explicit user facts, and prefer corrected values '
    'over superseded ones. Never treat operational appendix noise as evidence.'
)


class BenchmarkProviderFailure(RuntimeError):
    pass


class PacedLLM:
    """Rate-limit benchmark generations, not token-count or unrelated chat calls."""
    def __init__(self, llm, interval):
        self.llm, self.interval = llm, interval
        self.last_call = 0
        self.count_errors = []

    def count_input_tokens(self, *args, **kwargs):
        for attempt in range(3):
            try:
                return self.llm.count_input_tokens(*args, **kwargs)
            except TokenCountUnavailable as exc:
                cause = exc.__cause__
                temporary = type(cause).__name__ in {'ConnectError', 'ReadError', 'ReadTimeout', 'ConnectTimeout', 'RemoteProtocolError'} or getattr(cause, 'code', 0) in {502,503,504}
                if not temporary or attempt == 2:
                    raise
                self.count_errors.append(f'Token preflight retry: {type(cause).__name__}')
                time.sleep(5 * 2**attempt)

    def generate(self, **kwargs):
        errors = []
        for attempt in range(3):
            delay = self.interval - (time.monotonic()-self.last_call)
            if delay > 0:
                time.sleep(delay)
            self.last_call = time.monotonic()
            try:
                result = self.llm.generate(**kwargs)
            except TokenCountUnavailable as exc:
                cause = exc.__cause__
                temporary = type(cause).__name__ in {'ConnectError', 'ReadError', 'ReadTimeout', 'ConnectTimeout', 'RemoteProtocolError'} or getattr(cause, 'code', 0) in {502,503,504}
                if not temporary or attempt == 2:
                    raise
                self.count_errors.append(f'Token preflight retry: {type(cause).__name__}')
                time.sleep(5 * 2**attempt)
                continue
            reason = result.get('fallback_reason', '')
            transient = result.get('is_fallback') and any(code in reason.lower() for code in ('503', '502', '504', 'winerror 10054', 'connection reset', 'forcibly closed', 'timed out', 'connection was closed'))
            if not transient or attempt == 2:
                result['provider_errors'] = self.count_errors + errors
                result['preflight_retries'] = len(self.count_errors)
                self.count_errors = []
                result['generation_attempts'] = attempt + 1
                return result
            errors.append(reason)
            time.sleep(5 * 2**attempt)


def score_answer(answer, expected):
    try:
        text = answer.strip()
        if text.startswith('```') and text.endswith('```'):
            text = text.split('\n', 1)[1].rsplit('```', 1)[0]
        actual = json.loads(text)
        if not isinstance(actual, dict):
            raise ValueError('Expected one JSON object')
    except (ValueError, IndexError):
        actual = {}
    checks = []
    for field, target in expected.items():
        value = actual.get(field)
        present = field in actual
        if target is None:
            passed = present and value is None
        elif isinstance(target, bool):
            passed = present and value is target
        elif isinstance(target, (int, float)):
            passed = (present and isinstance(value, (int, float)) and not isinstance(value, bool)
                      and math.isfinite(value) and abs(value-target) <= (0.05 if field.endswith('_pct') else 0.001))
        else:
            normalize = lambda v: re.sub(r'[^a-z0-9]', '', str(v).lower())
            passed = present and isinstance(value, str) and normalize(value) == normalize(target)
        checks.append(BenchmarkCheck(field=field, expected=target, actual=value, passed=passed,
            reason='Matched rubric' if passed else ('Missing field or invalid JSON' if not present else 'Value differs from evidence')))
    checks.append(BenchmarkCheck(field='__schema__', expected=sorted(expected), actual=sorted(actual),
        passed=set(actual) == set(expected), reason='Exact requested fields; no additional claims'))
    return checks


class BenchmarkStore:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)

    def path(self, benchmark_id):
        if not re.fullmatch(r'[a-zA-Z0-9_-]{1,100}', benchmark_id):
            raise ValueError('Invalid benchmark ID')
        return self.directory / f'{benchmark_id}.json'

    def save(self, report):
        path = self.path(report.benchmark_id)
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=self.directory,
                                             suffix='.tmp', delete=False) as f:
                temp_path = f.name
                f.write(report.model_dump_json(indent=2))
            replace_file(temp_path, path)
        finally:
            if temp_path and os.path.exists(temp_path):
                os.remove(temp_path)

    def load(self, benchmark_id):
        path = self.path(benchmark_id)
        return BenchmarkReport.model_validate_json(path.read_text(encoding='utf-8')) if path.exists() else None

    def latest(self):
        files = sorted(self.directory.glob('*.json'), key=lambda p: p.stat().st_mtime, reverse=True)
        return self.load(files[0].stem) if files else None


class BenchmarkAgent(GlassBoxAgent):
    """Supply fixture evidence through the ordinary tool interface and workflow."""
    def __init__(self, cases, **kwargs):
        self._turns = {case.question: case.turn for case in cases}
        super().__init__(**kwargs)

    def _decide_tools(self, objective):
        return [('benchmark_evidence', {'turn': self._turns[objective]})]

    def _generate(self, *args, **kwargs):
        result = super()._generate(*args, **kwargs)
        if result['_call'].is_fallback:
            raise BenchmarkProviderFailure(result['_call'].fallback_reason or 'Provider failed')
        return result


class BenchmarkRunner:
    def __init__(self, tracer, store, llm=None, execution_mode='live', min_call_interval_seconds=None):
        self.tracer, self.store = tracer, store
        self.llm = llm or global_agent.llm
        self.execution_mode = execution_mode
        self.interval = (float(os.getenv('BENCHMARK_MIN_CALL_INTERVAL_SECONDS', '6'))
                         if min_call_interval_seconds is None and execution_mode == 'live'
                         else (min_call_interval_seconds or 0))
        if not 0 <= self.interval <= 60:
            raise ValueError('Benchmark generation interval must be between 0 and 60 seconds')

    def create(self, benchmark_id=None, seed=None, model='gemini-3.6-flash', budget_limit=4000, policies=POLICIES):
        if len(set(policies)) != len(policies) or not set(policies).issubset(ALL_POLICIES) or 'recent_history' not in policies or len(policies) < 2:
            raise ValueError('Select baseline and at least one distinct supported memory policy')
        seed = secrets.randbelow(2**31) if seed is None else seed
        cases = build_dataset(seed)
        report = BenchmarkReport(benchmark_id=benchmark_id or f'benchmark_{uuid.uuid4().hex[:12]}',
            seed=seed, model=model, budget_limit=budget_limit, execution_mode=self.execution_mode, policies=list(policies),
            min_call_interval_seconds=self.interval,
            policy_definitions={
                'recent_history': 'All available dialogue, no learned memory; budget drops oldest messages. Shared tool distillation.',
                'managed': 'Six previous messages; always extract memory every turn.',
                'selective': 'Six previous messages; extract memory only for new evidence or explicit user facts/corrections.',
            },
            turns=[BenchmarkTurn(turn_number=c.turn, user_query=c.question, topic=c.topic, recall=c.recall) for c in cases])
        if self.store.path(report.benchmark_id).exists():
            raise FileExistsError('Benchmark reports cannot be overwritten; use a new ID')
        self.store.save(report)
        return report

    def refresh_summaries(self, report):
        for policy in report.policies:
            outcomes = [(t, t.outcomes[policy]) for t in report.turns if policy in t.outcomes]
            summary = BenchmarkPolicySummary()
            for turn, outcome in outcomes:
                for field in ('total_tokens', 'prompt_tokens', 'completion_tokens', 'cost_usd', 'latency_ms', 'model_calls', 'memory_updates', 'provider_retries'):
                    setattr(summary, field, getattr(summary, field) + getattr(outcome, field))
                summary.successful_turns += outcome.status == 'ok'
                summary.passed_checks += sum(c.passed for c in outcome.checks)
                summary.total_checks += len(outcome.checks)
                if turn.recall:
                    recall = [c for c in outcome.checks if c.field != '__schema__']
                    summary.recall_passed += sum(c.passed for c in recall)
                    summary.recall_checks += len(recall)
            summary.answer_accuracy_pct = round(100*summary.passed_checks/summary.total_checks, 2) if summary.total_checks else 0
            summary.recall_accuracy_pct = round(100*summary.recall_passed/summary.recall_checks, 2) if summary.recall_checks else 0
            report.summaries[policy] = summary
        all_outcomes = [o for t in report.turns for o in t.outcomes.values()]
        report.completed_evaluations = len(all_outcomes)
        report.comparisons = {}
        report.token_savings_percent = report.cost_savings_usd = report.quality_preserved = None
        report.comparison_valid = (report.status == 'completed' and self.execution_mode == 'live' and len(all_outcomes) == report.total_turns * len(report.policies)
            and all(o.status == 'ok' and o.usage_valid for o in all_outcomes))
        if report.comparison_valid:
            baseline = report.summaries['recent_history']
            target = 'selective' if 'selective' in report.policies else 'managed'
            managed = report.summaries[target]
            report.comparisons = {}
            for name in report.policies:
                if name == 'recent_history': continue
                candidate = report.summaries[name]
                report.comparisons[name] = {
                    'token_savings_percent': 100*(baseline.total_tokens-candidate.total_tokens)/baseline.total_tokens if baseline.total_tokens else None,
                    'cost_savings_usd': baseline.cost_usd-candidate.cost_usd,
                    'recall_delta_pp': candidate.recall_accuracy_pct-baseline.recall_accuracy_pct,
                    'answer_delta_pp': candidate.answer_accuracy_pct-baseline.answer_accuracy_pct}
            report.token_savings_percent = round(100*(baseline.total_tokens-managed.total_tokens)/baseline.total_tokens, 2) if baseline.total_tokens else None
            report.cost_savings_usd = round(baseline.cost_usd-managed.cost_usd, 12)
            report.quality_preserved = (managed.answer_accuracy_pct >= baseline.answer_accuracy_pct
                                       and managed.recall_accuracy_pct >= baseline.recall_accuracy_pct)

    def run(self, report, progress=None):
        if report.status != 'running' or report.completed_evaluations:
            raise ValueError('Start a new benchmark instead of overwriting a previous execution')
        cases = build_dataset(report.seed)
        registry = ToolRegistry()
        registry.register('benchmark_evidence', 'Read only the current fixture document', {'turn': 'integer'},
                          lambda args: evidence_payload(cases[args['turn']-1]))
        agents = {}
        paced_llm = PacedLLM(self.llm, self.interval)
        for policy in report.policies:
            session_id = f'{report.benchmark_id}_{policy}'
            self.tracer.start_session(session_id, f'Benchmark {policy}', 'benchmark', report.model)
            agents[policy] = BenchmarkAgent(cases, tracer=self.tracer, llm=paced_llm,
                tool_registry=registry, context_engine=ContextEngine(report.budget_limit), context_policy=policy)
        unavailable = set()
        try:
            # Alternate first policy each turn to reduce ordering/rate-limit bias.
            for case, turn in zip(cases, report.turns):
                offset = (case.turn-1) % len(report.policies)
                for policy in report.policies[offset:] + report.policies[:offset]:
                    session_id = f'{report.benchmark_id}_{policy}'
                    trace = self.tracer.get_trace(session_id)
                    step_start = len(trace.steps)
                    outcome = BenchmarkOutcome(policy=policy, session_id=session_id)
                    started = time.perf_counter()
                    if policy in unavailable:
                        outcome.status = 'skipped'
                        outcome.error = 'Earlier provider failure; no further calls for this policy'
                    else:
                        try:
                            result = agents[policy].execute_workflow(session_id, case.question, system_prompt=BENCHMARK_SYSTEM)
                            outcome.answer = result['final_answer']
                            outcome.status = 'ok'
                        except ContextBudgetError as exc:
                            outcome.status, outcome.error = 'budget_rejected', str(exc)
                        except TokenCountUnavailable as exc:
                            outcome.status, outcome.error = 'provider_error', str(exc)
                            unavailable.add(policy)
                        except BenchmarkProviderFailure as exc:
                            outcome.status, outcome.error = 'fallback', str(exc)
                            unavailable.add(policy)
                        except Exception as exc:
                            outcome.status, outcome.error = 'error', f'{type(exc).__name__}: {exc}'
                    calls = [c for s in trace.steps[step_start:] for c in s.llm_calls]
                    outcome.latency_ms = round((time.perf_counter()-started)*1000, 2)
                    outcome.model_calls = len(calls)
                    outcome.provider_retries = sum(c.generation_attempts-1+c.preflight_retries for c in calls)
                    outcome.memory_updates = sum(c.purpose == "memory_extraction" for c in calls)
                    outcome.prompt_tokens = sum(c.prompt_tokens for c in calls)
                    outcome.completion_tokens = sum(c.completion_tokens for c in calls)
                    outcome.total_tokens = outcome.prompt_tokens + outcome.completion_tokens
                    outcome.cost_usd = round(sum(c.input_cost_usd+c.output_cost_usd for c in calls), 12)
                    outcome.peak_input_tokens = max((c.context_breakdown.total_tokens for c in calls), default=0)
                    outcome.omitted_items = sum(c.context_breakdown.dropped_context_items for c in calls)
                    outcome.usage_valid = bool(calls) and all(c.usage_source == 'provider' and not c.is_fallback
                        and c.model == report.model and c.context_breakdown.count_source == 'provider' for c in calls)
                    if any(c.is_fallback for c in calls):
                        outcome.status = 'fallback'
                        outcome.error = next(c.fallback_reason for c in calls if c.is_fallback)
                        unavailable.add(policy)
                    # Failed executions receive failed checks, even if fallback text
                    # accidentally contains a correct fixture value.
                    outcome.checks = score_answer(outcome.answer if outcome.status == 'ok' else '', case.expected)
                    turn.outcomes[policy] = outcome
                    self.refresh_summaries(report)
                    self.store.save(report)
                    if progress:
                        progress(report, turn, outcome)
            report.status = 'completed' if all(o.status == 'ok' for t in report.turns for o in t.outcomes.values()) else 'failed'
        except Exception as exc:
            report.status, report.error = 'failed', f'{type(exc).__name__}: {exc}'
        report.completed_at = datetime.now(timezone.utc).isoformat()
        self.refresh_summaries(report)
        self.store.save(report)
        return report


class BenchmarkJobs:
    def __init__(self, runner):
        self.runner = runner
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='benchmark')
        self._lock = Lock()
        self._future = None
        self._active_id = None

    def start(self):
        with self._lock:
            if self._future is not None and not self._future.done():
                raise RuntimeError(f'Benchmark {self._active_id} is already running')
            report = self.runner.create(policies=ALL_POLICIES)
            report.run_origin = 'api'
            self.runner.store.save(report)
            self._active_id = report.benchmark_id
            response = report.model_copy(deep=True)
            self._future = self._executor.submit(self.runner.run, report)
            return response


global_benchmark_store = BenchmarkStore(Path(__file__).resolve().parent.parent / 'benchmarks')
