"""Slack messages via the Slack Web API, read-only.

Uses a *user* token (starts with xoxp-), because Slack's search API only
works for users, not bots. Atlas sees what you can see, and only reads.

Needed user-token scopes: search:read, channels:history, groups:history,
im:history, mpim:history, users:read.
"""

from datetime import datetime, timedelta, timezone

from .base import Message


class SlackSource:
    name = "slack"

    def __init__(self, client):
        self.client = client  # a slack_sdk.WebClient, or a fake in tests
        self._names: dict[str, str] = {}

    def search(self, query: str, since: datetime, limit: int) -> list[Message]:
        # Slack's "after:" is exclusive, so step back one day, then filter exactly.
        after = (since - timedelta(days=1)).date().isoformat()
        q = f"{query} after:{after}".strip()
        resp = self.client.search_messages(query=q, count=limit, sort="timestamp")
        found = []
        for m in resp["messages"]["matches"]:
            channel = m.get("channel", {})
            msg = Message(
                id=f"{channel.get('id')}/{m['ts']}",
                source=self.name,
                sender=m.get("username") or self._user_name(m.get("user")),
                title=f"#{channel.get('name', '?')}",
                date=_ts_to_datetime(m["ts"]),
                preview=m.get("text", ""),
            )
            if msg.date >= since:
                found.append(msg)
        return found

    def read(self, message_id: str) -> Message:
        channel, _, ts = message_id.partition("/")
        # conversations.replies returns the message plus its thread replies.
        resp = self.client.conversations_replies(channel=channel, ts=ts, limit=50)
        thread = resp["messages"]
        first = thread[0]
        lines = [f"{self._user_name(m.get('user'))}: {m.get('text', '')}" for m in thread]
        return Message(
            id=message_id,
            source=self.name,
            sender=self._user_name(first.get("user")),
            title=f"thread in {channel}",
            date=_ts_to_datetime(first["ts"]),
            preview=first.get("text", ""),
            body="\n".join(lines),
        )

    def _user_name(self, user_id: str | None) -> str:
        """Turn U012ABC into a display name (cached; falls back to the id)."""
        if not user_id:
            return "unknown"
        if user_id not in self._names:
            try:
                user = self.client.users_info(user=user_id)["user"]
                self._names[user_id] = user.get("real_name") or user.get("name") or user_id
            except Exception:
                self._names[user_id] = user_id
        return self._names[user_id]


def _ts_to_datetime(ts: str) -> datetime:
    # Slack timestamps are "seconds.microseconds" strings, and double as message ids.
    return datetime.fromtimestamp(float(ts), tz=timezone.utc)
