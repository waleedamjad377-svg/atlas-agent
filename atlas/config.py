"""Settings, read once from the environment (and a local .env file).

Keeping config in one place means no other module touches os.environ,
and secrets never appear in code.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()  # copies values from .env into os.environ (if the file exists)

# Which LLM to use: "gemini" (free tier, default) or "claude" (paid API).
PROVIDER = os.getenv("ATLAS_PROVIDER", "gemini").lower()
# Leave unset to use the provider's default model (see providers/__init__.py).
MODEL = os.getenv("ATLAS_MODEL") or None
DB_PATH = Path(os.getenv("ATLAS_DB_PATH", "data/atlas.db"))

# Message sources. Each is optional: leave it blank to turn that source off.
OUTLOOK_CLIENT_ID = os.getenv("OUTLOOK_CLIENT_ID", "")
# "common" accepts both work/school and personal Microsoft accounts.
OUTLOOK_TENANT = os.getenv("OUTLOOK_TENANT", "common")
OUTLOOK_CACHE_PATH = Path("data/outlook_token_cache.json")  # git-ignored (data/)
SLACK_USER_TOKEN = os.getenv("SLACK_USER_TOKEN", "")
EML_FOLDER = Path(os.getenv("EML_FOLDER")) if os.getenv("EML_FOLDER") else None

# Safety valve: the most model calls one user request may take.
# Stops a confused agent from looping forever (and using up your quota).
MAX_TURNS = 10
