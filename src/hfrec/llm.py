"""One call to the configured backbone (OpenAI Responses API), with token usage and duration.

History format (the `input` list):
- messages:      {"role": "system" | "user" | "assistant", "content": "..."}
- model output:  history += resp.output   (keeps function calls and reasoning items)
- tool result:   history.append(tool_result(call.call_id, "..."))
Tool schema (flat, not nested under "function"):
    {"type": "function", "name": ..., "description": ..., "parameters": {JSON schema}}
"""

import time
from dataclasses import dataclass

from hfrec.config import MODEL, client


@dataclass
class LLMResponse:
    text: str
    tool_calls: list   # ResponseFunctionToolCall objects: .call_id, .name, .arguments (JSON string)
    output: list       # items to append to the history as is
    tokens_in: int
    tokens_out: int    # includes reasoning tokens
    duration_s: float


def chat(input: list, tools: list[dict] | None = None, **kwargs) -> LLMResponse:
    params = {"model": MODEL, "input": input, **kwargs}
    if tools:
        params["tools"] = tools
    t0 = time.perf_counter()
    resp = client().responses.create(**params)
    duration = time.perf_counter() - t0
    usage = resp.usage
    return LLMResponse(
        text=resp.output_text,
        tool_calls=[item for item in resp.output if item.type == "function_call"],
        output=resp.output,
        tokens_in=usage.input_tokens if usage else 0,
        tokens_out=usage.output_tokens if usage else 0,
        duration_s=duration,
    )


def tool_result(call_id: str, output: str) -> dict:
    """History item that sends a tool's result (or error) back to the model."""
    return {"type": "function_call_output", "call_id": call_id, "output": output}
