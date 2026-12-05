"""Settings, read once from the environment (and a local .env file).

Keeping config in one place means no other module touches os.environ,
and secrets never appear in code.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()  # copies values from .env into os.environ (if the file exists)

MODEL = os.getenv("ATLAS_MODEL", "claude-opus-5-5")
DB_PATH = Path(os.getenv("ATLAS_DB_PATH", "data/atlas.db"))

# Safety valve: the most tool-call rounds one user request may take.
# Stops a confused agent from looping forever (and spending money).
MAX_TURNS = 10
