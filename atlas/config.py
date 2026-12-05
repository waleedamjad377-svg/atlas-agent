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

# Safety valve: the most model calls one user request may take.
# Stops a confused agent from looping forever (and using up your quota).
MAX_TURNS = 10
