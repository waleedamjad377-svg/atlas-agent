"""Tools: what the agent is allowed to do, and the code that does it.

Each tool has two halves:
  1. A *spec* (name, description, JSON Schema for the arguments) that we send
     to the model. The model never runs code. It reads these and replies
     "please call X with Y". Specs are provider-neutral; each provider converts
     them to its SDK's format.
  2. A *handler*, a plain Python function we run when the model asks for it.

`run_tool` connects the two and turns every outcome into a string,
because tool results go back to the model as text.
"""

import json
from typing import Any, Callable

from .db import TaskStore

TOOL_SPECS = [
    {
        "name": "add_task",
        "description": (
            "Add a new task to the user's to-do list. Use when the user mentions "
            "something they need to do. Include a due date only if one is known."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Short, actionable title."},
                "due_date": {"type": "string", "description": "Due date as YYYY-MM-DD."},
                "notes": {"type": "string", "description": "Optional extra details."},
            },
            "required": ["title"],
        },
    },
    {
        "name": "list_tasks",
        "description": "List the user's tasks, soonest due date first.",
        "parameters": {
            "type": "object",
            "properties": {
                "include_done": {
                    "type": "boolean",
                    "description": "Also show completed tasks. Defaults to false.",
                },
            },
        },
    },
    {
        "name": "complete_task",
        "description": "Mark a task as done, by its id. Call list_tasks first if unsure of the id.",
        "parameters": {
            "type": "object",
            "properties": {"task_id": {"type": "integer"}},
            "required": ["task_id"],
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

    Errors are returned to the model rather than raised: told "No task with id 7",
    it can recover (e.g. list tasks and retry) instead of the program crashing.
    """
    handler = handlers.get(name)
    if handler is None:
        return f"Unknown tool: {name}", True
    try:
        result = handler(**args)
    except (ValueError, TypeError) as e:
        return f"Error: {e}", True
    return json.dumps(result, indent=2), False
