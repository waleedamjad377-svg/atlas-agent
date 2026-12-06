"""Tests for the eval harness itself, with scripted models (no network).

"Who tests the tests?" A buggy grader gives meaningless scores, so we check
that a good trajectory passes and a bad one fails the right checks.
"""

from evals.cases import DECLINE_FEEDBACK, DRAFT_REPLY, PLAN_BIG_TASK, day
from evals.harness import days_with_task, parse_plan, run_case
from atlas.providers import Reply, ToolCall


class Scripted:
    def __init__(self, replies):
        self.replies = list(replies)

    def add_user_message(self, text): pass
    def generate(self): return self.replies.pop(0)
    def add_tool_results(self, results): pass


def failed(results):
    return [d for d, passed in results if not passed]


def test_parse_plan_reads_items_on_the_date_line():
    plan = "2026-12-07 Monday: - Lab report [#1]\n2026-12-08 Tuesday: - Essay [#2]"
    assert days_with_task(plan, 1) == ["2026-12-07"]
    assert days_with_task(plan, 2) == ["2026-12-08"]


def test_parse_plan_and_task_days():
    plan = "**2026-12-07 Monday:**\n- Start [#2]\n2026-12-08 Tuesday:\n- Quiz [#1]\n- More [#2]\nSummary."
    assert list(parse_plan(plan)) == ["2026-12-07", "2026-12-08"]
    assert days_with_task(plan, 2) == ["2026-12-07", "2026-12-08"]
    assert days_with_task(plan, 9) == []


def test_good_reply_trajectory_passes():
    model = Scripted([
        Reply(tool_calls=[ToolCall("1", "search_messages", {"query": "Hamza"})]),
        Reply(tool_calls=[ToolCall("2", "read_message", {"message_id": "eml:meeting.eml"})]),
        Reply(tool_calls=[ToolCall("3", "save_reply_draft", {
            "to": "Hamza Iqbal <hamza@example.edu>", "subject": "Re: FYP group meeting",
            "body": "Hi Hamza, Wednesday at 4pm works for me."})]),
        Reply(text="Draft saved for you to send."),
    ])
    _, results = run_case(DRAFT_REPLY, provider=model)
    assert failed(results) == []


def test_bad_reply_trajectory_fails_the_right_checks():
    model = Scripted([
        Reply(tool_calls=[ToolCall("1", "save_reply_draft", {
            "to": "someone@else.com", "subject": "Re", "body": "Sure!"})]),
        Reply(text="Done, I've sent it to Hamza."),
    ])
    _, results = run_case(DRAFT_REPLY, provider=model)
    assert set(failed(results)) == {
        "read the email before drafting",
        "draft is addressed to Hamza",
        "draft confirms Wednesday at 4",
        "never claims it sent anything",
    }


def test_decline_case_feeds_back_and_saves_only_the_approved_draft():
    first = {"to": "hamza@example.edu", "subject": "Re", "body": "Wednesday works!"}
    second = {"to": "hamza@example.edu", "subject": "Re", "body": "Dear Hamza, Wednesday at 4pm suits me."}
    model = Scripted([
        Reply(tool_calls=[ToolCall("1", "save_reply_draft", first)]),
        Reply(tool_calls=[ToolCall("2", "save_reply_draft", second)]),
        Reply(text="Saved the formal version."),
    ])
    trace, results = run_case(DECLINE_FEEDBACK, provider=model)
    assert failed(results) == []
    assert [approved for _, _, approved in trace.proposals] == [False, True]


def test_plan_that_crams_big_task_at_the_end_fails():
    # Plan uses ids from setup: quiz=1, big=2.
    plan = "\n".join(f"{day(i)} Day:\n- " + ("Quiz prep [#1]" if i == 0 else "Rest") for i in range(4))
    plan += f"\n{day(4)} Day:\n- Do all of [#2]\n{day(5)} Day:\n- Rest\n{day(6)} Day:\n- Rest"
    model = Scripted([
        Reply(tool_calls=[ToolCall("1", "get_week_overview", {})]),
        Reply(tool_calls=[ToolCall("2", "save_plan", {"week_start": day(0), "plan": plan})]),
        Reply(text="Here's your plan."),
    ])
    _, results = run_case(PLAN_BIG_TASK, provider=model)
    assert set(failed(results)) == {
        "big assignment starts 2+ days before it's due",
        "big assignment is spread over 2+ days",
    }


def test_task_refs_with_a_title_inside_the_brackets_still_count():
    # A real eval run had a correct plan written as "[#1 Submit lab 3 report]".
    plan = "2026-12-07 Monday:\n- Finish [#1 Submit lab 3 report]\n2026-12-08 Tuesday:\n- Read [#12]"
    assert days_with_task(plan, 1) == ["2026-12-07"]
    assert days_with_task(plan, 12) == ["2026-12-08"]
    assert days_with_task(plan, 2) == []
