"""Saved-trace mode must never need credentials or construct a model client."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

import main
from engine.llm import LLMClient, MissingAPIKeyError
from engine.tracer import Tracer


@pytest.fixture
def offline_runtime(monkeypatch, tmp_path):
    def forbidden(*args, **kwargs):
        raise AssertionError('Offline operations must not construct a Gemini client')
    monkeypatch.setattr('engine.llm.genai.Client', forbidden)
    llm = LLMClient(api_key='')
    tracer = Tracer(str(tmp_path / 'traces'))
    monkeypatch.setattr(main, 'global_tracer', tracer)
    monkeypatch.setattr(main.global_agent, 'llm', llm)
    monkeypatch.setattr(main.global_scenarios.agent, 'llm', llm)
    monkeypatch.setattr(main.benchmark_jobs.runner, 'llm', llm)
    return llm, tracer


def test_backend_imports_without_key_or_sdk_client_construction():
    script = '''
import os
os.environ['GEMINI_API_KEY'] = ''
from google import genai
def forbidden(*a, **k):
    raise AssertionError('SDK client constructed during startup')
genai.Client = forbidden
import main
assert main.health_check()['generation_available'] is False
assert main.health_check()['local_reports_available'] is True
assert isinstance(main.list_traces(), list)
print('keyless startup passed')
'''
    result = subprocess.run([sys.executable, '-c', script], cwd=Path(__file__).resolve().parents[1],
                            env={**os.environ, 'GEMINI_API_KEY': ''}, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert 'keyless startup passed' in result.stdout


def test_saved_trace_view_and_report_work_without_key_and_do_not_modify_source(offline_runtime):
    _, tracer = offline_runtime
    tracer.start_session('saved', 'Existing saved run')
    tracer.record_step('saved', 'PLAN', 'Legacy plan', 'Saved evidence', raw_prompt='Earlier prompt',
                       raw_response='Earlier answer', prompt_tokens_override=10, completion_tokens_override=5)
    path = Path(tracer.trace_dir) / 'saved.json'
    # Preserve absent evidence instead of filling it with model schema defaults.
    raw = json.loads(path.read_text(encoding='utf-8'))
    raw['steps'][0]['llm_calls'] = [{
        'purpose': 'planning', 'model': 'gemini-3.6-flash', 'raw_prompt': 'Earlier prompt',
        'raw_response': 'Earlier answer', 'prompt_tokens': 10, 'completion_tokens': 5,
        'input_cost_usd': .001, 'output_cost_usd': .002,
    }]
    path.write_text(json.dumps(raw), encoding='utf-8')
    original = path.read_bytes()
    assert main.health_check()['generation_available'] is False
    assert main.list_traces()[0]['session_id'] == 'saved'
    assert main.get_trace('saved').title == 'Existing saved run'
    result = main.saved_trace_report('saved')
    assert result['report']['summary']['token_subtotal'] == 15
    assert result['report']['summary']['recorded_cost_subtotal_usd'] == pytest.approx(.003)
    assert any(f['code'] == 'unverified_usage' for f in result['report']['findings'])
    assert '# GlassBox Agent Run Audit' in result['markdown']
    assert path.read_bytes() == original


def test_uploaded_trace_is_calculated_in_memory_only(offline_runtime):
    _, tracer = offline_runtime
    source = Path(__file__).resolve().parents[2] / 'examples/audit-demo.json'
    raw = json.loads(source.read_text(encoding='utf-8'))
    result = main.inspect_trace_locally(raw)
    assert result['report']['summary']['model_calls'] > 0
    assert 'markdown' in result
    assert not list(Path(tracer.trace_dir).iterdir())


def test_invalid_upload_and_report_paths_are_rejected(offline_runtime):
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as exc:
        main.inspect_trace_locally({'steps': 'not an array'})
    assert exc.value.status_code == 422
    with pytest.raises(HTTPException) as exc:
        main.saved_trace_report('../outside')
    assert exc.value.status_code == 400
    with pytest.raises(HTTPException) as exc:
        main.saved_trace_report('missing')
    assert exc.value.status_code == 404


def test_live_routes_fail_before_creating_traces_or_jobs(offline_runtime):
    _, tracer = offline_runtime
    actions = [lambda: main.chat_with_agent(main.ChatRequest(message='Generate an answer')),
               main.trigger_clean_scenario, main.trigger_failure_scenario, main.trigger_benchmark]
    for action in actions:
        with pytest.raises(MissingAPIKeyError, match='Saved traces and local reports work without a key'):
            action()
    assert not tracer.active_sessions
    assert not list(Path(tracer.trace_dir).iterdir())


def test_direct_generation_cannot_turn_missing_credentials_into_fallback(offline_runtime):
    llm, _ = offline_runtime
    with pytest.raises(MissingAPIKeyError):
        llm.count_input_tokens('hello')
    with pytest.raises(MissingAPIKeyError):
        llm.generate('hello')


def test_configured_client_is_still_initialized_lazily(monkeypatch):
    created = []
    sentinel = object()
    def construct(**kwargs):
        created.append(kwargs)
        return sentinel
    monkeypatch.setattr('engine.llm.genai.Client', construct)
    llm = LLMClient(api_key='offline-test')
    assert llm.generation_available
    assert not created
    assert llm.client is sentinel
    assert llm.client is sentinel
    assert len(created) == 1
