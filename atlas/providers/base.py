"""The provider interface: what the agent loop needs from *any* LLM.

Claude and Gemini both support tool calling, but their SDKs use different
shapes for messages, tool schemas and tool results. Instead of letting those
details leak into the agent loop, each provider translates between its SDK
and the three small, neutral types below.

The agent loop only ever sees ToolCall / ToolResult / Reply, so switching
LLMs means writing one new provider class, not rewriting the agent.
"""

from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class ToolCall:
    """The model asking us to run a tool."""
    id: str      # links the result back to this request
    name: str
    args: dict


@dataclass
class ToolResult:
    """Our answer to a ToolCall."""
    call: ToolCall
    output: str
    is_error: bool = False


@dataclass
class Reply:
    """One response from the model: some text, some tool calls, or both."""
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)


class Provider(Protocol):
    """Each provider keeps the conversation history in its own SDK's format.

    Models are stateless: every generate() call resends the whole history,
    which is why the provider has to store it.
    """

    def add_user_message(self, text: str) -> None: ...

    def generate(self) -> Reply:
        """Call the model with the history so far, record its reply, return it."""
        ...

    def add_tool_results(self, results: list[ToolResult]) -> None: ...
