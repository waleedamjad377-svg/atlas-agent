"""Command-line chat with Atlas.  Run:  python -m atlas"""

import json
import os
import sys

from . import config
from .agent import Agent
from .db import TaskStore


def show_tool_call(name: str, args: dict) -> None:
    # Printing tool calls makes the agent's reasoning visible while you learn.
    print(f"  [tool] {name}({json.dumps(args)})")


def main() -> None:
    if not os.getenv("ANTHROPIC_API_KEY"):
        sys.exit("ANTHROPIC_API_KEY is not set. Copy .env.example to .env and add your key.")

    agent = Agent(TaskStore(config.DB_PATH))
    print("Atlas is ready. Type a message, or 'quit' to exit.\n")
    while True:
        try:
            user_input = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if user_input.lower() in {"quit", "exit"}:
            break
        if user_input:
            print(f"atlas> {agent.ask(user_input, on_tool_call=show_tool_call)}\n")


if __name__ == "__main__":
    main()
