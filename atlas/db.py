"""Task storage in SQLite.

This module knows nothing about Claude. It is plain Python + SQL, so it
can be tested on its own and reused later (e.g. by a FastAPI backend).
"""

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
)
"""


class TaskStore:
    def __init__(self, path: Path | str):
        # ":memory:" gives a throwaway database, handy for tests.
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row  # rows behave like dicts
        self.conn.execute(SCHEMA)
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


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _to_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["done"] = bool(d["done"])
    return d
