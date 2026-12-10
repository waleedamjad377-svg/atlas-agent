"""Gmail source tests: a fake Gmail client with canned JSON. No network, no Google account."""

import base64
from datetime import datetime, timedelta, timezone

import pytest

from atlas.sources import MessageHub
from atlas.sources.gmail import GmailClient, GmailSource, _body_text

NOW = datetime.now(timezone.utc)


def b64(text: str) -> str:
    """Encode like Gmail does: URL-safe base64 with the '=' padding removed."""
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def ms(dt: datetime) -> str:
    return str(int(dt.timestamp() * 1000))


def headers(sender, subject):
    return [{"name": "From", "value": sender}, {"name": "Subject", "value": subject}]


MESSAGES = {
    "m1": {"id": "m1", "internalDate": ms(NOW - timedelta(days=1)), "snippet": "Quiz 3 is on Monday &amp; covers ch. 4",
           "payload": {"mimeType": "multipart/alternative", "headers": headers("Dr. Khan <khan@lums.edu.pk>", "Quiz 3"),
                       "parts": [
                           {"mimeType": "text/plain", "body": {"data": b64("Quiz 3 is on Monday.\nCovers chapter 4.")}},
                           {"mimeType": "text/html", "body": {"data": b64("<p>Quiz 3 is on <b>Monday</b></p>")}},
                       ]}},
    "m2": {"id": "m2", "internalDate": ms(NOW - timedelta(hours=3)), "snippet": "Meeting at 5",
           "payload": {"mimeType": "multipart/mixed", "headers": headers("Sara <sara@gmail.com>", "Group meeting"),
                       "parts": [
                           {"mimeType": "text/html", "body": {"data": b64("<div>Meeting at <i>5pm</i> &amp; bring notes</div>")}},
                           {"mimeType": "text/plain", "filename": "notes.txt", "body": {"attachmentId": "A1"}},
                       ]}},
    # Older than the search window: Gmail's after: should exclude it, but we double-check.
    "old": {"id": "old", "internalDate": ms(NOW - timedelta(days=30)), "snippet": "old",
            "payload": {"mimeType": "text/plain", "headers": headers("x@y.com", "Old"), "body": {"data": b64("old")}}},
}


class FakeGmail:
    """Stands in for GmailClient: returns canned JSON and records requests."""

    def __init__(self, ids=("m1", "m2", "old")):
        self.ids = ids
        self.requests = []

    def get(self, path, params=None):
        self.requests.append((path, params))
        if path == "/messages":
            return {"messages": [{"id": i} for i in self.ids]} if self.ids else {}
        return MESSAGES[path.rsplit("/", 1)[1]]


def test_search_builds_gmail_query_and_returns_newest_first():
    fake = FakeGmail()
    since = NOW - timedelta(days=7)
    results = GmailSource(fake, base_query="label:LUMS").search("quiz", since, 10)

    q = fake.requests[0][1]["q"]
    assert q == f"label:LUMS after:{int(since.timestamp())} quiz"
    assert [m.title for m in results] == ["Group meeting", "Quiz 3"]  # "Old" filtered out
    assert results[1].preview == "Quiz 3 is on Monday & covers ch. 4"  # snippet un-escaped
    assert results[1].sender == "Dr. Khan <khan@lums.edu.pk>"
    # Search asks for headers only, never the body.
    assert all(p["format"] == "metadata" for path, p in fake.requests[1:])


def test_search_with_no_results():
    assert GmailSource(FakeGmail(ids=())).search("", NOW - timedelta(days=7), 10) == []


def test_read_prefers_plain_text():
    msg = GmailSource(FakeGmail()).read("m1")
    assert msg.body == "Quiz 3 is on Monday.\nCovers chapter 4."
    assert msg.source == "gmail" and msg.title == "Quiz 3"


def test_read_falls_back_to_html_and_skips_attachments():
    msg = GmailSource(FakeGmail()).read("m2")
    assert msg.body == "Meeting at 5pm & bring notes"


def test_body_text_handles_single_part_message():
    assert _body_text({"mimeType": "text/plain", "body": {"data": b64("hello")}}) == "hello"


def test_hub_routes_gmail_ids():
    hub = MessageHub([GmailSource(FakeGmail())])
    [first, _] = hub.search(days=7)
    assert first["id"] == "gmail:m2"
    assert hub.read("gmail:m1")["title"] == "Quiz 3"


def test_missing_credentials_file_gives_a_clear_error(tmp_path):
    pytest.importorskip("google_auth_oauthlib")
    client = GmailClient(tmp_path / "credentials.json", tmp_path / "token.json")
    with pytest.raises(RuntimeError, match="OAuth client file not found"):
        client.connect()


def test_gmail_is_off_when_no_credentials_file(monkeypatch, tmp_path):
    from atlas import config, sources
    monkeypatch.setattr(config, "GMAIL_CREDENTIALS", tmp_path / "missing.json")
    monkeypatch.setattr(config, "OUTLOOK_CLIENT_ID", "")
    monkeypatch.setattr(config, "SLACK_USER_TOKEN", "")
    monkeypatch.setattr(config, "EML_FOLDER", None)
    assert "gmail" not in sources.connect_sources(log=lambda *_: None).sources
