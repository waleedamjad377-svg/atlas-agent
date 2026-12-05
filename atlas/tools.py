"""Tools: what Claude is allowed to do, and the code that does it.

Each tool has two halves:
  1. A *schema* (name, description, JSON input schema) that we send to Claude.
     Claude never runs code. It reads these and replies "please call X with Y".
  2. A *handler*, a plain Python function we run when Claude asks for it.

`run_tool` connects the two and turns every outcome into a string,
because tool results go back to Claude as text.
"""

import json
from typing import Any, Callable

from .db import TaskStore

TOOL_SCHEMAS = [
    {
        "name": "add_task",
        "description": (
            "Add a new task to the user's to-do list. Use when the user mentions "
            "something they need to do. Include a due date only if one is known."
        ),
        "strict": True,  # Claude's input is guaranteed to match this schema
        "input_schema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Short, actionable title."},
                "due_date": {"type": "string", "description": "Due date as YYYY-MM-DD."},
                "notes": {"type": "string", "description": "Optional extra details."},
            },
            "required": ["title"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_tasks",
        "description": "List the user's tasks, soonest due date first.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "include_done": {
                    "type": "boolean",
                    "description": "Also show completed tasks. Defaults to false.",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "complete_task",
        "description": "Mark a task as done, by its id. Call list_tasks first if unsure of the id.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {"task_id": {"type": "integer"}},
            "required": ["task_id"],
            "additionalProperties": False,
        },
    },
]


def make_handlers(store: TaskStore) -> dict[str, Callable[..., Any]]:
    """Map each tool name to the function that implements it."""
    return {
        "add_task": store.add,
        "list_tasks": store.list,
        "complete_task": store.complete,
    }


def run_tool(handlers: dict[str, Callable[..., Any]], name: str, args: dict) -> tuple[str, bool]:
    """Run one tool call. Returns (result_text, is_error).

    Errors are returned to Claude rather than raised: told "No task with id 7",
    Claude can recover (e.g. list tasks and retry) instead of the program crashing.
    """
    handler = handlers.get(name)
    if handler is None:
        return f"Unknown tool: {name}", True
    try:
        result = handler(**args)
    except (ValueError, TypeError) as e:
        return f"Error: {e}", True
    return json.dumps(result, indent=2), False
