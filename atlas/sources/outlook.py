"""Outlook mail via Microsoft Graph, read-only (Mail.Read).

Two classes:
  GraphClient    handles sign-in (MSAL device-code flow) and HTTP requests.
  OutlookSource  turns Graph's JSON into neutral Message objects.
Splitting them lets the tests give OutlookSource a fake GraphClient.

Device-code flow: the app prints a short code; you open
https://microsoft.com/devicelogin in any browser, enter it and sign in.
The app never sees your password. The token is cached in data/ so you only
sign in again when it expires.
"""

from datetime import datetime
from pathlib import Path

import msal
import requests

from .base import Message, html_to_text

GRAPH = "https://graph.microsoft.com/v1.0"
SCOPES = ["Mail.Read"]  # read-only: Atlas can never send or delete mail
FIELDS = "id,subject,from,receivedDateTime,bodyPreview"


class GraphClient:
    def __init__(self, client_id: str, tenant: str, cache_path: Path):
        self.cache_path = cache_path
        self.cache = msal.SerializableTokenCache()
        if cache_path.exists():
            self.cache.deserialize(cache_path.read_text())
        self.app = msal.PublicClientApplication(
            client_id,
            authority=f"https://login.microsoftonline.com/{tenant}",
            token_cache=self.cache,
        )

    def connect(self) -> None:
        """Make sure we have a token, signing in interactively if needed."""
        self._token()

    def _token(self) -> str:
        accounts = self.app.get_accounts()
        result = self.app.acquire_token_silent(SCOPES, account=accounts[0]) if accounts else None
        if not result:
            flow = self.app.initiate_device_flow(scopes=SCOPES)
            if "user_code" not in flow:
                raise RuntimeError(f"Outlook sign-in failed to start: {flow.get('error_description')}")
            print(flow["message"])  # "To sign in, use a web browser to open ... and enter the code ..."
            result = self.app.acquire_token_by_device_flow(flow)  # waits until you finish
        if "access_token" not in result:
            raise RuntimeError(_explain_auth_error(result))
        if self.cache.has_state_changed:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.cache_path.write_text(self.cache.serialize())
        return result["access_token"]

    def get(self, path: str, params: dict | None = None, headers: dict | None = None) -> dict:
        resp = requests.get(
            GRAPH + path,
            params=params,
            headers={"Authorization": f"Bearer {self._token()}", **(headers or {})},
            timeout=30,
        )
        resp.raise_for_status()
        return resp.json()


def _explain_auth_error(result: dict) -> str:
    desc = result.get("error_description", result.get("error", "unknown error"))
    # AADSTS65001 / 90094 / 90095: the tenant wants an admin to approve the app.
    if any(code in desc for code in ("AADSTS65001", "AADSTS90094", "AADSTS90095")):
        return (
            "Your organization requires an administrator to approve this app "
            "before it can read your mail. See README: 'If your university blocks it'.\n"
            f"Details: {desc}"
        )
    return f"Outlook sign-in failed: {desc}"


class OutlookSource:
    name = "outlook"

    def __init__(self, graph):
        self.graph = graph  # a GraphClient, or a fake in tests

    def search(self, query: str, since: datetime, limit: int) -> list[Message]:
        if query:
            # $search is full-text, but Graph won't combine it with a date
            # $filter, so we filter dates ourselves afterwards.
            params = {"$search": f'"{query}"', "$top": limit, "$select": FIELDS}
        else:
            params = {
                "$filter": f"receivedDateTime ge {since.strftime('%Y-%m-%dT%H:%M:%SZ')}",
                "$orderby": "receivedDateTime desc",
                "$top": limit,
                "$select": FIELDS,
            }
        data = self.graph.get("/me/messages", params=params)
        messages = [self._to_message(m) for m in data.get("value", [])]
        return [m for m in messages if m.date >= since]

    def read(self, message_id: str) -> Message:
        data = self.graph.get(
            f"/me/messages/{message_id}",
            params={"$select": FIELDS + ",body"},
            headers={"Prefer": 'outlook.body-content-type="text"'},  # ask Graph for plain text
        )
        msg = self._to_message(data)
        body = data.get("body", {})
        content = body.get("content", "")
        msg.body = html_to_text(content) if body.get("contentType") == "html" else content.strip()
        return msg

    def _to_message(self, m: dict) -> Message:
        sender = m.get("from", {}).get("emailAddress", {})
        return Message(
            id=m["id"],
            source=self.name,
            sender=f"{sender.get('name', '')} <{sender.get('address', '')}>".strip(),
            title=m.get("subject") or "(no subject)",
            date=datetime.fromisoformat(m["receivedDateTime"].replace("Z", "+00:00")),
            preview=m.get("bodyPreview", ""),
        )
