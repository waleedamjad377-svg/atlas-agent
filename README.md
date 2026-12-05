# Atlas

A personal planning agent: it tracks tasks and deadlines, and (coming soon)
reads Gmail, plans the week and drafts replies, always asking for approval
before acting. It runs on **Google Gemini's free API tier** by default, with
Anthropic Claude as an optional provider.

## How it works

```
you ──► agent.py ──► Provider ──► Gemini or Claude
           ▲            (translates to/from each SDK)
           │
       tool results ◄── tools.py ──► db.py (SQLite)
```

| File | Role |
|---|---|
| `atlas/agent.py` | The agent loop: send history + tool specs to the model, run the tools it asks for, repeat until it answers. Knows nothing about any specific LLM. |
| `atlas/providers/base.py` | The provider interface and the neutral types (`ToolCall`, `ToolResult`, `Reply`). |
| `atlas/providers/gemini.py` | Gemini via the `google-genai` SDK (default). |
| `atlas/providers/claude.py` | Claude via the `anthropic` SDK (optional, paid). |
| `atlas/tools.py` | Tool specs (what the model sees) and the dispatcher that runs them. |
| `atlas/db.py` | Task storage in SQLite. No AI code here. |
| `atlas/config.py` | Settings from `.env`. |
| `atlas/__main__.py` | Command-line chat. |

## Setup (Windows / PowerShell)

1. Get a free Gemini API key at <https://aistudio.google.com/apikey>
   (sign in with Google → **Create API key**). No card needed.
2. Install and configure:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env   # then paste your key after GEMINI_API_KEY= in .env
python -m atlas
```

Try: `remind me to finish the OS assignment by Friday`, then `what's on my list?`.

The free tier has per-minute and per-day request limits (check yours at
<https://aistudio.google.com/rate-limit>). One message to Atlas can use 2–3
requests, because each tool round is a model call. If you hit the limit you'll
see a `429` error; wait a minute or until the next day.

### Switching models or providers

In `.env`:

- `ATLAS_MODEL=gemini-3.8-flash` for a stronger (but more rate-limited) Gemini model.
- `ATLAS_PROVIDER=claude` plus `ANTHROPIC_API_KEY=...` to use Claude (paid).

## Tests

```powershell
python -m pytest
```

The tests use fake clients, so they need no API key.
