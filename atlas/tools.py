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
from .sources import MessageHub

TASK_TOOL_SPECS = [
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


def message_tool_specs(hub: MessageHub) -> list[dict]:
    """Specs for reading messages. Built at runtime, because the list of
    sources (outlook, slack, eml) depends on what you've connected."""
    names = list(hub.sources)
    return [
        {
            "name": "search_messages",
            "description": (
                "Search the user's recent messages (email and chat), newest first. "
                f"Connected sources: {', '.join(names)}. Returns previews and ids; "
                "use read_message to see a full message. Leave query empty to list "
                "recent messages."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Words to search for, e.g. 'deadline' or 'assignment'."},
                    "days": {"type": "integer", "description": "How many days back to look. Defaults to 7."},
                    "source": {"type": "string", "enum": names, "description": "Only search this source."},
                    "limit": {"type": "integer", "description": "Max results. Defaults to 10."},
                },
            },
        },
        {
            "name": "read_message",
            "description": "Read the full text of one message, by an id from search_messages.",
            "parameters": {
                "type": "object",
                "properties": {"message_id": {"type": "string"}},
                "required": ["message_id"],
            },
        },
    ]


def tool_specs(hub: MessageHub | None = None) -> list[dict]:
    """All tools the agent gets: task tools, plus message tools if any source is connected."""
    specs = list(TASK_TOOL_SPECS)
    if hub and hub.sources:
        specs += message_tool_specs(hub)
    return specs


def make_handlers(store: TaskStore, hub: MessageHub | None = None) -> dict[str, Callable[..., Any]]:
    """Map each tool name to the function that implements it."""
    handlers = {
        "add_task": store.add,
        "list_tasks": store.list,
        "complete_task": store.complete,
    }
    if hub and hub.sources:
        handlers["search_messages"] = hub.search
        handlers["read_message"] = hub.read
    return handlers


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
    except Exception as e:  # e.g. network or API errors from Outlook/Slack
        return f"Error from {name}: {type(e).__name__}: {e}", True
    return json.dumps(result, indent=2), False
