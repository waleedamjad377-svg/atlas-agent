"""Tests that run without an API key or network.

The agent test swaps the real Claude client for a scripted fake, so we can
check the loop's logic (run tools, send results back, stop) deterministically.
"""

from types import SimpleNamespace as NS

import pytest

from atlas.agent import Agent
from atlas.db import TaskStore
from atlas.tools import make_handlers, run_tool


@pytest.fixture
def store():
    return TaskStore(":memory:")


# --- TaskStore ---------------------------------------------------------------

def test_add_and_list_sorted_by_due_date(store):
    store.add("No date")
    store.add("Later", due_date="2026-12-20")
    store.add("Sooner", due_date="2026-12-10")
    assert [t["title"] for t in store.list()] == ["Sooner", "Later", "No date"]


def test_complete_hides_task_from_default_list(store):
    task = store.add("Essay")
    done = store.complete(task["id"])
    assert done["done"] and done["completed_at"]
    assert store.list() == []
    assert len(store.list(include_done=True)) == 1


def test_bad_inputs_raise(store):
    with pytest.raises(ValueError):
        store.add("x", due_date="next friday")
    with pytest.raises(ValueError):
        store.complete(999)


# --- run_tool ----------------------------------------------------------------

def test_run_tool_reports_errors_instead_of_raising(store):
    handlers = make_handlers(store)
    text, is_error = run_tool(handlers, "complete_task", {"task_id": 42})
    assert is_error and "No task with id 42" in text
    _, is_error = run_tool(handlers, "no_such_tool", {})
    assert is_error


# --- Agent loop (with a fake Claude) -----------------------------------------

class FakeClient:
    """Returns pre-scripted responses and records every request."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []
        self.beta = NS(messages=NS(create=self._create))

    def _create(self, **kwargs):
        self.requests.append(kwargs)
        return self.responses.pop(0)


def test_agent_runs_tool_then_answers(store):
    client = FakeClient([
        NS(stop_reason="tool_use", content=[
            NS(type="tool_use", id="t1", name="add_task",
               input={"title": "Read chapter 3", "due_date": "2026-12-08"}),
        ]),
        NS(stop_reason="end_turn", content=[NS(type="text", text="Added it!")]),
    ])
    agent = Agent(store, client=client)

    assert agent.ask("remind me to read chapter 3 by Tuesday") == "Added it!"
    assert store.list()[0]["title"] == "Read chapter 3"

    # The second request must carry the tool result, linked by tool_use_id.
    tool_result = client.requests[1]["messages"][2]["content"][0]  # user, assistant, tool results
    assert tool_result["tool_use_id"] == "t1" and not tool_result["is_error"]
