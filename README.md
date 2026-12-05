# Atlas

A personal planning agent built directly on the Claude API: it tracks tasks and
deadlines, and (coming soon) reads Gmail, plans the week and drafts replies,
always asking for approval before acting.

## How it works

```
you ──► agent.py ──► Claude API
           ▲   │       (decides: answer, or call a tool?)
           │   ▼
       tool results ◄── tools.py ──► db.py (SQLite)
```

| File | Role |
|---|---|
| `atlas/agent.py` | The agent loop: send history + tool schemas to Claude, run the tools it asks for, repeat until it answers. |
| `atlas/tools.py` | Tool schemas (what Claude sees) and the dispatcher that runs them. |
| `atlas/db.py` | Task storage in SQLite. No AI code here. |
| `atlas/config.py` | Settings from `.env`. |
| `atlas/__main__.py` | Command-line chat. |

## Setup (Windows / PowerShell)

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env   # then put your ANTHROPIC_API_KEY in .env
python -m atlas
```

Try: `remind me to finish the OS assignment by Friday`, then `what's on my list?`.

## Tests

```powershell
python -m pytest
```

The tests use a fake Claude client, so they need no API key.
