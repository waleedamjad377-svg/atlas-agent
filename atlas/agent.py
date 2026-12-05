"""The agent loop: the heart of Atlas.

An "agent" is just this loop:

    1. Send the conversation + tool schemas to Claude.
    2. If Claude answers with text only  -> done, show it to the user.
    3. If Claude asks for tools          -> run them, append the results
                                            to the conversation, go to 1.

Claude decides *which* tools to call and *when to stop*; our code only
executes the calls and keeps the conversation history.
"""

from datetime import date

import anthropic

from . import config
from .db import TaskStore
from .tools import TOOL_SCHEMAS, make_handlers, run_tool

SYSTEM_PROMPT = """You are Atlas, a personal planning assistant for a student.
You help them keep track of tasks and deadlines.

- Today's date is {today}. Resolve relative dates ("Friday", "next week") to YYYY-MM-DD.
- Use the tools to read or change the task list; never invent tasks or ids.
- Keep replies short and friendly. After changing tasks, briefly confirm what changed."""


class Agent:
    def __init__(self, store: TaskStore, client: anthropic.Anthropic | None = None):
        # anthropic.Anthropic() reads ANTHROPIC_API_KEY from the environment.
        self.client = client or anthropic.Anthropic()
        self.handlers = make_handlers(store)
        # The full conversation. Claude has no memory between API calls,
        # so we resend the whole history every time.
        self.messages: list = []
        self.system = SYSTEM_PROMPT.format(today=date.today().isoformat())

    def ask(self, user_input: str, on_tool_call=None) -> str:
        """Handle one user message; return Atlas's final text reply."""
        self.messages.append({"role": "user", "content": user_input})

        for _ in range(config.MAX_TURNS):
            response = self.client.beta.messages.create(
                model=config.MODEL,
                max_tokens=16000,
                system=self.system,
                tools=TOOL_SCHEMAS,
                messages=self.messages,
                output_config={"effort": "medium"},
                # If a safety classifier declines, the API retries on a fallback model.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
            # Append the *whole* content (text, thinking and tool_use blocks), not just
            # the text: the next request must show Claude exactly what it said.
            self.messages.append({"role": "assistant", "content": response.content})

            if response.stop_reason == "tool_use":
                self.messages.append({"role": "user", "content": self._run_tools(response, on_tool_call)})
                continue  # back to Claude with the results

            if response.stop_reason == "pause_turn":
                continue  # the server paused a long turn; resend to let it carry on

            if response.stop_reason == "refusal":
                return "Sorry, I can't help with that request."

            # end_turn (finished) or max_tokens (cut off): return whatever text we have.
            return _text_of(response) or "(no reply)"

        return "I stopped after too many steps. Could you rephrase or break the request down?"

    def _run_tools(self, response, on_tool_call) -> list[dict]:
        # Claude may ask for several tools at once. All results go back together,
        # in ONE user message, each tied to its request by tool_use_id.
        results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            if on_tool_call:
                on_tool_call(block.name, block.input)
            output, is_error = run_tool(self.handlers, block.name, block.input)
            results.append({
                "type": "tool_result",
                "tool_use_id": block.id,
                "content": output,
                "is_error": is_error,
            })
        return results


def _text_of(response) -> str:
    return "\n".join(b.text for b in response.content if b.type == "text").strip()
