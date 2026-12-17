"""Conversation persistence tests use a recording model, never the Gemini API."""

import json
from concurrent.futures import ThreadPoolExecutor

from fastapi.encoders import jsonable_encoder

import main
from engine.agent import GlassBoxAgent
from engine.models import SessionTrace
from engine.tracer import Tracer


class RecordingLLM:
    def __init__(self):
        self.calls = []

    def generate(self, prompt, **kwargs):
        self.calls.append(prompt)
        if "extract 3-5" in prompt:
            text = json.dumps({"tool_fact": "fixture fact"})
        elif "=== RECENT CONVERSATION ===" in prompt:
            # Recall depends on the submitted prompt, not a canned fixture answer.
            text = "The code is JUNIPER-739." if "JUNIPER-739" in prompt else "I do not know the code."
        else:
            text = "Inspect available evidence."
        return {"text": text, "prompt_tokens": 10, "completion_tokens": 5}


def bind_runtime(monkeypatch, directory):
    tracer = Tracer(str(directory))
    llm = RecordingLLM()
    agent = GlassBoxAgent(tracer=tracer, llm=llm)
    monkeypatch.setattr(main, "global_tracer", tracer)
    monkeypatch.setattr(main, "global_agent", agent)
    return tracer, llm, agent


def test_chat_recalls_history_and_memory_after_restart(monkeypatch, tmp_path):
    tracer, llm, _ = bind_runtime(monkeypatch, tmp_path)
    first = main.chat_with_agent(main.ChatRequest(message="Remember my project code: JUNIPER-739."))
    session_id = first["session_id"]
    main.chat_with_agent(main.ChatRequest(session_id=session_id, message="Now discuss TechNova revenue."))

    saved = json.loads((tmp_path / f"{session_id}.json").read_text(encoding="utf-8"))
    assert [m["role"] for m in saved["conversation_turns"]] == ["user", "assistant"] * 2
    assert saved["living_memory"]["tool_fact"] == "fixture fact"

    # Discard both agent and in-memory cache, as happens on server restart.
    reloaded, next_llm, _ = bind_runtime(monkeypatch, tmp_path)
    assert not reloaded.active_sessions
    recall = main.chat_with_agent(main.ChatRequest(session_id=session_id, message="What was my project code?"))
    data = jsonable_encoder(recall)
    assert data["result"]["final_answer"] == "The code is JUNIPER-739."
    assert len(data["trace"]["conversation_turns"]) == 6
    assert data["trace"]["conversation_turns"][-2]["content"] == "What was my project code?"
    assert "JUNIPER-739" in next_llm.calls[0]  # Planning received history.
    assert "fixture fact" in next_llm.calls[0]  # Planning received saved memory.
    assert "Now discuss TechNova revenue." in next_llm.calls[-1]
    fetched = jsonable_encoder(main.get_trace(session_id))
    assert fetched["conversation_turns"] == data["trace"]["conversation_turns"]


def test_sessions_do_not_share_history_or_memory(monkeypatch, tmp_path):
    tracer, llm, agent = bind_runtime(monkeypatch, tmp_path)
    agent.execute_workflow("alpha", "Remember JUNIPER-739.", living_memory={"private_fact": "only alpha"})
    start = len(llm.calls)
    result = agent.execute_workflow("beta", "What was my project code?")
    assert "JUNIPER-739" not in "\n".join(llm.calls[start:])
    assert "private_fact" not in result["living_memory"]
    assert result["final_answer"] == "I do not know the code."


def test_legacy_trace_restores_memory_with_empty_history(monkeypatch, tmp_path):
    legacy = SessionTrace(session_id="legacy", title="Old trace", scenario="test",
                          living_memory={"old_fact": "retained"}).model_dump()
    legacy.pop("conversation_turns")
    (tmp_path / "legacy.json").write_text(json.dumps(legacy), encoding="utf-8")
    tracer, llm, agent = bind_runtime(monkeypatch, tmp_path)
    assert tracer.get_trace("legacy").conversation_turns == []
    agent.execute_workflow("legacy", "Continue the research.")
    assert "retained" in llm.calls[0]
    assert len(tracer.get_trace("legacy").conversation_turns) == 2


def test_concurrent_requests_keep_both_exchanges(monkeypatch, tmp_path):
    tracer, _, _ = bind_runtime(monkeypatch, tmp_path)
    def send(message):
        return main.chat_with_agent(main.ChatRequest(session_id="shared", message=message))
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(send, ["First request", "Second request"]))
    saved = Tracer(str(tmp_path)).get_trace("shared")
    assert len(saved.conversation_turns) == 4
    assert {m.content for m in saved.conversation_turns if m.role == "user"} == {"First request", "Second request"}
    assert [m.role for m in saved.conversation_turns] == ["user", "assistant"] * 2


def test_nested_memory_snapshots_are_independent(tmp_path):
    tracer = Tracer(str(tmp_path))
    tracer.start_session("snapshot", "Snapshot test")
    memory = {"nested": {"fact": "original"}}
    step = tracer.record_step("snapshot", "PLAN", "Plan", "Test", living_memory=memory)
    memory["nested"]["fact"] = "changed"
    tracer.active_sessions["snapshot"].living_memory["nested"]["fact"] = "also changed"
    assert step.living_memory_snapshot["nested"]["fact"] == "original"
