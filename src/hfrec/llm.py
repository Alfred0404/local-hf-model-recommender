"""One chat call to the configured backbone, with token usage and duration."""

import time
from dataclasses import dataclass

from hfrec.config import MODEL, client


@dataclass
class LLMResponse:
    text: str
    tool_calls: list   # OpenAI tool call objects (.id, .function.name, .function.arguments)
    message: dict      # assistant message, ready to append to the history
    tokens_in: int
    tokens_out: int
    duration_s: float


def chat(messages: list[dict], tools: list[dict] | None = None, **kwargs) -> LLMResponse:
    params = {"model": MODEL, "messages": messages, **kwargs}
    if tools:
        params["tools"] = tools
    t0 = time.perf_counter()
    resp = client().chat.completions.create(**params)
    duration = time.perf_counter() - t0
    msg = resp.choices[0].message
    usage = resp.usage
    return LLMResponse(
        text=msg.content or "",
        tool_calls=msg.tool_calls or [],
        message=msg.model_dump(exclude_none=True),
        tokens_in=usage.prompt_tokens if usage else 0,
        tokens_out=usage.completion_tokens if usage else 0,
        duration_s=duration,
    )
