"""Connect whichever message sources are configured in .env.

Each source is optional. Imports happen inside the function so a source's
library is only needed if you use that source.
"""

from .. import config
from .base import Message, MessageHub, MessageSource


def connect_sources(log=print) -> MessageHub:
    """Build a hub from config. A source that fails to connect is skipped, not fatal."""
    hub = MessageHub()

    if config.OUTLOOK_CLIENT_ID:
        try:
            from .outlook import GraphClient, OutlookSource
            graph = GraphClient(config.OUTLOOK_CLIENT_ID, config.OUTLOOK_TENANT, config.OUTLOOK_CACHE_PATH)
            graph.connect()  # may print a sign-in code the first time
            hub.add(OutlookSource(graph))
        except Exception as e:
            log(f"[outlook] not connected: {e}")

    if config.GMAIL_CREDENTIALS.exists():
        try:
            from .gmail import GmailClient, GmailSource
            gmail = GmailClient(config.GMAIL_CREDENTIALS, config.GMAIL_TOKEN_PATH)
            gmail.connect()  # may open your browser to sign in the first time
            hub.add(GmailSource(gmail, config.GMAIL_QUERY))
        except Exception as e:
            log(f"[gmail] not connected: {e}")

    if config.SLACK_USER_TOKEN:
        try:
            from slack_sdk import WebClient
            from .slack import SlackSource
            client = WebClient(token=config.SLACK_USER_TOKEN)
            client.auth_test()  # fails fast on a bad token
            hub.add(SlackSource(client))
        except Exception as e:
            log(f"[slack] not connected: {e}")

    if config.EML_FOLDER:
        from .eml import EmlFolderSource
        if config.EML_FOLDER.is_dir():
            hub.add(EmlFolderSource(config.EML_FOLDER))
        else:
            log(f"[eml] folder not found: {config.EML_FOLDER}")

    return hub


__all__ = ["Message", "MessageHub", "MessageSource", "connect_sources"]
