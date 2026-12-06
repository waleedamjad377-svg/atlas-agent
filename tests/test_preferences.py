"""Preference memory tests: storage, the approval gate, the prompt, the web API. No network."""

import json

import pytest
from fastapi.testclient import TestClient

from atlas.agent import Agent, system_prompt
from atlas.db import TaskStore
from atlas.providers import Reply, ToolCall
from atlas.sources import MessageHub
from atlas.tools import APPROVAL_REQUIRED, make_handlers, run_tool
from atlas.web import create_app


@pytest.fixture
def store():
    return TaskStore(":memory:")


class Scripted:
    """A fake model that plays back fixed replies and records tool results."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.results = []

    def add_user_message(self, text): pass
    def generate(self): return self.replies.pop(0)
    def add_tool_results(self, results): self.results += results


REMEMBER = ToolCall("1", "remember_preference", {"text": "No work on Sundays"})


def test_store_adds_lists_and_deletes(store):
    saved = store.add_preference("  No work on Sundays ")
    assert saved == {"preference_id": 1, "text": "No work on Sundays", "saved": True}
    assert [p["text"] for p in store.list_preferences()] == ["No work on Sundays"]
    assert store.delete_preference(1) == {"preference_id": 1, "deleted": True}
    assert store.list_preferences() == []


def test_empty_or_missing_preferences_are_errors(store):
    with pytest.raises(ValueError):
        store.add_preference("   ")
    with pytest.raises(ValueError):
        store.delete_preference(99)


def test_remembering_needs_approval():
    assert "remember_preference" in APPROVAL_REQUIRED


def test_approved_preference_is_saved(store):
    model = Scripted([Reply(tool_calls=[REMEMBER]), Reply(text="Got it.")])
    seen = []
    Agent(store, provider=model).ask("I never work on Sundays", approve=lambda call: (seen.append(call.name), (True, ""))[1])
    assert seen == ["remember_preference"]
    assert [p["text"] for p in store.list_preferences()] == ["No work on Sundays"]


def test_declined_preference_is_not_saved(store):
    model = Scripted([Reply(tool_calls=[REMEMBER]), Reply(text="OK, I won't.")])
    Agent(store, provider=model).ask("I never work on Sundays", approve=lambda call: (False, "just this week"))
    assert store.list_preferences() == []
    assert "just this week" in model.results[0].output


def test_week_overview_includes_preferences(store):
    store.add_preference("No work on Sundays")
    text, is_error = run_tool(make_handlers(store), "get_week_overview", {"start_date": "2026-12-07"})
    assert not is_error
    assert json.loads(text)["preferences"] == ["No work on Sundays"]


def test_system_prompt_lists_saved_preferences():
    prompt = system_prompt(None, "Waleed", ["No work on Sundays", "Study in the mornings"])
    assert "- No work on Sundays" in prompt and "- Study in the mornings" in prompt
    assert "saved preferences (follow these" not in system_prompt(None, "Waleed", [])


def test_web_preference_routes(store):
    app = create_app(store, MessageHub(), make_agent=lambda: Agent(store, provider=Scripted([])))
    client = TestClient(app)
    assert client.post("/api/preferences", json={"text": "No work on Sundays"}).status_code == 200
    assert client.post("/api/preferences", json={"text": "  "}).status_code == 400
    prefs = client.get("/api/preferences").json()
    assert [p["text"] for p in prefs] == ["No work on Sundays"]
    assert client.delete(f"/api/preferences/{prefs[0]['id']}").status_code == 200
    assert client.delete(f"/api/preferences/{prefs[0]['id']}").status_code == 404
    assert client.get("/api/preferences").json() == []
