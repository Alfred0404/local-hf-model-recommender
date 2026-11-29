"""MCP server exposing the tools of tools.py (level 3). Run: uv run python -m hfrec.mcp_server
Inspect: uv run mcp dev src/hfrec/mcp_server.py   (a Claude Desktop config is in README.md)

The session (hardware, filters, output folders) comes from the HFREC_CONTEXT env variable, set by
mcp_client.py; with nothing set the server uses this machine and no filter.
The two actions never run on the first call: they return a confirmation request, and run when called
again with confirmed=true, which a client only does after asking the user.
"""

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from hfrec import tools
from hfrec.hardware import detect
from hfrec.schemas import Constraints

mcp = MCPServer("hf-model-recommender")
_ctx: tools.Context | None = None


def ctx() -> tools.Context:
    global _ctx
    if _ctx is None:
        import os
        _ctx = tools.Context.from_env() if os.getenv("HFREC_CONTEXT") else tools.Context(Constraints(hardware=detect()))
    return _ctx


READ = ToolAnnotations(read_only_hint=True)


@mcp.tool(description=tools.TOOLS["get_hardware"].schema["description"], annotations=READ)
def get_hardware() -> dict:
    return tools.call_tool(ctx(), "get_hardware", {})


@mcp.tool(description=tools.TOOLS["search_models"].schema["description"], annotations=READ)
def search_models(task: str | None = None, query: str | None = None, language: str | None = None,
                  license: str | None = None, limit: int = 10) -> dict:
    args = {"task": task, "query": query, "language": language, "license": license, "limit": limit}
    return tools.call_tool(ctx(), "search_models", {k: v for k, v in args.items() if v is not None})


@mcp.tool(description=tools.TOOLS["search_docs"].schema["description"], annotations=READ)
def search_docs(query: str) -> dict:
    return tools.call_tool(ctx(), "search_docs", {"query": query})


@mcp.tool(description=tools.TOOLS["estimate_memory"].schema["description"], annotations=READ)
def estimate_memory(model_id: str) -> dict:
    return tools.call_tool(ctx(), "estimate_memory", {"model_id": model_id})


@mcp.tool(description=tools.TOOLS["check_compatibility"].schema["description"], annotations=READ)
def check_compatibility(model_id: str) -> dict:
    return tools.call_tool(ctx(), "check_compatibility", {"model_id": model_id})


@mcp.tool(description=tools.TOOLS["compare_benchmarks"].schema["description"], annotations=READ)
def compare_benchmarks(model_ids: list[str]) -> dict:
    return tools.call_tool(ctx(), "compare_benchmarks", {"model_ids": model_ids})


@mcp.tool(description=tools.TOOLS["write_shortlist"].schema["description"] +
          " Call with confirmed=false first; set confirmed=true only after the user agreed.",
          annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False))
def write_shortlist(model_ids: list[str], rationale: str = "", confirmed: bool = False) -> dict:
    return tools.call_tool(ctx(), "write_shortlist", {"model_ids": model_ids, "rationale": rationale}, confirmed)


@mcp.tool(description=tools.TOOLS["download_weights"].schema["description"] +
          " Call with confirmed=false first; set confirmed=true only after the user agreed.",
          annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True))
def download_weights(model_id: str, variant: str | None = None, confirmed: bool = False) -> dict:
    args = {"model_id": model_id} | ({"variant": variant} if variant else {})
    return tools.call_tool(ctx(), "download_weights", args, confirmed)


if __name__ == "__main__":
    mcp.run()
