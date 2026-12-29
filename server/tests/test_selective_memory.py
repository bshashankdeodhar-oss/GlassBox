from engine.memory_policy import memory_update_decision, commit_update
from engine.models import ToolCallRecord
from engine.benchmark import ALL_POLICIES
from test_20_turns import make_runner
from run_benchmark import summarize


def tool(facts, **metadata):
    return ToolCallRecord(tool_name='evidence', raw_output={'facts': facts, **metadata})


def test_new_evidence_duplicate_noise_and_corrections():
    state = {}
    first = memory_update_decision('Review financials', [tool({'revenue': 100}, source='a')], state)
    assert first['update']
    state = commit_update(state, first)
    repeated = memory_update_decision('What was revenue?', [tool({'revenue': 100}, source='b', appendix='new noise')], state)
    assert not repeated['update']
    assert not memory_update_decision('Recall revenue', [tool({}, appendix='noise')], state)['update']
    assert memory_update_decision('Apply correction', [tool({'revenue': 120})], state)['update']


def test_user_facts_and_preferences_are_retained_without_tool_evidence():
    for message in ['My review code is MICA-12345.', 'Remember the deadline: Friday.', 'Use EUR from now on.']:
        decision = memory_update_decision(message, [], {})
        assert decision['update']
        state = commit_update({}, decision)
        assert not memory_update_decision(message, [], state)['update']
    assert not memory_update_decision('What was my code earlier?', [], {})['update']


def test_failed_evidence_is_not_committed_and_zero_false_are_real_facts():
    failed = tool({'balance': 100})
    failed.status = 'ERROR'
    assert not memory_update_decision('Recall balance', [failed], {})['update']
    assert memory_update_decision('Review balances', [tool({'balance': 0, 'breach': False})], {})['update']


def test_selective_calls_less_often_and_retains_recall_in_offline_harness(tmp_path):
    runner = make_runner(tmp_path)
    report = runner.run(runner.create(seed=42, policies=ALL_POLICIES))
    assert report.status == 'completed'
    assert report.completed_evaluations == 60
    assert report.summaries['managed'].memory_updates == 20
    assert report.summaries['selective'].memory_updates == 13
    assert report.summaries['selective'].model_calls == 73
    assert report.summaries['selective'].recall_accuracy_pct == 100
    trace = runner.tracer.get_trace(f'{report.benchmark_id}_selective')
    decisions = [s.memory_update_decision for s in trace.steps if s.memory_update_decision]
    assert len(decisions) == 20
    assert sum(d['applied'] for d in decisions) == 13
    # A new agent/runtime can reuse the durable gate state after a restart.
    from engine.tracer import Tracer
    restored = Tracer(runner.tracer.trace_dir).get_trace(trace.session_id)
    assert restored.memory_update_state == trace.memory_update_state


def test_suite_aggregates_counts_and_rejects_partial_comparisons(tmp_path):
    runner = make_runner(tmp_path, mode='live')
    reports = [runner.run(runner.create(seed=seed, policies=ALL_POLICIES)) for seed in [42,43]]
    summary = summarize(reports)
    assert summary['all_valid']
    assert summary['policies']['selective']['mean_memory_updates'] == 13
    reports[0].comparison_valid = False
    summary = summarize(reports)
    assert not summary['all_valid'] and summary['policies'] == {}


def test_atomic_replacement_survives_temporary_windows_lock(monkeypatch, tmp_path):
    from engine import persistence
    source, destination = tmp_path/'new', tmp_path/'saved'
    source.write_text('complete new document')
    destination.write_text('old document')
    original = persistence.os.replace
    attempts = []
    def flaky(a, b):
        attempts.append(1)
        if len(attempts) < 3:
            assert destination.read_text() == 'old document'
            raise PermissionError('temporary reader')
        return original(a,b)
    monkeypatch.setattr(persistence.os, 'replace', flaky)
    monkeypatch.setattr(persistence.time, 'sleep', lambda _: None)
    persistence.replace_file(source, destination)
    assert destination.read_text() == 'complete new document'


def test_permanent_write_error_still_surfaces(monkeypatch, tmp_path):
    import pytest
    from engine import persistence
    monkeypatch.setattr(persistence.os, 'replace', lambda *_: (_ for _ in ()).throw(PermissionError('permanent')))
    delays = []
    monkeypatch.setattr(persistence.time, 'sleep', delays.append)
    with pytest.raises(PermissionError):
        persistence.replace_file(tmp_path/'a', tmp_path/'b')
    assert sum(delays) < 2


def test_temporary_provider_failure_is_retried_and_visible(monkeypatch):
    from engine.benchmark import PacedLLM
    replies = iter([{'is_fallback': True, 'fallback_reason': '503 UNAVAILABLE'},
                    {'text': 'actual response', 'is_fallback': False}])
    class Model:
        def generate(self, **kwargs): return next(replies)
    monkeypatch.setattr('engine.benchmark.time.sleep', lambda _: None)
    result = PacedLLM(Model(), 0).generate(prompt='same prompt')
    assert result['text'] == 'actual response'
    assert result['generation_attempts'] == 2
    assert result['provider_errors'] == ['503 UNAVAILABLE']


def test_preflight_connection_reset_is_retried(monkeypatch):
    import httpx
    from engine.benchmark import PacedLLM
    from engine.context_engine import TokenCountUnavailable
    class Model:
        attempts = 0
        def count_input_tokens(self, *args, **kwargs):
            self.attempts += 1
            if self.attempts == 1:
                raise TokenCountUnavailable('preflight failed') from httpx.ConnectError('connection reset')
            return 8
        def generate(self, **kwargs): return {'text':'response', 'is_fallback':False}
    monkeypatch.setattr('engine.benchmark.time.sleep', lambda _: None)
    paced = PacedLLM(Model(), 0)
    assert paced.count_input_tokens('input') == 8
    assert paced.generate(prompt='input')['preflight_retries'] == 1
