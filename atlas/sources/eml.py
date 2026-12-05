"""Emails saved as .eml files in a folder. No sign-in, no app registration.

The fallback if your university blocks Outlook API access: in Outlook on the
web, open an email -> "..." -> Download, save the .eml file into the folder,
and Atlas can read it. Also handy for demos and testing.
"""

from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
from email.utils import parsedate_to_datetime
from pathlib import Path

from .base import Message, html_to_text


class EmlFolderSource:
    name = "eml"

    def __init__(self, folder: Path | str):
        self.folder = Path(folder)

    def search(self, query: str, since: datetime, limit: int) -> list[Message]:
        found = []
        for path in self.folder.glob("*.eml"):
            msg = self._load(path, with_body=True)
            haystack = f"{msg.sender} {msg.title} {msg.body}".lower()
            if msg.date >= since and query.lower() in haystack:
                msg.body = ""  # search results carry only a preview
                found.append(msg)
        found.sort(key=lambda m: m.date, reverse=True)
        return found[:limit]

    def read(self, message_id: str) -> Message:
        path = self.folder / message_id
        # Refuse ids like "../secret.txt" that would escape the folder.
        if path.resolve().parent != self.folder.resolve() or not path.is_file():
            raise ValueError(f"No such email: {message_id}")
        return self._load(path, with_body=True)

    def _load(self, path: Path, with_body: bool) -> Message:
        with path.open("rb") as f:
            email = BytesParser(policy=policy.default).parse(f)
        part = email.get_body(preferencelist=("plain", "html"))
        body = ""
        if part is not None:
            body = part.get_content()
            if part.get_content_type() == "text/html":
                body = html_to_text(body)
        try:
            date = parsedate_to_datetime(email["date"])
            if date.tzinfo is None:
                date = date.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            date = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
        return Message(
            id=path.name,
            source=self.name,
            sender=str(email["from"] or "unknown"),
            title=str(email["subject"] or "(no subject)"),
            date=date,
            preview=" ".join(body.split())[:200],
            body=body.strip() if with_body else "",
        )
