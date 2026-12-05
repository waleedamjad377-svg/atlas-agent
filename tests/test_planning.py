"""Weekly planner and approval-gate tests. No network."""

from datetime import date

import pytest

from atlas.agent import Agent
from atlas.db import TaskStore
from atlas.planner import week_overview
from atlas.providers import Reply, ToolCall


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


SAVE_PLAN = ToolCall("p1", "save_plan", {"week_start": "2026-12-07", "plan": "Mon: start essay"})


# --- week_overview -------------------------------------------------------------

def test_week_overview_groups_tasks(store):
    store.add("Overdue lab", due_date="2026-12-01")
    store.add("Essay", due_date="2026-12-09")
    store.add("Final exam", due_date="2026-12-20")
    store.add("Read a book")
    done = store.add("Already done", due_date="2026-12-08")
    store.complete(done["id"])

    o = week_overview(store.list(include_done=True), start=date(2026, 12, 7))
    assert o["week"] == "2026-12-07 to 2026-12-13"
    assert [t["title"] for t in o["overdue"]] == ["Overdue lab"]
    assert o["days"]["2026-12-09"] == {"weekday": "Wednesday", "due": [
        {"id": 2, "title": "Essay", "due_date": "2026-12-09"}]}
    assert o["days"]["2026-12-08"]["due"] == []  # done tasks are left out
    assert [t["title"] for t in o["due_after_this_week"]] == ["Final exam"]
    assert [t["title"] for t in o["no_due_date"]] == ["Read a book"]


# --- approval gate ---------------------------------------------------------------

def test_approved_plan_is_saved(store):
    model = Scripted([Reply(tool_calls=[SAVE_PLAN]), Reply(text="Saved!")])
    asked = []

    def approve(call):
        asked.append(call.name)
        return True, ""

    Agent(store, provider=model).ask("plan my week", approve=approve)
    assert asked == ["save_plan"]
    assert store.latest_plan()["content"] == "Mon: start essay"


def test_declined_plan_is_not_saved_and_feedback_reaches_the_model(store):
    model = Scripted([Reply(tool_calls=[SAVE_PLAN]), Reply(text="OK, I'll lighten Monday.")])
    Agent(store, provider=model).ask("plan my week", approve=lambda call: (False, "Monday is too busy"))

    assert store.latest_plan() is None
    [result] = model.results
    assert "declined" in result.output and "Monday is too busy" in result.output
    assert not result.is_error


def test_without_an_approver_risky_tools_are_declined(store):
    draft = ToolCall("d1", "save_reply_draft", {"to": "a@b.c", "subject": "Re: hi", "body": "Thanks!"})
    model = Scripted([Reply(tool_calls=[draft]), Reply(text="Not saved.")])
    Agent(store, provider=model).ask("reply to that email")
    assert store.list_drafts() == []


def test_safe_tools_never_ask_for_approval(store):
    model = Scripted([Reply(tool_calls=[ToolCall("o1", "get_week_overview", {})]), Reply(text="Here's your week.")])

    def approve(call):
        raise AssertionError("should not be asked")

    Agent(store, provider=model).ask("what's this week?", approve=approve)
    assert not model.results[0].is_error


def test_approved_draft_is_saved_but_not_sent(store):
    draft = ToolCall("d1", "save_reply_draft", {
        "to": "hamza@example.edu", "subject": "Re: FYP group meeting",
        "body": "Wednesday 4pm works for me.", "message_id": "eml:group-meeting.eml"})
    model = Scripted([Reply(tool_calls=[draft]), Reply(text="Draft saved.")])
    Agent(store, provider=model).ask("reply yes to Hamza", approve=lambda call: (True, ""))

    [saved] = store.list_drafts()
    assert saved["to_addr"] == "hamza@example.edu" and saved["message_id"] == "eml:group-meeting.eml"
    assert '"sent": false' in model.results[0].output
