"""Anthropic Claude provider (anthropic SDK). Optional: the API is paid."""

import anthropic

from .base import Reply, ToolCall, ToolResult


class ClaudeProvider:
    def __init__(self, model: str, system: str, tool_specs: list[dict], client=None):
        # anthropic.Anthropic() reads ANTHROPIC_API_KEY from the environment.
        self.client = client or anthropic.Anthropic()
        self.model = model
        self.system = system
        self.messages: list = []  # the conversation history
        self.tools = [
            {
                "name": spec["name"],
                "description": spec["description"],
                # strict: Claude's tool input is guaranteed to match the schema
                # (requires additionalProperties: false).
                "strict": True,
                "input_schema": {**spec["parameters"], "additionalProperties": False},
            }
            for spec in tool_specs
        ]

    def add_user_message(self, text: str) -> None:
        self.messages.append({"role": "user", "content": text})

    def generate(self) -> Reply:
        response = self.client.beta.messages.create(
            model=self.model,
            max_tokens=16000,
            system=self.system,
            tools=self.tools,
            messages=self.messages,
            output_config={"effort": "medium"},
            # If a safety classifier declines, the API retries on a fallback model.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        # Append the *whole* content (text, thinking, tool_use blocks), not just text.
        self.messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason == "refusal":
            return Reply(text="Sorry, I can't help with that request.")

        text = "\n".join(b.text for b in response.content if b.type == "text")
        calls = [
            ToolCall(id=b.id, name=b.name, args=b.input)
            for b in response.content if b.type == "tool_use"
        ]
        return Reply(text=text.strip(), tool_calls=calls)

    def add_tool_results(self, results: list[ToolResult]) -> None:
        # All results go back together in ONE user message, each tied to its
        # request by tool_use_id.
        self.messages.append({"role": "user", "content": [
            {
                "type": "tool_result",
                "tool_use_id": r.call.id,
                "content": r.output,
                "is_error": r.is_error,
            }
            for r in results
        ]})
