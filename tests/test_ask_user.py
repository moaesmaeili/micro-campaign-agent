"""ask_user: the turn stops on the question, and the answer goes back with its tool result."""
import json
from types import SimpleNamespace as NS

from microcohort import agent


def _resp(stop, *blocks):
    return NS(stop_reason=stop, content=list(blocks))


def test_question_waits_for_the_answer(monkeypatch):
    calls = []
    replies = [
        _resp("tool_use", NS(type="text", text="Hi."),
              NS(type="tool_use", id="t1", name="ask_user",
                 input={"question": "Which goal?", "options": [{"label": "Renewals", "description": "d"}]})),
        _resp("end_turn", NS(type="text", text="On it.")),
    ]

    def fake_create(**kw):
        calls.append(json.loads(json.dumps(kw["messages"], default=lambda o: o.__dict__)))
        return replies.pop(0)

    monkeypatch.setattr(agent.llm, "create", fake_create)
    events = []
    s = agent.Session(emit=lambda kind, text: events.append((kind, text)), results_first=True, shared_data=True)
    monkeypatch.setattr(s, "_save_transcript", lambda: None)
    assert any(t["name"] == "ask_user" for t in s.tools)

    s.send("hi")
    assert len(calls) == 1  # stopped after the question
    ask = [json.loads(t) for k, t in events if k == "ask"]
    assert ask[0]["question"] == "Which goal?"
    assert s._pending_results and s._pending_results[0]["tool_use_id"] == "t1"

    s.send("Renewals")
    last_user = calls[1][-1]
    assert last_user["role"] == "user"
    assert last_user["content"][0]["tool_use_id"] == "t1"
    assert last_user["content"][1] == {"type": "text", "text": "Renewals"}
    assert s._pending_results == []


def test_cli_session_has_no_ask_user():
    s = agent.Session(shared_data=True)
    assert all(t["name"] != "ask_user" for t in s.tools)
