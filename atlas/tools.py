"""Tools: what the agent is allowed to do, and the code that does it.

Each tool has two halves:
  1. A *spec* (name, description, JSON Schema for the arguments) that we send
     to the model. The model never runs code. It reads these and replies
     "please call X with Y". Specs are provider-neutral; each provider converts
     them to its SDK's format.
  2. A *handler*, a plain Python function we run when the model asks for it.

`run_tool` connects the two and turns every outcome into a string,
because tool results go back to the model as text.

Some tools change things the user cares about (saving a plan, writing a reply).
Those are listed in APPROVAL_REQUIRED, and the agent loop pauses for a human
yes/no before running them. The model can *propose*; only the user can *approve*.
"""

import json
from datetime import date
from typing import Any, Callable

from .db import TaskStore
from .planner import week_overview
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


PLANNING_TOOL_SPECS = [
    {
        "name": "get_week_overview",
        "description": (
            "Get open tasks for a 7-day window, grouped by due day, plus overdue, "
            "later and undated tasks, and the user's saved preferences. "
            "Call this before writing a weekly plan."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "start_date": {"type": "string", "description": "First day, YYYY-MM-DD. Defaults to today."},
            },
        },
    },
    {
        "name": "save_plan",
        "description": (
            "Save a weekly plan. The user is shown the plan and must approve it "
            "before it is saved. Write the plan day by day in plain text."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "week_start": {"type": "string", "description": "First day of the plan, YYYY-MM-DD."},
                "plan": {
                    "type": "string",
                    "description": (
                        'The full plan: a "YYYY-MM-DD Weekday:" line per day, then "- " items '
                        "that refer to tasks as [#id]."
                    ),
                },
            },
            "required": ["week_start", "plan"],
        },
    },
    {
        "name": "delete_plan",
        "description": (
            "Delete the current saved weekly plan (and earlier saved versions of that "
            "week). The user is shown the plan and must approve before it is deleted."
        ),
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "save_reply_draft",
        "description": (
            "Save a draft reply to a message. The user is shown the draft and must "
            "approve it before it is saved. Atlas cannot send messages: the user "
            "sends approved drafts themselves."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "to": {"type": "string", "description": "Recipient name and/or email address."},
                "subject": {"type": "string"},
                "body": {"type": "string"},
                "message_id": {"type": "string", "description": "Id of the message being replied to, if any."},
            },
            "required": ["to", "subject", "body"],
        },
    },
    {
        "name": "list_drafts",
        "description": "List saved reply drafts, newest first, with their ids.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "delete_draft",
        "description": (
            "Delete a saved reply draft by its id (from list_drafts). The user is shown "
            "the draft and must approve before it is deleted."
        ),
        "parameters": {
            "type": "object",
            "properties": {"draft_id": {"type": "integer"}},
            "required": ["draft_id"],
        },
    },
]

PREFERENCE_TOOL_SPECS = [
    {
        "name": "remember_preference",
        "description": (
            "Remember a lasting preference about how the user likes to work, e.g. "
            '"No work on Sundays" or "Study best in the mornings". The user must '
            "approve it before it is saved. Only for lasting habits, not one-off requests."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "The preference as one short sentence."},
            },
            "required": ["text"],
        },
    },
    {
        "name": "list_preferences",
        "description": "List the user's saved preferences.",
        "parameters": {"type": "object", "properties": {}},
    },
]

# Tools that need a human "yes" before they run.
APPROVAL_REQUIRED = {"save_plan", "delete_plan", "save_reply_draft", "delete_draft", "remember_preference"}


def message_tool_specs(hub: MessageHub) -> list[dict]:
    """Specs for reading messages. Built at runtime, because the list of
    sources (outlook, gmail, slack, eml) depends on what you've connected."""
    names = list(hub.sources)
    return [
        {
            "name": "search_messages",
            "description": (
                "Search the user's recent messages (email and chat), newest first. "
                f"Connected sources: {', '.join(names)}. Returns short previews and ids. "
                "Previews are cut off: call read_message before acting on a message. "
                "Leave query empty to list recent messages."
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
    specs = TASK_TOOL_SPECS + PLANNING_TOOL_SPECS + PREFERENCE_TOOL_SPECS
    if hub and hub.sources:
        specs += message_tool_specs(hub)
    return specs


def make_handlers(store: TaskStore, hub: MessageHub | None = None) -> dict[str, Callable[..., Any]]:
    """Map each tool name to the function that implements it."""
    handlers = {
        "add_task": store.add,
        "list_tasks": store.list,
        "complete_task": store.complete,
        "get_week_overview": lambda start_date=None: {
            **week_overview(store.list(), date.fromisoformat(start_date) if start_date else date.today()),
            # The plan must respect these, so they travel with the overview.
            "preferences": [p["text"] for p in store.list_preferences()],
        },
        "save_plan": store.save_plan,
        "delete_plan": store.delete_plan,
        "save_reply_draft": store.save_draft,
        "list_drafts": store.list_drafts,
        "delete_draft": store.delete_draft,
        "remember_preference": store.add_preference,
        "list_preferences": store.list_preferences,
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
