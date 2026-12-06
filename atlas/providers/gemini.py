"""Google Gemini provider (google-genai SDK). The default: has a free tier."""

from google import genai
from google.genai import types

from .base import Reply, ToolCall, ToolResult


class GeminiProvider:
    def __init__(self, model: str, system: str, tool_specs: list[dict], client=None):
        # genai.Client() reads GEMINI_API_KEY from the environment.
        # Retry on 429 (free-tier rate limit) and 5xx, waiting longer each time.
        self.client = client or genai.Client(http_options=types.HttpOptions(
            retry_options=types.HttpRetryOptions(
                attempts=5, initial_delay=5, max_delay=60, http_status_codes=[429, 500, 503],
            ),
        ))
        self.model = model
        self.contents: list[types.Content] = []  # the conversation history
        self.config = types.GenerateContentConfig(
            system_instruction=system,
            tools=[types.Tool(function_declarations=[
                types.FunctionDeclaration(
                    name=spec["name"],
                    description=spec["description"],
                    parameters_json_schema=spec["parameters"],
                )
                for spec in tool_specs
            ])],
            # The SDK can run Python functions for you automatically. We turn that
            # off: running tools ourselves is the point of writing the agent loop
            # (and later, it's where the approval gate goes).
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )

    def add_user_message(self, text: str) -> None:
        self.contents.append(types.Content(role="user", parts=[types.Part.from_text(text=text)]))

    def generate(self) -> Reply:
        response = self.client.models.generate_content(
            model=self.model, contents=self.contents, config=self.config
        )
        if not response.candidates or response.candidates[0].content is None:
            return Reply(text="Sorry, I couldn't respond to that (the response was blocked).")

        content = response.candidates[0].content
        # Append the model's content exactly as received: it can carry hidden
        # "thought signatures" that the model needs to see again next turn.
        self.contents.append(content)

        text = "".join(p.text for p in content.parts or [] if p.text and not p.thought)
        calls = [
            # Gemini doesn't always set an id; fall back to the tool name.
            ToolCall(id=fc.id or fc.name, name=fc.name, args=dict(fc.args or {}))
            for fc in response.function_calls or []
        ]
        return Reply(text=text.strip(), tool_calls=calls)

    def add_tool_results(self, results: list[ToolResult]) -> None:
        parts = [
            types.Part.from_function_response(
                name=r.call.name,
                id=r.call.id if r.call.id != r.call.name else None,
                response={"error": r.output} if r.is_error else {"result": r.output},
            )
            for r in results
        ]
        self.contents.append(types.Content(role="user", parts=parts))
