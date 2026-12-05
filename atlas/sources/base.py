"""The message-source interface: one shape for Outlook, Slack, or anything else.

Same idea as providers/base.py. Outlook and Slack have very different APIs,
but the agent only needs two things from a source: "find messages" and
"read one message". Each source translates its API into the neutral
`Message` type, and the MessageHub combines all sources behind two tools.
"""

import html
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Protocol

MAX_BODY_CHARS = 4000  # keep long emails from flooding the model's context


@dataclass
class Message:
    id: str          # unique within its source, e.g. a Graph id or "C123/1712.0001"
    source: str      # "outlook", "slack", "eml"
    sender: str
    title: str       # email subject, or "#channel" for Slack
    date: datetime   # timezone-aware
    preview: str     # short snippet
    body: str = ""   # full text; only filled in by read()

    def to_dict(self, full: bool = False) -> dict:
        d = {
            "id": f"{self.source}:{self.id}",  # the hub routes read() by this prefix
            "source": self.source,
            "from": self.sender,
            "title": self.title,
            "date": self.date.isoformat(timespec="minutes"),
        }
        if full:
            d["body"] = self.body[:MAX_BODY_CHARS]
        else:
            d["preview"] = self.preview[:200]
        return d


class MessageSource(Protocol):
    name: str

    def search(self, query: str, since: datetime, limit: int) -> list[Message]: ...

    def read(self, message_id: str) -> Message: ...


class MessageHub:
    """All connected sources, searched and read through one interface."""

    def __init__(self, sources: list[MessageSource] | None = None):
        self.sources = {s.name: s for s in sources or []}

    def add(self, source: MessageSource) -> None:
        self.sources[source.name] = source

    def search(self, query: str = "", days: int = 7, source: str | None = None, limit: int = 10) -> list[dict]:
        days, limit = int(days), int(limit)  # some models send 7.0 instead of 7
        since = datetime.now(timezone.utc) - timedelta(days=days)
        names = [source] if source else list(self.sources)
        found: list[Message] = []
        for name in names:
            if name not in self.sources:
                raise ValueError(f"Unknown source {name!r}. Connected: {', '.join(self.sources)}")
            found += self.sources[name].search(query, since, limit)
        found.sort(key=lambda m: m.date, reverse=True)  # newest first, across sources
        return [m.to_dict() for m in found[:limit]]

    def read(self, message_id: str) -> dict:
        name, _, local_id = message_id.partition(":")
        if name not in self.sources or not local_id:
            raise ValueError(f"Bad message id {message_id!r}; use an id from search_messages.")
        return self.sources[name].read(local_id).to_dict(full=True)


def html_to_text(raw: str) -> str:
    """Crude HTML -> text. Good enough for the model to read an email."""
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw)
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>", "\n", text)
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n\n", text)).strip()
