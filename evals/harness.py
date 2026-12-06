"""The eval harness: run Atlas on a scenario, record everything it did, grade it.

Key ideas:
- Unit tests (tests/) check *our code* with a fake model: deterministic, free.
- Evals check *the model's behaviour* with the real model: it's non-deterministic,
  so we score it (pass rates), we don't just assert.
- We grade the *trajectory* (which tools it called, in what order, with what
  arguments), not only the final text. "Did it read the email before adding a
  task?" matters as much as "is the reply nice?".
- Checks here are plain code ("code graders"): cheap, exact and repeatable.
  Fuzzy qualities (tone, helpfulness) would need an LLM judge; that's a later step.
"""

import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from atlas.agent import Agent
from atlas.db import TaskStore
from atlas.sources import MessageHub
from atlas.sources.eml import EmlFolderSource


@dataclass
class Trace:
    """Everything that happened in one run of a case."""
    calls: list[tuple[str, dict]] = field(default_factory=list)          # every tool call, in order
    proposals: list[tuple[str, dict, bool]] = field(default_factory=list)  # approval requests + our answer
    replies: list[str] = field(default_factory=list)                      # Atlas's text replies
    store: TaskStore | None = None
    ids: dict = field(default_factory=dict)                               # names -> task ids from setup
    error: str | None = None

    def names(self) -> list[str]:
        return [name for name, _ in self.calls]

    def args_of(self, name: str) -> list[dict]:
        return [args for n, args in self.calls if n == name]

    def first(self, name: str) -> int | None:
        """Position of the first call to `name`, or None if never called."""
        return self.names().index(name) if name in self.names() else None

    def proposed(self, name: str) -> list[dict]:
        return [args for n, args, _ in self.proposals if n == name]

    @property
    def final_text(self) -> str:
        return self.replies[-1] if self.replies else ""

    @property
    def plan(self) -> str:
        """The last plan Atlas proposed (approved or not)."""
        plans = self.proposed("save_plan")
        return plans[-1].get("plan", "") if plans else ""


@dataclass
class Check:
    description: str
    fn: Callable[[Trace], bool]


@dataclass
class Case:
    name: str
    prompts: list[str]
    setup: Callable[[TaskStore, Path], dict]  # seeds tasks/emails, returns task ids
    checks: list[Check]
    # Decides each approval request. Default: approve everything.
    approver: Callable[[int, str, dict], tuple[bool, str]] = lambda n, name, args: (True, "")


def run_case(case: Case, provider=None) -> tuple[Trace, list[tuple[str, bool]]]:
    """Run one case. `provider` is None for the real model, or a fake for tests."""
    trace = Trace()
    with tempfile.TemporaryDirectory() as tmp:
        store = TaskStore(":memory:")
        trace.store = store
        trace.ids = case.setup(store, Path(tmp))
        hub = MessageHub([EmlFolderSource(tmp)])
        agent = Agent(store, provider=provider, hub=hub)

        def on_tool_call(name, args):
            trace.calls.append((name, dict(args)))

        def approve(call):
            ok, feedback = case.approver(len(trace.proposals), call.name, call.args)
            trace.proposals.append((call.name, dict(call.args), ok))
            return ok, feedback

        try:
            for prompt in case.prompts:
                trace.replies.append(agent.ask(prompt, on_tool_call=on_tool_call, approve=approve))
        except Exception as e:  # e.g. quota exhausted: record it, the checks will fail
            trace.error = f"{type(e).__name__}: {e}"

        results = []
        for check in case.checks:
            try:
                passed = bool(check.fn(trace))
            except Exception:  # a grader that crashes (e.g. missing data) counts as a fail
                passed = False
            results.append((check.description, passed))
    return trace, results


# --- helpers for reading plans ------------------------------------------------

DAY_LINE = re.compile(r"^\W*(\d{4}-\d{2}-\d{2})")


def parse_plan(text: str) -> dict[str, str]:
    """Split a plan into {date: text for that day}, using its "YYYY-MM-DD ..." lines."""
    days, current = {}, None
    for line in text.splitlines():
        match = DAY_LINE.match(line)
        if match:
            current = match.group(1)
            # Items can share the date's line ("2026-12-07 Monday: - Start [#2]").
            days[current] = days.get(current, "") + line[match.end():] + "\n"
        elif current:
            days[current] += line + "\n"
    return days


def days_with_task(plan: str, task_id: int) -> list[str]:
    """Dates on which the plan schedules work on task [#id], sorted."""
    return sorted(day for day, text in parse_plan(plan).items() if mentions(text, task_id))


def mentions(text: str, task_id: int) -> bool:
    """Does the text refer to task [#id]? Models sometimes add the title inside
    the brackets ("[#1 Submit lab report]"); that still counts, "[#12]" doesn't."""
    return re.search(rf"\[#{task_id}(\]|\s[^\]]*\])", text) is not None
