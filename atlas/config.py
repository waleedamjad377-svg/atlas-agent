"""Settings, read once from the environment (and a local .env file).

Keeping config in one place means no other module touches os.environ,
and secrets never appear in code.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

# The project folder (the one containing .env), found from this file's location,
# so Atlas works no matter which folder you start it from.
ROOT = Path(__file__).resolve().parent.parent

load_dotenv(ROOT / ".env")  # copies values from .env into os.environ (if the file exists)


def _path(value: str) -> Path:
    """Relative paths in settings mean 'relative to the project folder'."""
    p = Path(value).expanduser()
    return p if p.is_absolute() else ROOT / p


# Which LLM to use: "gemini" (free tier, default) or "claude" (paid API).
PROVIDER = os.getenv("ATLAS_PROVIDER", "gemini").lower()
# Leave unset to use the provider's default model (see providers/__init__.py).
MODEL = os.getenv("ATLAS_MODEL") or None
# Your name, used to sign reply drafts. Optional.
USER_NAME = os.getenv("ATLAS_USER_NAME", "").strip() or None
DB_PATH = _path(os.getenv("ATLAS_DB_PATH", "data/atlas.db"))

# Message sources. Each is optional: leave it blank to turn that source off.
OUTLOOK_CLIENT_ID = os.getenv("OUTLOOK_CLIENT_ID", "")
# "common" accepts both work/school and personal Microsoft accounts.
OUTLOOK_TENANT = os.getenv("OUTLOOK_TENANT", "common")
OUTLOOK_CACHE_PATH = _path("data/outlook_token_cache.json")  # git-ignored (data/)
# Gmail: the OAuth client file downloaded from Google Cloud. Gmail is on when it exists.
GMAIL_CREDENTIALS = _path(os.getenv("GMAIL_CREDENTIALS", "credentials.json"))  # git-ignored
GMAIL_TOKEN_PATH = _path("data/gmail_token.json")  # git-ignored (data/)
# Gmail search terms added to every search, e.g. "label:LUMS" to read only forwarded uni mail.
GMAIL_QUERY = os.getenv("GMAIL_QUERY", "-category:promotions -category:social")
SLACK_USER_TOKEN = os.getenv("SLACK_USER_TOKEN", "")
EML_FOLDER = _path(os.getenv("EML_FOLDER")) if os.getenv("EML_FOLDER") else None

# Safety valve: the most model calls one user request may take.
# Stops a confused agent from looping forever (and using up your quota).
MAX_TURNS = 10
