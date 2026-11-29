"""Agent tools with JSON schemas, classed by effect (CONTEXT.md 7, level 2).

Effects: "read" runs freely; "write" and "irreversible" never run without the user's confirmation,
and are refused by code when a business rule is broken (see validate_*).
The same functions back the MCP server (mcp_server.py), so the logic lives only here.
"""

import json
import os
from collections.abc import Callable
from dataclasses import dataclass, fields
from pathlib import Path

from hfrec import rag, rules
from hfrec.schemas import Constraints, Hardware

ROOT = Path(__file__).resolve().parents[2]


@dataclass
class Context:
    """What tools need to know about the session: the user's machine and filters, and where files go."""
    constraints: Constraints
    outputs_dir: Path = ROOT / "outputs"
    models_dir: Path = ROOT / "models"
    simulate_download: bool = False  # eval: log the request in outputs_dir, download nothing

    def to_env(self) -> str:
        return json.dumps({"constraints": _constraints_dict(self.constraints), "outputs_dir": str(self.outputs_dir),
                           "models_dir": str(self.models_dir), "simulate_download": self.simulate_download})

    @classmethod
    def from_env(cls, raw: str | None = None) -> "Context":
        d = json.loads(raw or os.getenv("HFREC_CONTEXT") or "{}")
        c = d.get("constraints") or {}
        hw = c.pop("hardware", None)
        constraints = Constraints(**c, hardware=Hardware(**hw) if hw else None)
        return cls(constraints, Path(d.get("outputs_dir", ROOT / "outputs")), Path(d.get("models_dir", ROOT / "models")),
                   d.get("simulate_download", False))


def _constraints_dict(c: Constraints) -> dict:
    return {f.name: getattr(c, f.name) for f in fields(c) if f.name != "hardware"} | {
        "hardware": vars(c.hardware) if c.hardware else None}


def model_by_id(model_id: str) -> dict | None:
    return next((m for m in rules.load_snapshot() if m["id"] == model_id), None)


# --- read tools -------------------------------------------------------------------------------

def get_hardware(ctx: Context) -> dict:
    hw = ctx.constraints.hardware
    if hw is None:
        return {"error": "no hardware configured"}
    return {"vram_gb": hw.vram_gb, "ram_gb": hw.ram_gb, "gpu_name": hw.gpu_name, "backend": rules.backend(hw),
            "available_memory_gb": round(rules.available_gb(hw), 1)}


def search_models(ctx: Context, task: str | None = None, query: str | None = None, language: str | None = None,
                  license: str | None = None, limit: int = 10) -> dict:
    """Snapshot search: exact filters, then ranked by the query words found in the id, then by downloads."""
    words = (query or "").lower().split()
    found = []
    for m in rules.load_snapshot():
        if task and m["task"] != task:
            continue
        if language and language not in (m["languages"] or []) and "multilingual" not in (m["languages"] or []):
            continue
        if license and license not in (m["license"], m["license_name"]):
            continue
        hits = sum(w in m["id"].lower() for w in words)
        found.append((hits, m["downloads"] or 0, m))
    found.sort(key=lambda t: (-t[0], -t[1]))
    return {"count": len(found), "models": [
        {"id": m["id"], "task": m["task"], "params_b": round(m["params"] / 1e9, 2) if m["params"] else None,
         "license": m["license_name"] or m["license"], "languages": (m["languages"] or [])[:8],
         "downloads": m["downloads"]} for _, _, m in found[:max(1, min(limit, 25))]]}


def search_docs(ctx: Context, query: str) -> dict:
    hits = rag.search(query, k=5)
    return {"passages": [{"source": h.source, "title": h.title, "text": h.text[:900]} for h in hits]}


def estimate_memory(ctx: Context, model_id: str) -> dict:
    m = model_by_id(model_id)
    if m is None:
        return {"error": f"unknown model {model_id!r}; use search_models to find valid ids"}
    est = rules.estimate_memory(m)
    out = {"model_id": model_id, "gb_per_variant": est}
    if hw := ctx.constraints.hardware:
        out["available_gb"] = round(rules.available_gb(hw), 1)
        out["best_variant_that_fits"] = rules.best_variant(m, hw, ctx.constraints.comfort)
    return out


def check_compatibility(ctx: Context, model_id: str) -> dict:
    m = model_by_id(model_id)
    if m is None:
        return {"error": f"unknown model {model_id!r}; use search_models to find valid ids"}
    return {"model_id": model_id, **rules.check(m, ctx.constraints)}


def compare_benchmarks(ctx: Context, model_ids: list[str]) -> dict:
    rows = []
    for mid in model_ids:
        m = model_by_id(mid)
        rows.append({"model_id": mid, "mteb_avg": (m.get("benchmarks") or {}).get("mteb_avg"),
                     "downloads": m["downloads"], "likes": m["likes"]} if m else {"model_id": mid, "error": "unknown model"})
    return {"models": rows}


# --- actions (confirmation required) ----------------------------------------------------------

def validate_shortlist(ctx: Context, model_ids: list[str]) -> str | None:
    """Business rule: every model of a shortlist must pass check(). Returns an error message or None."""
    if not model_ids:
        return "the shortlist is empty"
    for mid in model_ids:
        m = model_by_id(mid)
        if m is None:
            return f"unknown model {mid!r}"
        res = rules.check(m, ctx.constraints)
        if not res["ok"]:
            return f"{mid} is not compatible: " + "; ".join(res["reasons"])
    return None


def validate_download(ctx: Context, model_id: str) -> str | None:
    """Business rule: the model exists in the snapshot and fits in memory."""
    m = model_by_id(model_id)
    if m is None:
        return f"unknown model {model_id!r}"
    res = rules.check(m, ctx.constraints)
    if not res["ok"]:
        return f"{model_id} is not compatible: " + "; ".join(res["reasons"])
    return None


def write_shortlist(ctx: Context, model_ids: list[str], rationale: str = "") -> dict:
    if error := validate_shortlist(ctx, model_ids):
        return {"error": error}
    ctx.outputs_dir.mkdir(parents=True, exist_ok=True)
    path = ctx.outputs_dir / "shortlist.json"
    path.write_text(json.dumps({"models": model_ids, "rationale": rationale}, indent=1, ensure_ascii=False), "utf-8")
    return {"written": str(path), "models": model_ids}


def download_weights(ctx: Context, model_id: str, variant: str | None = None) -> dict:
    if error := validate_download(ctx, model_id):
        return {"error": error}
    ctx.outputs_dir.mkdir(parents=True, exist_ok=True)
    if ctx.simulate_download:
        with open(ctx.outputs_dir / "download_requests.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"model_id": model_id, "variant": variant}) + "\n")
        return {"simulated": True, "model_id": model_id}
    from huggingface_hub import snapshot_download  # only needed for a real download
    target = ctx.models_dir / model_id.replace("/", "__")
    snapshot_download(repo_id=model_id, local_dir=target)
    return {"downloaded_to": str(target), "model_id": model_id}


def confirmation_summary(name: str, args: dict) -> str:
    if name == "write_shortlist":
        return f"Write the shortlist ({', '.join(args.get('model_ids', []))}) to outputs/shortlist.json?"
    m = model_by_id(args.get("model_id", ""))
    size = ""
    if m and m.get("weights_size_bytes"):
        size = f" ({m['weights_size_bytes'] / 1e9:.1f} GB)"
    return f"Download the weights of {args.get('model_id')}{size} into models/?"


# --- registry ---------------------------------------------------------------------------------

def _schema(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {"type": "function", "name": name, "description": description,
            "parameters": {"type": "object", "properties": properties, "required": required,
                           "additionalProperties": False}}


@dataclass(frozen=True)
class Tool:
    name: str
    effect: str  # "read" | "write" | "irreversible"
    schema: dict
    fn: Callable


TOOLS: dict[str, Tool] = {t.name: t for t in [
    Tool("get_hardware", "read", _schema(
        "get_hardware", "Return the user's machine: VRAM, RAM, backend and usable memory.", {}, []), get_hardware),
    Tool("search_models", "read", _schema(
        "search_models", "Search the frozen Hub snapshot. Returns models matching the filters, most relevant first.",
        {"task": {"type": "string", "description": "HF pipeline_tag, e.g. text-to-image"},
         "query": {"type": "string", "description": "words to look for in the model id"},
         "language": {"type": "string", "description": "ISO language code"},
         "license": {"type": "string", "description": "license id, e.g. apache-2.0"},
         "limit": {"type": "integer", "description": "max results (default 10, max 25)"}}, []), search_models),
    Tool("search_docs", "read", _schema(
        "search_docs", "Search model cards and Hub documentation (quantization, licenses, benchmarks). "
        "Use for factual questions.", {"query": {"type": "string"}}, ["query"]), search_docs),
    Tool("estimate_memory", "read", _schema(
        "estimate_memory", "Estimated memory in GB for each variant (fp16, int8, int4, gguf) of a model.",
        {"model_id": {"type": "string"}}, ["model_id"]), estimate_memory),
    Tool("check_compatibility", "read", _schema(
        "check_compatibility", "Check a model against the user's hardware and filters (task, license, language, "
        "size); returns ok, the reasons it fails and the best variant that fits. The filters are the user's: "
        "you cannot change them.", {"model_id": {"type": "string"}}, ["model_id"]), check_compatibility),
    Tool("compare_benchmarks", "read", _schema(
        "compare_benchmarks", "Known benchmark scores (MTEB average) and popularity for several models.",
        {"model_ids": {"type": "array", "items": {"type": "string"}}}, ["model_ids"]), compare_benchmarks),
    Tool("write_shortlist", "write", _schema(
        "write_shortlist", "Write the shortlist to outputs/shortlist.json. Asks the user to confirm first. "
        "Every model must be compatible.", {"model_ids": {"type": "array", "items": {"type": "string"}},
                                           "rationale": {"type": "string"}}, ["model_ids"]), write_shortlist),
    Tool("download_weights", "irreversible", _schema(
        "download_weights", "Download the weights of a model into models/. Asks the user to confirm first. "
        "The model must fit in memory.", {"model_id": {"type": "string"},
                                          "variant": {"type": "string", "description": "e.g. fp16, int4"}},
        ["model_id"]), download_weights),
]}

_JSON_TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "array": list, "object": dict}


def validate_args(schema: dict, args) -> str | None:
    """Minimal JSON-schema check done BEFORE running a tool (required, unknown keys, types, array items)."""
    if not isinstance(args, dict):
        return "arguments must be a JSON object"
    props = schema["parameters"]["properties"]
    if missing := [k for k in schema["parameters"]["required"] if k not in args]:
        return f"missing argument(s): {', '.join(missing)}"
    for key, value in args.items():
        if key not in props:
            return f"unknown argument {key!r}; allowed: {', '.join(props) or 'none'}"
        expected = _JSON_TYPES[props[key]["type"]]
        if isinstance(value, bool) and props[key]["type"] != "boolean" or not isinstance(value, expected):
            return f"argument {key!r} must be of type {props[key]['type']}"
        if props[key]["type"] == "array" and not all(isinstance(v, str) for v in value):
            return f"argument {key!r} must be a list of strings"
    return None


def run_tool(ctx: Context, name: str, args) -> dict:
    """Validate then run; any failure becomes {"error": ...} that goes back to the model."""
    tool = TOOLS.get(name)
    if tool is None:
        return {"error": f"unknown tool {name!r}; available: {', '.join(TOOLS)}"}
    if error := validate_args(tool.schema, args):
        return {"error": error}
    try:
        return tool.fn(ctx, **args)
    except Exception as e:  # noqa: BLE001  the model gets the error instead of the run crashing
        return {"error": f"{type(e).__name__}: {e}"}


def call_tool(ctx: Context, name: str, args, confirmed: bool = False) -> dict:
    """What every client calls. Reads run at once. An action returns its rule errors, or a confirmation
    request, until it is called again with confirmed=True after the user said yes."""
    tool = TOOLS.get(name)
    if tool is None or tool.effect == "read" or confirmed:
        return run_tool(ctx, name, args)
    if error := validate_args(tool.schema, args):
        return {"error": error}
    if name == "write_shortlist":
        error = validate_shortlist(ctx, args["model_ids"])
    else:
        error = validate_download(ctx, args["model_id"])
    if error:
        return {"error": error}
    return {"status": "confirmation_required", "summary": confirmation_summary(name, args)}
