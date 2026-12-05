"""Pick an LLM provider by name.

Imports happen inside the function so you only need the SDK of the
provider you actually use.
"""

import os

from .base import Provider, Reply, ToolCall, ToolResult

DEFAULT_MODELS = {
    "gemini": "gemini-3.5-flash-lite",  # free tier, generous daily quota
    "claude": "claude-opus-5-5",
}
API_KEY_VARS = {"gemini": "GEMINI_API_KEY", "claude": "ANTHROPIC_API_KEY"}


def make_provider(name: str, model: str | None, system: str, tool_specs: list[dict]) -> Provider:
    if name not in DEFAULT_MODELS:
        raise ValueError(f"Unknown provider {name!r}. Choose one of: {', '.join(DEFAULT_MODELS)}")
    key_var = API_KEY_VARS[name]
    if not os.getenv(key_var):
        raise RuntimeError(f"{key_var} is not set. Add it to your .env file (see README).")

    model = model or DEFAULT_MODELS[name]
    if name == "gemini":
        from .gemini import GeminiProvider
        return GeminiProvider(model, system, tool_specs)
    from .claude import ClaudeProvider
    return ClaudeProvider(model, system, tool_specs)


__all__ = ["Provider", "Reply", "ToolCall", "ToolResult", "make_provider"]
