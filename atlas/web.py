"""The web app backend (FastAPI).  Run:  python -m atlas.web  ->  http://127.0.0.1:8000

The API is a thin layer over the same Agent the CLI uses. Two kinds of routes:

  Agent routes (go through the model):
    POST /api/chat      {message}             -> "done" with a reply, or "needs_approval"
    POST /api/approve   {approved, feedback}  -> resumes the paused agent, same answers
    POST /api/chat/stream, /api/approve/stream -> the same, streamed live as NDJSON
    POST /api/reset                           -> start a new conversation

  Data routes (plain database reads/writes, no model involved):
    GET  /api/status, /api/tasks, /api/plan, /api/drafts, /api/preferences
    POST /api/tasks/{id}/complete
    DELETE /api/plan, /api/drafts/{id}
    POST /api/preferences {text}, DELETE /api/preferences/{id}
      (you typed these yourself, so they don't need the approval gate)

The approval gate across HTTP: when the agent wants to save something, run()
pauses (see Agent.run). We keep that paused generator in the Session, send the
proposal to the browser, and resume it when POST /api/approve arrives.

Security: there is no login, so the server only listens on 127.0.0.1 (your own
computer). Don't change that to 0.0.0.0 without adding authentication.
"""

import json
import os
import queue
import threading
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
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


def summarize(name: str, output: str, is_error: bool) -> str:
    """One short line about a tool's result, for the activity panel.
    (The full output can be long, and the user doesn't need all of it.)"""
    if is_error:
        return output[:120]
    if output.startswith("The user declined"):
        return "You said no, nothing saved"
    try:
        data = json.loads(output)
    except ValueError:
        return ""
    if isinstance(data, list):
        return f"{len(data)} found"
    if isinstance(data, dict):
        if data.get("saved"):
            return "Saved"
        if "days" in data:  # the week overview
            due = sum(len(d["due"]) for d in data["days"].values())
            return f"{due} due this week, {len(data.get('overdue', []))} overdue"
        if "title" in data:  # a task
            return data["title"]
        if "subject" in data:  # a message
            return data["subject"]
    return ""


def event_for_ui(kind: str, data: dict) -> dict:
    """Turn an agent event into what the page needs (no raw tool outputs)."""
    if kind == "tool_done":
        return {"type": kind, "name": data["name"], "ok": not data["is_error"],
                "summary": summarize(data["name"], data["output"], data["is_error"])}
    return {"type": kind, **data}


def stream(work) -> StreamingResponse:
    """Run work(emit) in a background thread and send each event as it happens.

    The format is NDJSON: one JSON object per line. The page reads the response
    body piece by piece and handles each line as soon as it arrives. A queue
    connects the two threads: the agent puts events in, this generator takes
    them out and sends them. The last line is the result, like the JSON routes'.
    """
    events: queue.Queue = queue.Queue()

    def worker():
        try:
            events.put({"type": "result", **work(events.put)})
        except HTTPException as e:
            events.put({"type": "error", "status": e.status_code, "detail": e.detail})
        finally:
            events.put(None)  # "no more events"

    threading.Thread(target=worker, daemon=True).start()

    def lines():
        while (event := events.get()) is not None:
            yield json.dumps(event) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson")


class Session:
    """One conversation with Atlas, plus the agent loop if it's paused for approval."""

    def __init__(self, make_agent):
        self.make_agent = make_agent
        self.reset()

    def reset(self):
        self.agent = self.make_agent()
        self.paused = None  # the agent's run() generator, while it waits for approval
        self.tools: list[dict] = []
        self.emit = None    # where live events go during the current request, if anyone listens

    def _on_event(self, kind: str, data: dict):
        # The run() generator keeps this callback for its whole life, across the
        # approval pause, so it looks up self.emit each time: after a pause, events
        # go to whichever request resumed it.
        if self.emit:
            self.emit(event_for_ui(kind, data))

    def start(self, message: str, emit=None) -> dict:
        if self.paused:
            raise HTTPException(409, "Atlas is waiting for your approval first.")
        self.tools, self.emit = [], emit
        steps = self.agent.run(
            message,
            on_tool_call=lambda n, a: self.tools.append({"name": n, "args": a}),
            on_event=self._on_event,
        )
        return self._advance(steps, lambda: next(steps))

    def answer(self, approved: bool, feedback: str, emit=None) -> dict:
        if not self.paused:
            raise HTTPException(409, "Nothing is waiting for approval.")
        steps, self.paused, self.tools, self.emit = self.paused, None, [], emit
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

    # Streaming versions: same answers, but each step is sent the moment it happens.
    @app.post("/api/chat/stream")
    def chat_stream(body: ChatIn):
        if not body.message.strip():
            raise HTTPException(400, "Empty message.")

        def work(emit):
            with lock:
                return session.start(body.message.strip(), emit=emit)
        return stream(work)

    @app.post("/api/approve/stream")
    def approve_stream(body: ApprovalIn):
        def work(emit):
            with lock:
                return session.answer(body.approved, body.feedback.strip(), emit=emit)
        return stream(work)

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

    @app.delete("/api/plan")
    def delete_plan():
        # Your own click + confirm, so no approval card (same as deleting a draft).
        with lock:
            try:
                return store.delete_plan()
            except ValueError as e:
                raise HTTPException(404, str(e))

    @app.delete("/api/drafts/{draft_id}")
    def delete_draft(draft_id: int):
        # You clicked ✕ (and confirmed) yourself, so no approval card: like ticking off a task.
        with lock:
            try:
                return store.delete_draft(draft_id)
            except ValueError as e:
                raise HTTPException(404, str(e))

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

    hub = connect_sources()  # Outlook/Gmail may ask you to sign in here the first time
    store = TaskStore(config.DB_PATH)
    app = create_app(store, hub)
    port = int(os.getenv("ATLAS_PORT", "8000"))
    print(f"Atlas web app: http://127.0.0.1:{port}  (sources: {', '.join(hub.sources) or 'none'})")
    uvicorn.run(app, host="127.0.0.1", port=port)


if __name__ == "__main__":
    main()
