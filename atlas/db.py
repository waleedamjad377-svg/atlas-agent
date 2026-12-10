"""Storage in SQLite: tasks, saved weekly plans, reply drafts and preferences.

This module knows nothing about Claude. It is plain Python + SQL, so it
can be tested on its own and reused later (e.g. by a FastAPI backend).
"""

from __future__ import annotations  # lets "-> list[dict]" work below a method named list() on Python < 3.14

import sqlite3
from datetime import datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    title        TEXT NOT NULL,
    due_date     TEXT,              -- ISO date 'YYYY-MM-DD', or NULL
    notes        TEXT,
    done         INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL,
    completed_at TEXT
);
CREATE TABLE IF NOT EXISTS plans (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    week_start TEXT NOT NULL,       -- ISO date of the plan's first day
    content    TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS drafts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id TEXT,                -- the message being replied to, if any
    to_addr    TEXT NOT NULL,
    subject    TEXT NOT NULL,
    body       TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS preferences (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    text       TEXT NOT NULL,       -- e.g. "No work on Sundays"
    created_at TEXT NOT NULL
);
"""


class TaskStore:
    def __init__(self, path: Path | str):
        # ":memory:" gives a throwaway database, handy for tests.
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        # check_same_thread=False: the web server may use this from different threads
        # (it only ever runs one request at a time, see web.py).
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row  # rows behave like dicts
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def add(self, title: str, due_date: str | None = None, notes: str | None = None) -> dict:
        if due_date:
            datetime.strptime(due_date, "%Y-%m-%d")  # raises ValueError if malformed
        cur = self.conn.execute(
            "INSERT INTO tasks (title, due_date, notes, created_at) VALUES (?, ?, ?, ?)",
            (title, due_date, notes, _now()),
        )
        self.conn.commit()
        return self.get(cur.lastrowid)

    def get(self, task_id: int) -> dict | None:
        row = self.conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return _to_dict(row) if row else None

    def list(self, include_done: bool = False) -> list[dict]:
        sql = "SELECT * FROM tasks"
        if not include_done:
            sql += " WHERE done = 0"
        # Tasks with a due date first (soonest first), undated ones last.
        sql += " ORDER BY due_date IS NULL, due_date, id"
        return [_to_dict(r) for r in self.conn.execute(sql)]

    def complete(self, task_id: int) -> dict:
        task_id = int(task_id)  # some models send 3.0 instead of 3
        task = self.get(task_id)
        if task is None:
            raise ValueError(f"No task with id {task_id}")
        if not task["done"]:
            self.conn.execute(
                "UPDATE tasks SET done = 1, completed_at = ? WHERE id = ?", (_now(), task_id)
            )
            self.conn.commit()
        return self.get(task_id)

    # --- plans -------------------------------------------------------------

    def save_plan(self, week_start: str, plan: str) -> dict:
        datetime.strptime(week_start, "%Y-%m-%d")
        cur = self.conn.execute(
            "INSERT INTO plans (week_start, content, created_at) VALUES (?, ?, ?)",
            (week_start, plan, _now()),
        )
        self.conn.commit()
        return {"plan_id": cur.lastrowid, "week_start": week_start, "saved": True}

    def latest_plan(self) -> dict | None:
        row = self.conn.execute("SELECT * FROM plans ORDER BY id DESC LIMIT 1").fetchone()
        return dict(row) if row else None

    def delete_plan(self) -> dict:
        """Delete the current plan (the latest one), plus earlier saved versions of
        the same week, so an old version doesn't reappear in its place."""
        plan = self.latest_plan()
        if plan is None:
            raise ValueError("There's no saved plan to delete")
        cur = self.conn.execute("DELETE FROM plans WHERE week_start = ?", (plan["week_start"],))
        self.conn.commit()
        return {"week_start": plan["week_start"], "deleted": True, "versions_deleted": cur.rowcount}

    # --- reply drafts ------------------------------------------------------

    def save_draft(self, to: str, subject: str, body: str, message_id: str | None = None) -> dict:
        cur = self.conn.execute(
            "INSERT INTO drafts (message_id, to_addr, subject, body, created_at) VALUES (?, ?, ?, ?, ?)",
            (message_id, to, subject, body, _now()),
        )
        self.conn.commit()
        return {"draft_id": cur.lastrowid, "saved": True, "sent": False}

    def list_drafts(self) -> list[dict]:
        return [dict(r) for r in self.conn.execute("SELECT * FROM drafts ORDER BY id DESC")]

    def get_draft(self, draft_id: int) -> dict | None:
        row = self.conn.execute("SELECT * FROM drafts WHERE id = ?", (int(draft_id),)).fetchone()
        return dict(row) if row else None

    def delete_draft(self, draft_id: int) -> dict:
        draft_id = int(draft_id)  # some models send 3.0 instead of 3
        cur = self.conn.execute("DELETE FROM drafts WHERE id = ?", (draft_id,))
        self.conn.commit()
        if cur.rowcount == 0:
            raise ValueError(f"No draft with id {draft_id}")
        return {"draft_id": draft_id, "deleted": True}


    # --- preferences (Atlas's long-term memory about how you like to work) --

    def add_preference(self, text: str) -> dict:
        text = text.strip()
        if not text:
            raise ValueError("A preference can't be empty")
        cur = self.conn.execute(
            "INSERT INTO preferences (text, created_at) VALUES (?, ?)", (text, _now())
        )
        self.conn.commit()
        return {"preference_id": cur.lastrowid, "text": text, "saved": True}

    def list_preferences(self) -> list[dict]:
        return [dict(r) for r in self.conn.execute("SELECT * FROM preferences ORDER BY id")]

    def delete_preference(self, preference_id: int) -> dict:
        preference_id = int(preference_id)
        cur = self.conn.execute("DELETE FROM preferences WHERE id = ?", (preference_id,))
        self.conn.commit()
        if cur.rowcount == 0:
            raise ValueError(f"No preference with id {preference_id}")
        return {"preference_id": preference_id, "deleted": True}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _to_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["done"] = bool(d["done"])
    return d
