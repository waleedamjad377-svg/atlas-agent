"""The web app backend (FastAPI).  Run:  python -m atlas.web  ->  http://127.0.0.1:8000

The API is a thin layer over the same Agent the CLI uses. Two kinds of routes:

  Agent routes (go through the model):
    POST /api/chat      {message}             -> "done" with a reply, or "needs_approval"
    POST /api/approve   {approved, feedback}  -> resumes the paused agent, same answers
    POST /api/reset                           -> start a new conversation

  Data routes (plain database reads/writes, no model involved):
    GET  /api/status, /api/tasks, /api/plan, /api/drafts, /api/preferences
    POST /api/tasks/{id}/complete
    POST /api/preferences {text}, DELETE /api/preferences/{id}
      (you typed these yourself, so they don't need the approval gate)

The approval gate across HTTP: when the agent wants to save something, run()
pauses (see Agent.run). We keep that paused generator in the Session, send the
proposal to the browser, and resume it when POST /api/approve arrives.

Security: there is no login, so the server only listens on 127.0.0.1 (your own
computer). Don't change that to 0.0.0.0 without adding authentication.
"""

import os
import threading
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config
from .agent import Agent
from .db import TaskStore
from .sources import MessageHub, connect_sources

STATIC = Path(__file__).parent / "static"


class ChatIn(BaseModel):
    message: str


class ApprovalIn(BaseModel):
    approved: bool
    feedback: str = ""


class PreferenceIn(BaseModel):
    text: str


class Session:
    """One conversation with Atlas, plus the agent loop if it's paused for approval."""

    def __init__(self, make_agent):
        self.make_agent = make_agent
        self.reset()

    def reset(self):
        self.agent = self.make_agent()
        self.paused = None  # the agent's run() generator, while it waits for approval
        self.tools: list[dict] = []

    def start(self, message: str) -> dict:
        if self.paused:
            raise HTTPException(409, "Atlas is waiting for your approval first.")
        self.tools = []
        steps = self.agent.run(message, on_tool_call=lambda n, a: self.tools.append({"name": n, "args": a}))
        return self._advance(steps, lambda: next(steps))

    def answer(self, approved: bool, feedback: str) -> dict:
        if not self.paused:
            raise HTTPException(409, "Nothing is waiting for approval.")
        steps, self.paused, self.tools = self.paused, None, []
        return self._advance(steps, lambda: steps.send((approved, feedback)))

    def _advance(self, steps, step) -> dict:
        """Run the agent until it finishes or pauses again, and describe the result."""
        try:
            request = step()
        except StopIteration as done:
            return {"status": "done", "reply": done.value, "tools": self.tools}
        except Exception as e:  # model/network errors: report them, and start a fresh conversation
            self.reset()
            raise HTTPException(502, f"{type(e).__name__}: {e}")
        self.paused = steps
        return {
            "status": "needs_approval",
            "approval": {"tool": request.call.name, "args": request.call.args},
            "tools": self.tools,
        }


def create_app(store: TaskStore, hub: MessageHub, make_agent=None) -> FastAPI:
    """Build the app. Tests pass make_agent with a fake model."""
    make_agent = make_agent or (lambda: Agent(store, hub=hub))
    session = Session(make_agent)
    lock = threading.Lock()  # one request at a time: simple and safe for a single user
    app = FastAPI(title="Atlas")

    @app.post("/api/chat")
    def chat(body: ChatIn):
        if not body.message.strip():
            raise HTTPException(400, "Empty message.")
        with lock:
            return session.start(body.message.strip())

    @app.post("/api/approve")
    def approve(body: ApprovalIn):
        with lock:
            return session.answer(body.approved, body.feedback.strip())

    @app.post("/api/reset")
    def reset():
        with lock:
            session.reset()
            return {"ok": True}

    @app.get("/api/status")
    def status():
        return {
            "provider": config.PROVIDER,
            "sources": list(hub.sources),
            "user_name": config.USER_NAME,
            "waiting_for_approval": session.paused is not None,
        }

    @app.get("/api/tasks")
    def tasks(include_done: bool = False):
        with lock:
            return store.list(include_done=include_done)

    @app.post("/api/tasks/{task_id}/complete")
    def complete(task_id: int):
        with lock:
            try:
                return store.complete(task_id)
            except ValueError as e:
                raise HTTPException(404, str(e))

    @app.get("/api/plan")
    def plan():
        with lock:
            return store.latest_plan()

    @app.get("/api/drafts")
    def drafts():
        with lock:
            return store.list_drafts()

    @app.get("/api/preferences")
    def preferences():
        with lock:
            return store.list_preferences()

    @app.post("/api/preferences")
    def add_preference(body: PreferenceIn):
        with lock:
            try:
                return store.add_preference(body.text)
            except ValueError as e:
                raise HTTPException(400, str(e))

    @app.delete("/api/preferences/{preference_id}")
    def delete_preference(preference_id: int):
        with lock:
            try:
                return store.delete_preference(preference_id)
            except ValueError as e:
                raise HTTPException(404, str(e))

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    return app


def main() -> None:
    import uvicorn

    hub = connect_sources()  # Outlook may print a sign-in code here the first time
    store = TaskStore(config.DB_PATH)
    app = create_app(store, hub)
    port = int(os.getenv("ATLAS_PORT", "8000"))
    print(f"Atlas web app: http://127.0.0.1:{port}  (sources: {', '.join(hub.sources) or 'none'})")
    uvicorn.run(app, host="127.0.0.1", port=port)


if __name__ == "__main__":
    main()
