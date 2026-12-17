"""Exercise the real benchmark workflow with a transparent offline model double."""

import ast
import json
import math
import re
from threading import Event

import pytest

from engine.benchmark import (BenchmarkRunner, BenchmarkStore, BenchmarkJobs, score_answer, POLICIES)
from engine.benchmark_dataset import build_dataset, evidence_payload
from engine.context_engine import TokenCountUnavailable
from engine.models import BenchmarkOutcome
from engine.tracer import Tracer


class EvidenceLLM:
    """Answers only from submitted memory, dialogue and tool text; no rubric access."""
    def __init__(self):
        self.calls = []
        self.fail_count = False
        self.fallback = False
        self.estimated = False

    def count_input_tokens(self, prompt, system_instruction=None, model=None):
        if self.fail_count:
            raise TokenCountUnavailable('offline provider')
        return math.ceil(len((prompt+(system_instruction or '')).encode())/4)

    def generate(self, prompt, system_instruction=None, model=None, **kwargs):
        self.calls.append(prompt)
        facts = {}
        for key, value in re.findall(r'=== LIVING MEMORY ===\n([^:\n]+): ([^\n]+)', prompt):
            try:
                facts[key] = ast.literal_eval(value)
            except (ValueError, SyntaxError):
                facts[key] = value
        decoder = json.JSONDecoder()
        for match in re.finditer(r'ASSISTANT: (\{[^\n]+)', prompt):
            try:
                facts.update(decoder.raw_decode(match.group(1))[0])
            except ValueError:
                pass
        # Current tool evidence has precedence over historical answers.
        for match in re.finditer(r'\[benchmark_evidence\]: (\{[^\n]+)', prompt):
            try:
                try:
                    data = decoder.raw_decode(match.group(1))[0]
                except ValueError:
                    data = ast.literal_eval(match.group(1))
                facts.update(data.get('facts', data))
            except (ValueError, SyntaxError):
                pass
        codes = re.findall(r'MICA-\d+', prompt)
        if codes:
            facts['review_code'] = codes[-1]
        if 'Distill this tool output' in prompt:
            match = re.search(r'"facts": (\{.*?\}), "appendix"', prompt)
            text = match.group(1) if match else '{}'
        elif 'extract 3-5' in prompt:
            text = json.dumps(facts)
        elif '=== RECENT CONVERSATION ===' in prompt:
            fields = prompt.rsplit('these fields: ', 1)[1].split('.', 1)[0].split(', ')
            if facts.get('revenue_million') and facts.get('fcf_million'):
                facts['fcf_margin_pct'] = float(facts['fcf_million'])/float(facts['revenue_million'])*100
            if facts.get('cash_million') and facts.get('debt_million'):
                facts['net_cash_million'] = float(facts['cash_million'])-float(facts['debt_million'])
            text = json.dumps({key: facts.get(key) for key in fields})
        else:
            text = 'Inspect current evidence, retain facts, and answer the requested fields.'
        return {'text': text, 'prompt_tokens': self.count_input_tokens(prompt, system_instruction),
                'completion_tokens': math.ceil(len(text)/4)+2, 'thinking_tokens': 2,
                'usage_source': 'estimated' if self.estimated else 'provider',
                'is_fallback': self.fallback, 'model': model}


def make_runner(tmp_path, llm=None, mode='fixture'):
    return BenchmarkRunner(Tracer(str(tmp_path/'traces')), BenchmarkStore(tmp_path/'reports'),
                           llm=llm or EvidenceLLM(), execution_mode=mode, min_call_interval_seconds=0)


def test_twenty_turns_execute_actual_agent_and_persist_every_result(tmp_path):
    runner = make_runner(tmp_path)
    report = runner.run(runner.create(seed=42))
    assert report.status == 'completed'
    assert report.completed_evaluations == 40
    assert len(report.turns) == 20
    assert not report.comparison_valid  # Offline doubles are not live evidence.
    assert report.token_savings_percent is None
    assert len(runner.llm.calls) == 140  # 3 calls/turn baseline; 4 calls/turn managed.
    for policy in POLICIES:
        trace = runner.tracer.get_trace(f'{report.benchmark_id}_{policy}')
        summary = report.summaries[policy]
        assert len(trace.conversation_turns) == 40
        assert summary.total_tokens == trace.total_tokens
        assert summary.cost_usd == pytest.approx(trace.total_cost_usd)
        assert summary.model_calls == (80 if policy == 'managed' else 60)
        calls = [c for s in trace.steps for c in s.llm_calls]
        assert all(c.context_breakdown.total_tokens+c.context_breakdown.reserved_output_tokens+32 <= 4000 for c in calls)
        assert sum(c.purpose == 'memory_extraction' for c in calls) == (20 if policy == 'managed' else 0)
    restored = BenchmarkStore(tmp_path/'reports').load(report.benchmark_id)
    assert restored == report
    assert report.summaries['managed'].recall_accuracy_pct == 100
    assert report.summaries['managed'].answer_accuracy_pct == 100


def test_dataset_is_repeatable_varied_and_recall_cannot_refetch_answers():
    cases = build_dataset(42)
    assert cases == build_dataset(42)
    assert cases[0].expected != build_dataset(43)[0].expected
    assert cases[1].question != build_dataset(43)[1].question
    for case in cases:
        if case.recall:
            assert not evidence_payload(case)['facts']
    assert cases[11].expected['smb_churn_pct'] == 8.4
    assert cases[17].expected['smb_churn_pct'] == 8.4
    assert cases[18].expected['review_code'] not in cases[18].question
    assert cases[18].expected['review_code'] not in json.dumps(evidence_payload(cases[18]))


@pytest.mark.parametrize('answer,expected,passed', [
    ('{"margin_pct":17.14}', {'margin_pct':17.142857}, True),
    ('{"margin_pct":18}', {'margin_pct':17.142857}, False),
    ('{"amount":null}', {'amount':None}, True),
    ('{}', {'amount':None}, False),
    ('{"amount":5}', {'amount':None}, False),
    ('{"amount":true}', {'amount':1}, False),
    ('{"amount":1,"invented":12}', {'amount':1}, False),
    ('not JSON', {'amount':1}, False),
    ('{"amount":NaN}', {'amount':1}, False),
    ('{"region":"emea"}', {'region':'EMEA'}, True),
])
def test_rubric_rejects_wrong_missing_unsupported_and_malformed_answers(answer, expected, passed):
    assert all(c.passed for c in score_answer(answer, expected)) == passed


@pytest.mark.parametrize('failure', ['count', 'fallback', 'estimated'])
def test_provider_problems_cannot_claim_savings_or_recall_success(tmp_path, failure):
    llm = EvidenceLLM()
    llm.fail_count = failure == 'count'
    llm.fallback = failure == 'fallback'
    llm.estimated = failure == 'estimated'
    runner = make_runner(tmp_path, llm, mode='live')
    report = runner.run(runner.create(seed=1))
    assert not report.comparison_valid
    assert report.token_savings_percent is None
    assert report.cost_savings_usd is None
    if failure != 'estimated':
        assert report.status == 'failed'
        assert report.summaries['managed'].recall_accuracy_pct == 0
        assert report.turns[-1].outcomes['managed'].status == 'skipped'


def test_comparison_keeps_negative_savings_and_quality_regression(tmp_path):
    runner = make_runner(tmp_path, mode='live')
    report = runner.create(seed=3)
    for case, turn in zip(build_dataset(3), report.turns):
        for policy in POLICIES:
            answer = json.dumps(case.expected) if policy == 'recent_history' else '{}'
            turn.outcomes[policy] = BenchmarkOutcome(policy=policy, session_id=policy,
                status='ok', usage_valid=True, total_tokens=10 if policy == 'recent_history' else 20,
                cost_usd=0.1 if policy == 'recent_history' else 0.2,
                checks=score_answer(answer, case.expected))
    report.status = 'completed'
    runner.refresh_summaries(report)
    assert report.comparison_valid
    assert report.token_savings_percent == -100
    assert report.cost_savings_usd == -2
    assert report.quality_preserved is False


def test_latest_is_read_only_and_store_validates_paths(tmp_path):
    runner = make_runner(tmp_path)
    assert runner.store.latest() is None
    assert runner.llm.calls == []
    with pytest.raises(ValueError):
        runner.store.load('../outside')


def test_api_reads_do_not_start_a_run_and_orphaned_jobs_are_reported(monkeypatch, tmp_path):
    import main
    from fastapi import HTTPException
    runner = make_runner(tmp_path)
    monkeypatch.setattr(main, 'global_benchmark_store', runner.store)
    with pytest.raises(HTTPException) as exc:
        main.get_latest_benchmark()
    assert exc.value.status_code == 404
    assert not runner.llm.calls
    report = runner.create(seed=42)
    report.run_origin = 'api'
    runner.store.save(report)
    assert main.get_benchmark(report.benchmark_id).status == 'interrupted'
    assert main.get_latest_benchmark().status == 'interrupted'
    assert runner.store.load(report.benchmark_id).status == 'running'  # Reads never write.
    report.run_origin = 'cli'
    runner.store.save(report)
    assert main.get_benchmark(report.benchmark_id).status == 'running'


def test_reports_and_completed_executions_cannot_be_overwritten(tmp_path):
    runner = make_runner(tmp_path)
    report = runner.create(benchmark_id='fixed', seed=1)
    with pytest.raises(FileExistsError):
        runner.create(benchmark_id='fixed', seed=2)
    report.status = 'failed'
    with pytest.raises(ValueError):
        runner.run(report)


def test_inspected_benchmark_trace_cannot_be_changed_by_chat(monkeypatch, tmp_path):
    import main
    from fastapi import HTTPException
    runner = make_runner(tmp_path)
    runner.tracer.start_session('protected', 'Benchmark', scenario='benchmark')
    monkeypatch.setattr(main, 'global_tracer', runner.tracer)
    with pytest.raises(HTTPException) as exc:
        main.chat_with_agent(main.ChatRequest(session_id='protected', message='Change these facts'))
    assert exc.value.status_code == 409
    assert not runner.llm.calls


def test_background_job_rejects_duplicate_start(tmp_path):
    runner = make_runner(tmp_path)
    entered, release = Event(), Event()
    def wait(report):
        entered.set()
        release.wait(5)
        return report
    runner.run = wait
    jobs = BenchmarkJobs(runner)
    try:
        first = jobs.start()
        assert first.status == 'running'
        assert entered.wait(2)
        with pytest.raises(RuntimeError, match='already running'):
            jobs.start()
    finally:
        release.set()
        jobs._executor.shutdown(wait=True)
