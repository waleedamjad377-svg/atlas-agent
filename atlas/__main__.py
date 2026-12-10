"""Command-line chat with Atlas.  Run:  python -m atlas"""

import json
import sys

from . import config
from .agent import Agent
from .db import TaskStore
from .sources import connect_sources


def show_tool_call(name: str, args: dict) -> None:
    # Printing tool calls makes the agent's decisions visible while you learn.
    text = json.dumps(args)
    print(f"  [tool] {name}({text if len(text) < 150 else text[:147] + '...'})")


def ask_approval(call, store: TaskStore | None = None) -> tuple[bool, str]:
    """The human side of the approval gate: show exactly what would change."""
    args = call.args
    print("\n" + "=" * 60)
    if call.name == "save_plan":
        print(f"Atlas wants to SAVE this plan (week of {args.get('week_start')}):\n")
        print(args.get("plan", ""))
    elif call.name == "save_reply_draft":
        print("Atlas wants to SAVE this reply draft (it will NOT be sent):\n")
        print(f"To: {args.get('to')}\nSubject: {args.get('subject')}\n")
        print(args.get("body", ""))
    elif call.name == "remember_preference":
        print("Atlas wants to REMEMBER this preference (used in every future plan):\n")
        print(f"  {args.get('text', '')}")
    elif call.name == "delete_plan":
        plan = store.latest_plan() if store else None
        if plan:
            print(f"Atlas wants to DELETE your plan for the week of {plan['week_start']}:\n")
            print(plan["content"])
        else:
            print("Atlas wants to DELETE your plan, but there's no saved plan.")
    elif call.name == "delete_draft":
        # Show the draft itself: "delete draft 3" alone doesn't tell you what you'd lose.
        draft = store.get_draft(args.get("draft_id", 0)) if store else None
        print(f"Atlas wants to DELETE draft #{args.get('draft_id')}:\n")
        if draft:
            print(f"To: {draft['to_addr']}\nSubject: {draft['subject']}\n\n{draft['body']}")
        else:
            print("(There's no draft with that id, so nothing would be deleted.)")
    else:
        print(f"Atlas wants to run {call.name} with:\n{json.dumps(args, indent=2)}")
    print("=" * 60)
    while True:
        answer = input("Approve? [y/n] ").strip().lower()
        if answer in {"y", "yes"}:
            return True, ""
        if answer in {"n", "no"}:
            return False, input("What should change? (Enter to skip) ").strip()
        # Anything else (e.g. a new request typed here by mistake) must not count as a
        # decision: an approval gate should only act on a clear yes or no.
        print("Please type y (save it) or n (don't save). You can give feedback after n.")


def main() -> None:
    hub = connect_sources()  # Outlook/Gmail may ask you to sign in the first time
    try:
        store = TaskStore(config.DB_PATH)
        agent = Agent(store, hub=hub)
    except (RuntimeError, ValueError) as e:
        sys.exit(str(e))

    sources = ", ".join(hub.sources) or "none (see README to connect Gmail, Outlook or Slack)"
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
            print(f"atlas> {agent.ask(user_input, on_tool_call=show_tool_call, approve=lambda call: ask_approval(call, store))}\n")
        except Exception as e:  # e.g. network down, bad key, free-tier quota used up (429)
            print(f"atlas> [error] {type(e).__name__}: {e}\n")


if __name__ == "__main__":
    main()
