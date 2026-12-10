"""Gmail via the Gmail API, read-only (gmail.readonly).

Two classes, the same split as outlook.py:
  GmailClient  handles sign-in (OAuth "installed app" flow) and HTTP requests.
  GmailSource  turns Gmail's JSON into neutral Message objects.
Tests give GmailSource a fake client, so they need no network or Google account.

How sign-in works (OAuth 2.0 for desktop apps):
  1. credentials.json identifies *your app* (the OAuth client you created in
     your own Google Cloud project). It is not your password.
  2. The first time, Atlas opens your browser on Google's consent page. You
     sign in there and allow "Read your email". Atlas never sees your password.
  3. Google redirects to a tiny one-shot web server Atlas runs on 127.0.0.1,
     handing over a code that Atlas swaps for an access token (valid ~1 hour)
     and a refresh token (used to get new access tokens without asking you).
  4. Both are saved to data/gmail_token.json (git-ignored). Later runs reuse
     them silently.

While your app is in "Testing" mode, Google expires the refresh token after
7 days, so about once a week the browser opens again for one click. Atlas
handles that automatically.
"""

import base64
import html
from datetime import datetime, timezone
from pathlib import Path

import requests

from .base import Message, html_to_text

API = "https://gmail.googleapis.com/gmail/v1/users/me"
SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]  # read-only: Atlas can never send or delete mail


class GmailClient:
    def __init__(self, credentials_path: Path, token_path: Path):
        self.credentials_path = credentials_path
        self.token_path = token_path
        self.creds = None

    def connect(self) -> None:
        """Make sure we have a valid token, opening the browser to sign in if needed."""
        # Imported here so the rest of Atlas (and the tests) work without these libraries.
        from google.auth.exceptions import RefreshError
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials

        creds = None
        if self.token_path.exists():
            creds = Credentials.from_authorized_user_file(str(self.token_path), SCOPES)
        if creds and creds.valid:
            self.creds = creds
            return
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())  # swap the refresh token for a new access token
            except RefreshError:
                creds = None  # refresh token expired or revoked (e.g. the 7-day Testing limit)
        if not creds or not creds.valid:
            creds = self._sign_in()
        self.token_path.parent.mkdir(parents=True, exist_ok=True)
        self.token_path.write_text(creds.to_json())
        self.creds = creds

    def _sign_in(self):
        from google_auth_oauthlib.flow import InstalledAppFlow

        if not self.credentials_path.exists():
            raise RuntimeError(
                f"Gmail OAuth client file not found: {self.credentials_path}. "
                "Download it from Google Cloud (see README: 'Gmail')."
            )
        flow = InstalledAppFlow.from_client_secrets_file(str(self.credentials_path), SCOPES)
        print("[gmail] Opening your browser to sign in to Google...")
        # port=0: pick any free port for the one-shot redirect server.
        return flow.run_local_server(port=0, open_browser=True)

    def get(self, path: str, params=None) -> dict:
        from google.auth.transport.requests import Request

        if self.creds is None:
            self.connect()
        elif not self.creds.valid:
            self.creds.refresh(Request())  # access tokens last ~1 hour; Atlas may run longer
        resp = requests.get(
            API + path,
            params=params,
            headers={"Authorization": f"Bearer {self.creds.token}"},
            timeout=30,
        )
        resp.raise_for_status()
        return resp.json()


class GmailSource:
    name = "gmail"

    def __init__(self, client, base_query: str = ""):
        self.client = client          # a GmailClient, or a fake in tests
        self.base_query = base_query  # always added to searches, e.g. "label:LUMS"

    def search(self, query: str, since: datetime, limit: int) -> list[Message]:
        # Gmail search syntax, same as the Gmail search box. after: takes Unix seconds.
        q = " ".join(p for p in (self.base_query, f"after:{int(since.timestamp())}", query) if p)
        data = self.client.get("/messages", params={"q": q, "maxResults": limit})
        # The list call returns only ids, so fetch the headers of each one.
        # format=metadata skips the body: small and fast.
        messages = []
        for ref in data.get("messages", []):
            m = self.client.get(
                f"/messages/{ref['id']}",
                params={"format": "metadata", "metadataHeaders": ["From", "Subject"]},
            )
            messages.append(self._to_message(m))
        messages = [m for m in messages if m.date >= since]
        messages.sort(key=lambda m: m.date, reverse=True)
        return messages[:limit]

    def read(self, message_id: str) -> Message:
        data = self.client.get(f"/messages/{message_id}", params={"format": "full"})
        msg = self._to_message(data)
        msg.body = _body_text(data.get("payload", {}))
        return msg

    def _to_message(self, m: dict) -> Message:
        headers = {h["name"].lower(): h["value"] for h in m.get("payload", {}).get("headers", [])}
        return Message(
            id=m["id"],
            source=self.name,
            sender=headers.get("from", "unknown"),
            title=headers.get("subject") or "(no subject)",
            # internalDate: when Gmail received it, in milliseconds since 1970 (UTC).
            date=datetime.fromtimestamp(int(m["internalDate"]) / 1000, tz=timezone.utc),
            preview=html.unescape(m.get("snippet", "")),  # Gmail sends snippets HTML-escaped
        )


def _body_text(payload: dict) -> str:
    """Find the text in a Gmail message.

    An email is a tree of MIME parts, e.g. multipart/alternative holding a
    text/plain and a text/html version of the same text. Prefer plain text;
    fall back to HTML converted to text.
    """
    plain, htm = [], []

    def walk(part: dict) -> None:
        mime = part.get("mimeType", "")
        data = part.get("body", {}).get("data")
        if data and not part.get("filename"):  # skip attachments
            # Gmail uses URL-safe base64, sometimes without padding.
            text = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace")
            if mime == "text/plain":
                plain.append(text)
            elif mime == "text/html":
                htm.append(text)
        for child in part.get("parts", []):
            walk(child)

    walk(payload)
    if plain:
        return "\n".join(plain).strip()
    return html_to_text("\n".join(htm))
