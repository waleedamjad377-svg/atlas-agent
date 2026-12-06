"""Web API tests: real FastAPI app, scripted fake model, in-memory database."""

import pytest
from fastapi.testclient import TestClient

from atlas.agent import Agent
from atlas.db import TaskStore
from atlas.providers import Reply, ToolCall
from atlas.sources import MessageHub
from atlas.web import create_app


class Scripted:
    def __init__(self, replies):
        self.replies = list(replies)

    def add_user_message(self, text): pass
    def generate(self): return self.replies.pop(0)
    def add_tool_results(self, results): self.last_results = results


PLAN = {"week_start": "2026-12-07", "plan": "2026-12-07 Monday:\n- Start [#1]"}


def make_client(replies):
    store = TaskStore(":memory:")
    model = Scripted(replies)
    app = create_app(store, MessageHub(), make_agent=lambda: Agent(store, provider=model))
    return TestClient(app), store, model


def test_chat_without_tools_returns_reply():
    client, _, _ = make_client([Reply(text="Hi!")])
    assert client.post("/api/chat", json={"message": "hello"}).json() == {
        "status": "done", "reply": "Hi!", "tools": []}


def test_plan_pauses_for_approval_then_saves_on_approve():
    client, store, _ = make_client([
        Reply(tool_calls=[ToolCall("1", "get_week_overview", {})]),
        Reply(tool_calls=[ToolCall("2", "save_plan", PLAN)]),
        Reply(text="Saved your plan."),
    ])
    res = client.post("/api/chat", json={"message": "plan my week"}).json()
    assert res["status"] == "needs_approval"
    assert res["approval"] == {"tool": "save_plan", "args": PLAN}
    assert [t["name"] for t in res["tools"]] == ["get_week_overview", "save_plan"]
    assert store.latest_plan() is None                       # nothing saved while waiting
    assert client.get("/api/status").json()["waiting_for_approval"]

    res = client.post("/api/approve", json={"approved": True}).json()
    assert res == {"status": "done", "reply": "Saved your plan.", "tools": []}
    assert client.get("/api/plan").json()["content"] == PLAN["plan"]


def test_reject_sends_feedback_to_the_model_and_saves_nothing():
    client, _, model = make_client([
        Reply(tool_calls=[ToolCall("1", "save_plan", PLAN)]),
        Reply(text="OK, I'll change it."),
    ])
    client.post("/api/chat", json={"message": "plan my week"})
    res = client.post("/api/approve", json={"approved": False, "feedback": "lighter Monday"}).json()
    assert res["reply"] == "OK, I'll change it."
    assert "lighter Monday" in model.last_results[0].output
    assert client.get("/api/plan").json() is None


def test_cannot_chat_while_waiting_or_approve_when_not_waiting():
    client, _, _ = make_client([Reply(tool_calls=[ToolCall("1", "save_plan", PLAN)])])
    assert client.post("/api/approve", json={"approved": True}).status_code == 409
    client.post("/api/chat", json={"message": "plan my week"})
    assert client.post("/api/chat", json={"message": "something else"}).status_code == 409


def test_task_routes_need_no_model():
    client, store, _ = make_client([])
    task = store.add("Essay", due_date="2026-12-10")
    assert [t["title"] for t in client.get("/api/tasks").json()] == ["Essay"]
    assert client.post(f"/api/tasks/{task['id']}/complete").json()["done"] is True
    assert client.get("/api/tasks").json() == []
    assert client.post("/api/tasks/999/complete").status_code == 404


def test_model_error_returns_502_and_resets():
    class Broken(Scripted):
        def generate(self):
            raise RuntimeError("quota exceeded")

    store = TaskStore(":memory:")
    app = create_app(store, MessageHub(), make_agent=lambda: Agent(store, provider=Broken([])))
    client = TestClient(app)
    res = client.post("/api/chat", json={"message": "hi"})
    assert res.status_code == 502 and "quota exceeded" in res.json()["detail"]


def test_index_page_is_served():
    client, _, _ = make_client([])
    assert "Atlas" in client.get("/").text
    assert client.get("/static/app.js").status_code == 200


# --- streaming --------------------------------------------------------------------

def read_stream(response):
    import json
    return [json.loads(line) for line in response.text.splitlines() if line.strip()]


def test_stream_sends_each_step_then_pauses_and_resumes():
    client, store, _ = make_client([
        Reply(tool_calls=[ToolCall("1", "get_week_overview", {})]),
        Reply(tool_calls=[ToolCall("2", "save_plan", PLAN)]),
        Reply(text="Saved your plan."),
    ])
    events = read_stream(client.post("/api/chat/stream", json={"message": "plan my week"}))
    assert [e["type"] for e in events] == [
        "thinking", "tool_start", "tool_done", "thinking", "tool_start", "result"]
    assert events[2] == {"type": "tool_done", "name": "get_week_overview", "ok": True,
                         "summary": "0 due this week, 0 overdue"}
    assert events[-1]["status"] == "needs_approval"
    assert store.latest_plan() is None

    events = read_stream(client.post("/api/approve/stream", json={"approved": True}))
    assert [e["type"] for e in events] == ["tool_done", "thinking", "result"]
    assert events[0]["summary"] == "Saved"
    assert events[-1] == {"type": "result", "status": "done", "reply": "Saved your plan.", "tools": []}


def test_stream_reports_errors_as_an_event():
    client, _, _ = make_client([])
    events = read_stream(client.post("/api/approve/stream", json={"approved": True}))
    assert events == [{"type": "error", "status": 409, "detail": "Nothing is waiting for approval."}]


def test_frontend_has_no_string_style_props():
    # React only accepts style={{...}} objects; a string style="..." crashes the
    # whole page when that element first renders (this once blanked the Week tab).
    from pathlib import Path
    app_js = (Path(__file__).parent.parent / "atlas" / "static" / "app.js").read_text(encoding="utf-8")
    assert 'style="' not in app_js
