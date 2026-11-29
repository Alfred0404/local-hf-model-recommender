"""Level 3: the agent loop of level 2, with its tools fetched from the MCP server over stdio."""

import asyncio
import json
import sys
import threading

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from hfrec import agent
from hfrec.schemas import Answer, Constraints, Trace


class McpTools:
    """Same interface as agent.LocalTools. The session lives on its own thread and event loop, so the
    synchronous loop (and a confirmation that comes minutes later) can keep calling the same server."""

    def __init__(self, ctx):
        self.ctx = ctx
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()
        self._stack = None
        self._session: ClientSession | None = None
        self._schemas: list[dict] = []
        self._effects: dict[str, str] = {}
        self._run(self._open())

    def _run(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result()

    async def _open(self):
        from contextlib import AsyncExitStack
        self._stack = AsyncExitStack()
        params = StdioServerParameters(command=sys.executable, args=["-m", "hfrec.mcp_server"],
                                       env=_inherited_env() | {"HFREC_CONTEXT": self.ctx.to_env()})
        read, write = await self._stack.enter_async_context(stdio_client(params))
        self._session = await self._stack.enter_async_context(ClientSession(read, write))
        await self._session.initialize()
        for t in (await self._session.list_tools()).tools:
            a = t.annotations
            effect = "read" if a and a.read_only_hint else "irreversible" if a and a.destructive_hint else "write"
            self._effects[t.name] = effect
            params_schema = json.loads(json.dumps(t.input_schema))
            params_schema.get("properties", {}).pop("confirmed", None)  # the loop sets it, not the model
            params_schema["required"] = [k for k in params_schema.get("required", []) if k != "confirmed"]
            self._schemas.append({"type": "function", "name": t.name, "description": t.description or "",
                                  "parameters": params_schema})

    def schemas(self) -> list[dict]:
        return self._schemas

    def effect(self, name: str) -> str:
        return self._effects.get(name, "read")

    def call(self, name: str, args: dict, confirmed: bool = False) -> dict:
        if name not in self._effects:
            return {"error": f"unknown tool {name!r}; available: {', '.join(self._effects)}"}
        if self._effects[name] != "read":
            args = args | {"confirmed": confirmed}
        res = self._run(self._session.call_tool(name, args))
        text = "".join(getattr(c, "text", "") for c in res.content)
        if res.is_error:
            return {"error": text}
        if res.structured_content:
            return res.structured_content.get("result", res.structured_content)
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return {"result": text}

    def close(self) -> None:
        if self._stack is not None:
            stack, self._stack = self._stack, None
            try:
                self._run(stack.aclose())
            except Exception:  # noqa: BLE001, S110  server already gone: nothing left to clean
                pass
            self.loop.call_soon_threadsafe(self.loop.stop)


def _inherited_env() -> dict:
    import os
    return {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "VIRTUAL_ENV", "HF_TOKEN", "HF_HOME")}


def level3(question: str, c: Constraints | None, trace: Trace) -> Answer:
    return agent.run(question, c, trace, McpTools(agent.make_context(c)))
