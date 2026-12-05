"""Command-line chat with Atlas.  Run:  python -m atlas"""

import json
import sys

from . import config
from .agent import Agent
from .db import TaskStore
from .sources import connect_sources


def show_tool_call(name: str, args: dict) -> None:
    # Printing tool calls makes the agent's decisions visible while you learn.
    print(f"  [tool] {name}({json.dumps(args)})")


def main() -> None:
    hub = connect_sources()  # Outlook may print a sign-in code the first time
    try:
        agent = Agent(TaskStore(config.DB_PATH), hub=hub)
    except (RuntimeError, ValueError) as e:
        sys.exit(str(e))

    sources = ", ".join(hub.sources) or "none (see README to connect Outlook/Slack)"
    print(f"Atlas is ready ({config.PROVIDER}). Message sources: {sources}")
    print("Type a message, or 'quit' to exit.\n")
    while True:
        try:
            user_input = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if user_input.lower() in {"quit", "exit"}:
            break
        if not user_input:
            continue
        try:
            print(f"atlas> {agent.ask(user_input, on_tool_call=show_tool_call)}\n")
        except Exception as e:  # e.g. network down, bad key, free-tier quota used up (429)
            print(f"atlas> [error] {type(e).__name__}: {e}\n")


if __name__ == "__main__":
    main()
