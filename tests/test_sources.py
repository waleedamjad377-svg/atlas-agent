"""Message-source tests: fake Outlook/Slack clients, real .eml files. No network."""

from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import format_datetime

import pytest

from atlas.agent import Agent
from atlas.db import TaskStore
from atlas.providers import Reply, ToolCall
from atlas.sources import MessageHub
from atlas.sources.eml import EmlFolderSource
from atlas.sources.outlook import OutlookSource, _explain_auth_error
from atlas.sources.slack import SlackSource
from atlas.tools import make_handlers, tool_specs

NOW = datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


# --- Fakes -------------------------------------------------------------------

class FakeGraph:
    """Stands in for GraphClient: returns canned JSON and records requests."""

    def __init__(self):
        self.requests = []

    def get(self, path, params=None, headers=None):
        self.requests.append((path, params, headers))
        if path == "/me/messages":
            return {"value": [
                {"id": "AAA", "subject": "Lab 4 due Friday", "receivedDateTime": iso(NOW - timedelta(days=1)),
                 "from": {"emailAddress": {"name": "Dr. Khan", "address": "khan@uni.edu"}},
                 "bodyPreview": "Submit lab 4 by Friday"},
                {"id": "OLD", "subject": "Old news", "receivedDateTime": iso(NOW - timedelta(days=30)),
                 "from": {"emailAddress": {"name": "X", "address": "x@uni.edu"}}, "bodyPreview": "..."},
            ]}
        return {"id": "AAA", "subject": "Lab 4 due Friday", "receivedDateTime": iso(NOW),
                "from": {"emailAddress": {"name": "Dr. Khan", "address": "khan@uni.edu"}},
                "bodyPreview": "", "body": {"contentType": "html", "content": "<p>Due <b>Friday</b>&amp; graded</p>"}}


class FakeSlack:
    def search_messages(self, query, count, sort):
        self.query = query
        return {"messages": {"matches": [
            {"ts": f"{(NOW - timedelta(hours=2)).timestamp():.6f}", "channel": {"id": "C1", "name": "cs101"},
             "username": "ta_ali", "text": "Quiz moved to Monday"},
        ]}}

    def conversations_replies(self, channel, ts, limit):
        return {"messages": [
            {"ts": ts, "user": "U1", "text": "Quiz moved to Monday"},
            {"ts": ts, "user": "U2", "text": "Which room?"},
        ]}

    def users_info(self, user):
        return {"user": {"real_name": {"U1": "Ali", "U2": "Sara"}[user]}}


def write_eml(folder, name, subject, body, when):
    msg = EmailMessage()
    msg["From"] = "Prof. Lee <lee@uni.edu>"
    msg["Subject"] = subject
    msg["Date"] = format_datetime(when)
    msg.set_content(body)
    (folder / name).write_bytes(bytes(msg))


@pytest.fixture
def eml(tmp_path):
    write_eml(tmp_path, "a.eml", "Essay deadline", "The essay is due 2026-12-12.", NOW - timedelta(days=2))
    write_eml(tmp_path, "b.eml", "Old deadline", "This was due last month.", NOW - timedelta(days=40))
    return EmlFolderSource(tmp_path)


# --- Outlook -----------------------------------------------------------------

def test_outlook_search_filters_by_date():
    graph = FakeGraph()
    results = OutlookSource(graph).search("", NOW - timedelta(days=7), 10)
    assert [m.title for m in results] == ["Lab 4 due Friday"]
    _, params, _ = graph.requests[0]
    assert "$filter" in params and "$search" not in params


def test_outlook_search_with_query_uses_full_text_search():
    graph = FakeGraph()
    OutlookSource(graph).search("lab", NOW - timedelta(days=7), 5)
    assert graph.requests[0][1]["$search"] == '"lab"'


def test_outlook_read_converts_html_body():
    msg = OutlookSource(FakeGraph()).read("AAA")
    assert msg.body == "Due Friday & graded"
    assert msg.sender == "Dr. Khan <khan@uni.edu>"


def test_outlook_admin_consent_error_is_explained():
    text = _explain_auth_error({"error_description": "AADSTS65001: The user or administrator has not consented"})
    assert "administrator to approve" in text


# --- Slack -------------------------------------------------------------------

def test_slack_search_and_read_thread():
    fake = FakeSlack()
    source = SlackSource(fake)
    [msg] = source.search("quiz", NOW - timedelta(days=7), 10)
    assert "after:" in fake.query and msg.title == "#cs101"

    thread = source.read(msg.id)
    assert thread.body == "Ali: Quiz moved to Monday\nSara: Which room?"


# --- .eml folder -------------------------------------------------------------

def test_eml_search_and_read(eml):
    [found] = eml.search("deadline", NOW - timedelta(days=7), 10)  # old one is filtered out
    assert found.title == "Essay deadline" and found.body == ""
    assert "2026-12-12" in eml.read(found.id).body


def test_eml_rejects_paths_outside_folder(eml):
    with pytest.raises(ValueError):
        eml.read("../secrets.txt")


# --- Hub and tools -----------------------------------------------------------

def test_hub_merges_sources_newest_first_and_routes_reads(eml):
    hub = MessageHub([eml, SlackSource(FakeSlack()), OutlookSource(FakeGraph())])
    results = hub.search(days=7)
    assert [r["source"] for r in results] == ["slack", "outlook", "eml"]
    assert hub.read(results[2]["id"])["title"] == "Essay deadline"
    with pytest.raises(ValueError):
        hub.read("nosuchsource:123")


def test_message_tools_only_appear_when_a_source_is_connected(eml):
    assert "search_messages" not in [t["name"] for t in tool_specs(MessageHub())]
    names = [t["name"] for t in tool_specs(MessageHub([eml]))]
    assert {"search_messages", "read_message"} <= set(names)


def test_agent_turns_an_email_into_a_task(eml):
    """The full chain: search -> read -> add_task, driven by a scripted model."""

    class Scripted:
        def __init__(self):
            self.replies = [
                Reply(tool_calls=[ToolCall("1", "search_messages", {"query": "deadline"})]),
                Reply(tool_calls=[ToolCall("2", "read_message", {"message_id": "eml:a.eml"})]),
                Reply(tool_calls=[ToolCall("3", "add_task", {"title": "Write essay", "due_date": "2026-12-12"})]),
                Reply(text="Added 'Write essay' (from Prof. Lee's email)."),
            ]
            self.results = []

        def add_user_message(self, text): pass
        def generate(self): return self.replies.pop(0)
        def add_tool_results(self, results): self.results += results

    store, model = TaskStore(":memory:"), Scripted()
    agent = Agent(store, provider=model, hub=MessageHub([eml]))
    agent.ask("any deadlines in my email?")

    assert not any(r.is_error for r in model.results)
    assert store.list()[0]["due_date"] == "2026-12-12"


def test_system_prompt_says_when_no_source_is_connected(eml):
    from atlas.agent import system_prompt
    assert "No message sources are connected" in system_prompt(MessageHub())
    assert "No message sources are connected" not in system_prompt(MessageHub([eml]))
