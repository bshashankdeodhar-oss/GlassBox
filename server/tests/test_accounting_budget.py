"""Provider-shaped fixtures verify metering and request guards without API calls."""

import math
from types import SimpleNamespace

import pytest

from engine.agent import GlassBoxAgent
from engine.context_engine import ContextEngine, ContextBudgetError, TokenCountUnavailable
from engine.llm import LLMClient
from engine.models import ConversationMessage
from engine.tracer import Tracer


def test_published_rate_change_and_unknown_model():
    from datetime import date
    from engine.tracer import get_pricing
    assert get_pricing('gemini-3.6-flash', date(2026, 12, 31))['input_per_million'] == .75
    assert get_pricing('gemini-3.6-flash', date(2027, 1, 1))['output_per_million'] == 7.5
    assert get_pricing('gemini-3.6-flash', date(2027, 1, 1))['cached_per_million'] == .15
    with pytest.raises(ValueError):
        get_pricing('unknown-model')


class FakeModels:
    def __init__(self):
        self.requests = []
        self.counts = []
        self.offline = False
        self.generation_error = False
        self.missing_usage = False

    def count_tokens(self, **kwargs):
        self.counts.append(kwargs)
        if self.offline:
            raise RuntimeError("count service unavailable")
        request = kwargs['config'].http_options.extra_body['generateContentRequest']
        system = request.get('systemInstruction', {}).get('parts', [{}])[0].get('text', '')
        prompt = request['contents'][0]['parts'][0]['text']
        # Test tokenizer deliberately differs from the character heuristic.
        tokens = math.ceil(len((prompt + system).encode('utf-8')) / 4)
        return SimpleNamespace(total_tokens=tokens)

    def generate_content(self, **kwargs):
        self.requests.append(kwargs)
        if self.generation_error:
            raise RuntimeError("generation service unavailable")
        text = '{"fact":"retained"}'
        if 'self-healing AI agent' in kwargs['contents']:
            text = '{"reflection":"repair", "corrected_arguments":{"mode":"compact"}}'
        usage = None if self.missing_usage else SimpleNamespace(
            prompt_token_count=100, candidates_token_count=10,
            thoughts_token_count=4, cached_content_token_count=20)
        return SimpleNamespace(text=text, usage_metadata=usage)


def runtime(tmp_path):
    models = FakeModels()
    llm = LLMClient.__new__(LLMClient)
    llm.model = 'gemini-3.6-flash'
    llm.client = SimpleNamespace(models=models)
    tracer = Tracer(str(tmp_path))
    tracer.start_session('meter', 'Meter test', model_name=llm.model)
    agent = GlassBoxAgent(tracer=tracer, llm=llm, context_policy="managed")
    return agent, tracer, models


def recorded_calls(trace):
    return [call for step in trace.steps for call in step.llm_calls]


def test_real_sdk_count_request_includes_system_instruction_without_network():
    import json
    import httpx
    from google import genai
    from google.genai import types

    captured = []
    def respond(request):
        captured.append(json.loads(request.content))
        return httpx.Response(200, json={'totalTokens': 17})
    http_client = httpx.Client(transport=httpx.MockTransport(respond))
    client = genai.Client(api_key='offline-test', http_options=types.HttpOptions(httpx_client=http_client))
    llm = LLMClient.__new__(LLMClient)
    llm.model = 'gemini-3.6-flash'
    llm.client = client
    try:
        assert llm.count_input_tokens('the prompt', 'system rules') == 17
        body = captured[0]['generateContentRequest']
        assert body['systemInstruction']['parts'][0]['text'] == 'system rules'
        assert body['contents'][0]['parts'][0]['text'] == 'the prompt'
    finally:
        client.close()
        http_client.close()


@pytest.mark.parametrize('failure_mode, expected_calls', [(None, 5), ('schema_error', 6), ('bloat', 5)])
def test_every_call_counted_once_and_model_forwarded(tmp_path, failure_mode, expected_calls):
    agent, tracer, models = runtime(tmp_path)
    agent.execute_workflow('meter', 'Investigate TechNova revenue and acquisition', simulate_failure_mode=failure_mode)
    trace = tracer.get_trace('meter')
    calls = recorded_calls(trace)
    assert len(models.requests) == len(calls) == expected_calls
    assert trace.total_prompt_tokens == expected_calls * 100
    assert trace.total_completion_tokens == expected_calls * 14
    assert trace.total_tokens == expected_calls * 114
    # Cached input is a subset of prompt usage; thinking is billed output.
    per_call = ((80 * .75 + 20 * .075) + 14 * 3.75) / 1_000_000
    assert trace.total_cost_usd == pytest.approx(expected_calls * per_call)
    assert sum(s.step_cost_usd for s in trace.steps) == pytest.approx(trace.total_cost_usd)
    assert all(r['model'] == 'gemini-3.6-flash' for r in models.requests)
    assert all(c.usage_source == 'provider' and c.thinking_tokens == 4 for c in calls)
    assert all(c.context_breakdown.count_source == 'provider' for c in calls)
    reloaded = Tracer(str(tmp_path)).get_trace('meter')
    assert reloaded.total_tokens == trace.total_tokens
    assert len(recorded_calls(reloaded)) == expected_calls


def test_long_history_memory_and_tool_payload_fit_without_erasing_archive(tmp_path):
    agent, tracer, models = runtime(tmp_path)
    trace = tracer.get_trace('meter')
    trace.conversation_turns = [ConversationMessage(role='user', content='old dialogue ' * 300)] * 20
    memory = {'huge_fact': 'memory ' * 10000, 'small_fact': 'keep this'}
    trace.living_memory = memory.copy()
    agent.execute_workflow('meter', 'Investigate revenue and acquisition')
    calls = recorded_calls(trace)
    assert any(c.context_breakdown.dropped_context_items for c in calls)
    for c in calls:
        b = c.context_breakdown
        assert b.total_tokens + b.reserved_output_tokens + b.safety_margin_tokens <= b.budget_limit
        assert 'Investigate revenue and acquisition' in c.raw_prompt or c.purpose.startswith('distillation')
    assert len(trace.conversation_turns) == 22
    assert trace.conversation_turns[0].content == 'old dialogue ' * 300
    assert trace.living_memory['huge_fact'] == memory['huge_fact']
    assert trace.tokens_saved == sum(c.context_breakdown.pruned_tokens for c in calls)
    # Repeated summary snapshots cannot duplicate savings.
    summary = next(s for s in trace.steps if s.step_type == 'CONTEXT_MAINTENANCE')
    assert summary.context_breakdown.pruned_tokens > 0
    assert not summary.llm_calls


@pytest.mark.parametrize('message,system', [('x' * 40000, None), ('small', 's' * 40000), ('漢🙂' * 5000, None)],
                         ids=['oversized-user', 'oversized-system', 'unicode'])
def test_required_input_rejected_without_generation(tmp_path, message, system):
    agent, tracer, models = runtime(tmp_path)
    with pytest.raises(ContextBudgetError):
        agent.execute_workflow('meter', message, system_prompt=system)
    assert not models.requests
    trace = tracer.get_trace('meter')
    assert not trace.conversation_turns
    assert trace.total_tokens == trace.total_cost_usd == 0
    assert trace.steps[-1].step_type == 'BUDGET_REJECTED'


def test_exact_boundary_includes_external_system_and_output_reserve():
    engine = ContextEngine(100)
    counter = lambda prompt, system: len(prompt) + len(system)
    prompt, b = engine.fit_prompt('x' * 53, system_instruction='sys!!', max_output_tokens=10, counter=counter)
    assert b.total_tokens + b.reserved_output_tokens + 32 == 100
    with pytest.raises(ContextBudgetError):
        engine.fit_prompt('x' * 54, system_instruction='sys!!', max_output_tokens=10, counter=counter)


def test_generation_client_also_guards_direct_calls(tmp_path):
    agent, _, models = runtime(tmp_path)
    with pytest.raises(ContextBudgetError):
        agent.llm.generate('x' * 40000, max_output_tokens=800)
    assert not models.requests


def test_count_service_failure_blocks_generation(tmp_path):
    agent, tracer, models = runtime(tmp_path)
    models.offline = True
    with pytest.raises(TokenCountUnavailable):
        agent.execute_workflow('meter', 'Investigate revenue')
    assert not models.requests
    assert not recorded_calls(tracer.get_trace('meter'))


def test_generation_failure_has_no_invented_completion_usage(tmp_path):
    agent, tracer, models = runtime(tmp_path)
    models.generation_error = True
    agent.execute_workflow('meter', 'Investigate revenue and acquisition')
    trace = tracer.get_trace('meter')
    assert trace.total_tokens == trace.total_cost_usd == 0
    assert all(c.is_fallback and c.usage_source == 'unavailable' for c in recorded_calls(trace))
    assert all(s.status == 'WARNING' for s in trace.steps if s.llm_calls)


def test_missing_usage_is_explicitly_estimated(tmp_path):
    agent, tracer, models = runtime(tmp_path)
    models.missing_usage = True
    agent.execute_workflow('meter', 'Investigate revenue')
    assert all(c.usage_source == 'estimated' for c in recorded_calls(tracer.get_trace('meter')))
    assert all(s.cost_basis == 'incomplete_or_estimated_usage' for s in tracer.get_trace('meter').steps if s.llm_calls)


def test_later_rejection_keeps_previously_incurred_usage(tmp_path):
    agent, tracer, models = runtime(tmp_path)
    with pytest.raises(ContextBudgetError):
        agent.execute_workflow('meter', 'Investigate acquisition ' + 'x' * 12500)
    trace = tracer.get_trace('meter')
    assert len(models.requests) > 0
    assert len(recorded_calls(trace)) == len(models.requests)
    assert trace.total_prompt_tokens == len(models.requests) * 100
    assert not trace.conversation_turns
    assert trace.steps[-1].step_type == 'BUDGET_REJECTED'
