"""Business rules: memory estimate, compatibility check, set of acceptable models (ground truth for eval)."""

import json
from functools import cache
from pathlib import Path

from hfrec.schemas import Constraints, Hardware

SNAPSHOT_PATH = Path(__file__).resolve().parents[2] / "data" / "snapshot" / "models.jsonl"

BYTES_PER_PARAM = {"fp32": 4, "fp16": 2, "int8": 1, "int4": 0.55}  # int4 includes quantization scales
OVERHEAD = 1.2        # activations + KV cache at a modest context length
FIT_RATIO = 0.9       # "fits": total <= 90% of available memory
COMFORT_RATIO = 0.75  # "comfortably": total <= 75%
CPU_RAM_RATIO = 0.7   # share of RAM left to the model once the OS and apps are running

# On-the-fly int8/int4 (bitsandbytes) only works for transformers models on CUDA.
QUANTIZABLE_LIBRARIES = {"transformers", "sentence-transformers"}
# Precisions each backend actually runs, from best to most compressed.
RUNNABLE = {
    "cuda": ["fp16", "int8", "int4"],
    "mps": ["fp16"],
    "cpu": ["fp32"],
}
# Pre-quantized formats (from quantized_variants) each backend can load.
RUNNABLE_FORMATS = {"cuda": {"gguf", "awq", "gptq"}, "mps": {"gguf"}, "cpu": {"gguf"}}


@cache
def load_snapshot(path: Path = SNAPSHOT_PATH) -> tuple[dict, ...]:
    with open(path, encoding="utf-8") as f:
        return tuple(json.loads(line) for line in f if line.strip())


def backend(hw: Hardware) -> str:
    if hw.backend != "cpu":
        return hw.backend
    return "cuda" if hw.vram_gb else "cpu"


def available_gb(hw: Hardware) -> float:
    if backend(hw) == "cuda":
        return hw.vram_gb
    return hw.ram_gb * CPU_RAM_RATIO  # CPU, and MPS whose GPU shares the RAM


def estimate_memory(model: dict) -> dict[str, float]:
    """Estimated memory (GB, overhead included) per variant, e.g. {"fp16": 2.1, "int4": 0.6, "gguf-q4": 0.7}."""
    est = {}
    params = model.get("params")
    if params:
        quantizable = model.get("library") in QUANTIZABLE_LIBRARIES
        for precision, nbytes in BYTES_PER_PARAM.items():
            if precision in ("fp32", "fp16") or quantizable:
                est[precision] = params * nbytes / 1e9 * OVERHEAD
    elif model.get("weights_size_bytes"):
        # shortcut: unknown params, so the stored size stands for every full-precision variant; upgrade if params_source="estimated" proves too rough
        est["fp32"] = est["fp16"] = model["weights_size_bytes"] / 1e9 * OVERHEAD
    for q in model.get("quantized_variants") or []:
        est[f"{q['format']}-q{q['bits']}"] = q["size_bytes"] / 1e9 * OVERHEAD
    return {k: round(v, 2) for k, v in est.items()}


def best_variant(model: dict, hw: Hardware, comfort: bool = False) -> str | None:
    """Most precise variant that the hardware can run and that fits in memory, or None."""
    b = backend(hw)
    limit = available_gb(hw) * (COMFORT_RATIO if comfort else FIT_RATIO)
    est = estimate_memory(model)
    candidates = [p for p in RUNNABLE[b] if p in est]
    candidates += sorted((k for k in est if k.split("-")[0] in RUNNABLE_FORMATS[b]), key=lambda k: -est[k])
    return next((v for v in candidates if est[v] <= limit), None)


def check(model: dict, c: Constraints) -> dict:
    """{"ok": bool, "reasons": [French reasons for each failed rule], "variant": best runnable variant or None}."""
    reasons = []
    if c.task and model.get("task") != c.task:
        reasons.append(f"tâche {model.get('task')} au lieu de {c.task}")

    variant = None
    if c.hardware:
        variant = best_variant(model, c.hardware, c.comfort)
        if variant is None:
            est = estimate_memory(model)
            need = f"{min(est.values())} Go au minimum" if est else "taille inconnue"
            margin = "confortablement " if c.comfort else ""
            reasons.append(f"ne tient pas {margin}dans {available_gb(c.hardware):.1f} Go disponibles ({need})")

    if c.licenses is not None and not {model.get("license"), model.get("license_name")} & set(c.licenses):
        reasons.append(f"licence {model.get('license_name') or model.get('license')} non autorisée")

    if c.language:
        langs = model.get("languages") or []
        if c.language not in langs and "multilingual" not in langs:
            reasons.append(f"langue {c.language} non déclarée" + (f" ({', '.join(langs)})" if langs else ""))

    if c.max_params_b is not None:
        params = model.get("params")
        if params is None:
            reasons.append("nombre de paramètres inconnu")
        elif params / 1e9 > c.max_params_b:
            reasons.append(f"{params / 1e9:.1f} B paramètres, plus que {c.max_params_b} B")

    return {"ok": not reasons, "reasons": reasons, "variant": variant}


def acceptable_models(c: Constraints, models: list[dict] | None = None) -> set[str]:
    """Ids of every model that passes check(). Ground truth for eval.py."""
    models = load_snapshot() if models is None else models
    return {m["id"] for m in models if check(m, c)["ok"]}
