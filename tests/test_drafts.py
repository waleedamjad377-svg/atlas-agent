"""Deleting drafts: the store, the approval gate, the web route and the CLI prompt. No network."""

import pytest
from fastapi.testclient import TestClient

from atlas.__main__ import ask_approval
from atlas.agent import Agent
from atlas.db import TaskStore
from atlas.providers import Reply, ToolCall
from atlas.sources import MessageHub
from atlas.tools import APPROVAL_REQUIRED
from atlas.web import create_app


class Scripted:
    def __init__(self, replies):
        self.replies = list(replies)
        self.results = []

    def add_user_message(self, text): pass
    def generate(self): return self.replies.pop(0)
    def add_tool_results(self, results): self.results += results


@pytest.fixture
def store():
    s = TaskStore(":memory:")
    s.save_draft("Hamza <hamza@example.edu>", "Re: meeting", "Wednesday works.")
    return s


DELETE = ToolCall("1", "delete_draft", {"draft_id": 1})


def test_store_deletes_a_draft(store):
    assert store.delete_draft(1.0) == {"draft_id": 1, "deleted": True}  # 1.0: some models send floats
    assert store.list_drafts() == []
    with pytest.raises(ValueError):
        store.delete_draft(1)


def test_deleting_needs_approval():
    assert "delete_draft" in APPROVAL_REQUIRED


def test_approved_delete_removes_the_draft(store):
    model = Scripted([Reply(tool_calls=[DELETE]), Reply(text="Deleted.")])
    Agent(store, provider=model).ask("delete my draft to Hamza", approve=lambda call: (True, ""))
    assert store.list_drafts() == []


def test_declined_delete_keeps_the_draft(store):
    model = Scripted([Reply(tool_calls=[DELETE]), Reply(text="OK, kept it.")])
    Agent(store, provider=model).ask("delete my draft to Hamza", approve=lambda call: (False, ""))
    assert len(store.list_drafts()) == 1
    assert "declined" in model.results[0].output


def test_without_an_approver_nothing_is_deleted(store):
    model = Scripted([Reply(tool_calls=[DELETE]), Reply(text="I couldn't.")])
    Agent(store, provider=model).ask("delete my draft")
    assert len(store.list_drafts()) == 1


def test_web_delete_route(store):
    client = TestClient(create_app(store, MessageHub(), make_agent=lambda: Agent(store, provider=Scripted([]))))
    assert client.delete("/api/drafts/1").json() == {"draft_id": 1, "deleted": True}
    assert client.get("/api/drafts").json() == []
    assert client.delete("/api/drafts/1").status_code == 404


def test_cli_shows_the_draft_before_deleting(store, monkeypatch, capsys):
    monkeypatch.setattr("builtins.input", lambda prompt="": "y")
    assert ask_approval(DELETE, store) == (True, "")
    out = capsys.readouterr().out
    assert "DELETE draft #1" in out and "Wednesday works." in out


# --- deleting plans ------------------------------------------------------------

DELETE_PLAN = ToolCall("p", "delete_plan", {})


def plan_store():
    s = TaskStore(":memory:")
    s.save_plan("2026-11-30", "2026-11-30 Monday:\n- Old week")
    s.save_plan("2026-12-07", "2026-12-07 Monday:\n- First version")
    s.save_plan("2026-12-07", "2026-12-07 Monday:\n- Revised version")
    return s


def test_delete_plan_removes_every_version_of_the_current_week():
    s = plan_store()
    assert s.delete_plan() == {"week_start": "2026-12-07", "deleted": True, "versions_deleted": 2}
    # The first version of this week must not reappear; other weeks are untouched.
    assert s.latest_plan()["week_start"] == "2026-11-30"
    s.delete_plan()
    with pytest.raises(ValueError):
        s.delete_plan()


def test_deleting_a_plan_needs_approval():
    assert "delete_plan" in APPROVAL_REQUIRED
    s = plan_store()
    model = Scripted([Reply(tool_calls=[DELETE_PLAN]), Reply(text="Kept it.")])
    Agent(s, provider=model).ask("delete my plan", approve=lambda call: (False, ""))
    assert s.latest_plan()["content"].endswith("Revised version")

    model = Scripted([Reply(tool_calls=[DELETE_PLAN]), Reply(text="Deleted.")])
    Agent(s, provider=model).ask("delete my plan", approve=lambda call: (True, ""))
    assert s.latest_plan()["week_start"] == "2026-11-30"


def test_web_delete_plan_route():
    s = plan_store()
    client = TestClient(create_app(s, MessageHub(), make_agent=lambda: Agent(s, provider=Scripted([]))))
    assert client.delete("/api/plan").json()["versions_deleted"] == 2
    assert client.delete("/api/plan").status_code == 200   # the old week
    assert client.delete("/api/plan").status_code == 404   # nothing left
    assert client.get("/api/plan").json() is None


def test_cli_shows_the_plan_before_deleting(monkeypatch, capsys):
    monkeypatch.setattr("builtins.input", lambda prompt="": "n")
    assert ask_approval(DELETE_PLAN, plan_store()) == (False, "n")
    assert "Revised version" in capsys.readouterr().out
