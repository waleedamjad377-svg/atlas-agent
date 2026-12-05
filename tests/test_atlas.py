"""Tests that run without an API key or network.

- The agent-loop test uses a scripted FakeProvider, so it checks the loop's
  logic (run tools, send results back, stop) without any LLM.
- The provider tests swap each SDK's network client for a fake and check
  that the provider translates to and from the neutral types correctly.
"""

from types import SimpleNamespace as NS

import pytest
from google.genai import types

from atlas.agent import Agent
from atlas.db import TaskStore
from atlas.providers import Reply, ToolCall, ToolResult
from atlas.providers.claude import ClaudeProvider
from atlas.providers.gemini import GeminiProvider
from atlas.tools import TASK_TOOL_SPECS, make_handlers, run_tool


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


# --- Agent loop (with a fake provider) ---------------------------------------

class FakeProvider:
    """Implements the Provider interface with pre-scripted replies."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.log = []  # everything the agent sent us, in order

    def add_user_message(self, text):
        self.log.append(("user", text))

    def generate(self):
        return self.replies.pop(0)

    def add_tool_results(self, results):
        self.log.append(("results", results))


def test_agent_runs_tool_then_answers(store):
    provider = FakeProvider([
        Reply(tool_calls=[ToolCall(id="t1", name="add_task",
                                   args={"title": "Read chapter 3", "due_date": "2026-12-08"})]),
        Reply(text="Added it!"),
    ])
    agent = Agent(store, provider=provider)

    assert agent.ask("remind me to read chapter 3 by Tuesday") == "Added it!"
    assert store.list()[0]["title"] == "Read chapter 3"

    kind, results = provider.log[1]
    assert kind == "results" and results[0].call.id == "t1" and not results[0].is_error


def test_agent_stops_after_max_turns(store):
    looping = Reply(tool_calls=[ToolCall(id="x", name="list_tasks", args={})])
    agent = Agent(store, provider=FakeProvider([looping] * 20))
    assert "too many steps" in agent.ask("hi")


# --- Provider translation (fake SDK clients, real SDK types) -----------------

def test_gemini_provider_round_trip():
    response = types.GenerateContentResponse(candidates=[types.Candidate(
        content=types.Content(role="model", parts=[
            types.Part(function_call=types.FunctionCall(name="complete_task", args={"task_id": 3})),
        ]),
    )])
    sent = []
    client = NS(models=NS(generate_content=lambda **kw: sent.append(kw) or response))
    provider = GeminiProvider("test-model", "system", TASK_TOOL_SPECS, client=client)

    provider.add_user_message("done with task 3")
    reply = provider.generate()
    assert reply.tool_calls == [ToolCall(id="complete_task", name="complete_task", args={"task_id": 3})]
    assert sent[0]["config"].automatic_function_calling.disable  # we run tools ourselves

    provider.add_tool_results([ToolResult(call=reply.tool_calls[0], output="ok")])
    user, model, results = provider.contents
    assert model.role == "model"  # the model's turn is kept in history as received
    assert results.parts[0].function_response.response == {"result": "ok"}


def test_claude_provider_round_trip():
    response = NS(stop_reason="tool_use", content=[
        NS(type="text", text="Let me check."),
        NS(type="tool_use", id="toolu_1", name="list_tasks", input={}),
    ])
    client = NS(beta=NS(messages=NS(create=lambda **kw: response)))
    provider = ClaudeProvider("test-model", "system", TASK_TOOL_SPECS, client=client)
    assert all(t["strict"] for t in provider.tools)

    provider.add_user_message("what's on my list?")
    reply = provider.generate()
    assert reply.text == "Let me check."
    assert reply.tool_calls == [ToolCall(id="toolu_1", name="list_tasks", args={})]

    provider.add_tool_results([ToolResult(call=reply.tool_calls[0], output="[]")])
    assert provider.messages[-1]["content"][0]["tool_use_id"] == "toolu_1"
