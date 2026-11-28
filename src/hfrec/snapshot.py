"""Build the frozen, dated snapshot of Hub models (CONTEXT.md 5.1) and the RAG reference docs.

Run once: uv run python -m hfrec.snapshot          (models, data/snapshot)
          uv run python -m hfrec.snapshot --docs   (docs only, data/docs)
"""

import argparse
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from urllib.request import urlopen

from dotenv import load_dotenv
from huggingface_hub import HfApi, ModelCard
from tqdm import tqdm

load_dotenv()  # HF_TOKEN raises the Hub rate limits

OUT = Path(__file__).resolve().parents[2] / "data" / "snapshot"
TASKS = [
    "text-generation", "feature-extraction", "text-classification", "translation", "summarization",
    "automatic-speech-recognition", "text-to-speech", "text-to-image", "image-classification",
    "token-classification",
]
DOCS_OUT = OUT.parent / "docs"
# RAG reference docs: saved file -> (GitHub repo, path on main)
DOCS = {
    "quantization_overview.md": ("huggingface/transformers", "docs/source/en/quantization/overview.md"),
    "quantization_concepts.md": ("huggingface/transformers", "docs/source/en/quantization/concept_guide.md"),
    "quantization_selecting.md": ("huggingface/transformers", "docs/source/en/quantization/selecting.md"),
    "quantization_bitsandbytes.md": ("huggingface/transformers", "docs/source/en/quantization/bitsandbytes.md"),
    "gguf_transformers.md": ("huggingface/transformers", "docs/source/en/quantization/gguf.md"),
    "gguf_hub.md": ("huggingface/hub-docs", "docs/hub/gguf.md"),
    "licenses_hub.md": ("huggingface/hub-docs", "docs/hub/repositories-licenses.md"),
    "llm_memory_optimization.md": ("huggingface/transformers", "docs/source/en/llm_tutorial_optimization.md"),
    "diffusers_memory.md": ("huggingface/diffusers", "docs/source/en/optimization/memory.md"),
    "mteb.md": ("embeddings-benchmark/mteb", "README.md"),
}
WEIGHT_EXTS =(".safetensors", ".bin", ".pt", ".pth", ".ckpt", ".onnx")  # by preference; one format only, repos duplicate weights
GGUF_BITS = re.compile(r"(?:^|[-_.])(?:I?Q(\d)|BF?(16)|F(16|32))", re.IGNORECASE)

api = HfApi()


def as_list(value) -> list[str]:
    if not value:
        return []
    return [value] if isinstance(value, str) else list(value)


def weights_size(siblings) -> int | None:
    """Size of one copy of the weights: the preferred format, sharded files summed, else the largest file."""
    for ext in WEIGHT_EXTS:
        files = [s for s in siblings if s.rfilename.endswith(ext) and s.size]
        if files:
            shards = [s.size for s in files if "-of-" in s.rfilename]
            # shortcut: largest file stands for multi-variant repos; multi-component diffusers repos without
            # safetensors info get underestimated, upgrade by summing component folders if it matters
            return sum(shards) if shards else max(s.size for s in files)
    return None


def gguf_variants(siblings) -> list[dict]:
    variants = {}
    for s in siblings:
        if s.rfilename.endswith(".gguf") and s.size and "-of-" not in s.rfilename:  # shortcut: split GGUFs skipped
            m = GGUF_BITS.search(Path(s.rfilename).stem)
            if m:
                bits = int(next(g for g in m.groups() if g))
                # keep the smallest file per bit width (e.g. Q4_K_S over Q4_K_M)
                if bits not in variants or s.size < variants[bits]["size_bytes"]:
                    variants[bits] = {"format": "gguf", "bits": bits, "size_bytes": s.size}
    return sorted(variants.values(), key=lambda v: v["bits"])


def mteb_scores(card_data: dict) -> dict:
    """Mean of the first metric of each MTEB result declared in the card (scale as declared)."""
    values = []
    for entry in card_data.get("model-index") or []:
        for result in entry.get("results") or []:
            if str((result.get("dataset") or {}).get("type", "")).startswith("mteb/"):
                metrics = result.get("metrics") or []
                if metrics and isinstance(metrics[0].get("value"), (int, float)):
                    values.append(metrics[0]["value"])
    return {"mteb_avg": round(sum(values) / len(values), 2) if values else None, "mteb_n": len(values)}


def card_path(model_id: str) -> Path:
    return OUT / "cards" / f"{model_id.replace('/', '__')}.md"


def build_row(m) -> dict:
    """Metadata row for one listed model; extra Hub call only when params or file sizes are missing."""
    cd = m.card_data.to_dict() if m.card_data else {}
    params = m.safetensors.total if m.safetensors else None
    params_source = "safetensors" if params else None
    is_gguf = m.library_name in ("gguf", "llama.cpp") or m.id.lower().endswith("-gguf")
    size, variants, dtypes = None, [], list(m.safetensors.parameters) if m.safetensors else []
    if is_gguf or not params:
        info = api.model_info(m.id, files_metadata=True)
        siblings = info.siblings or []
        if info.gguf and info.gguf.get("total"):
            params, params_source = info.gguf["total"], "gguf"
        if is_gguf:
            variants = gguf_variants(siblings)
        else:
            size = weights_size(siblings)
    return {
        "id": m.id,
        "task": m.pipeline_tag,
        "params": params,
        "params_source": params_source,
        "weights_size_bytes": size,
        "dtypes": dtypes,
        "quantized_variants": variants,
        "license": as_list(cd.get("license"))[0] if cd.get("license") else None,
        "license_name": cd.get("license_name"),
        "languages": [lang.lower() for lang in as_list(cd.get("language"))],
        "downloads": m.downloads,
        "likes": m.likes,
        "library": "gguf" if is_gguf else m.library_name,
        "gated": bool(m.gated),
        "card_path": card_path(m.id).relative_to(OUT.parents[1]).as_posix(),
        "benchmarks": mteb_scores(cd),
    }


def save_card(model_id: str) -> None:
    path = card_path(model_id)
    if not path.exists():
        path.write_text(ModelCard.load(model_id, ignore_metadata_errors=True).text, encoding="utf-8")  # body only, YAML header is in the row


def fetch(m) -> tuple[dict | None, str | None]:
    """(row, error). A failing card keeps the row but drops card_path."""
    # Any Hub error on one model is reported and skipped, never fatal for the whole snapshot.
    try:
        row = build_row(m)
    except Exception as e:  # noqa: BLE001
        return None, f"{m.id}: metadata: {e}"
    try:
        save_card(m.id)
        return row, None
    except Exception as e:  # noqa: BLE001
        row["card_path"] = None
        return row, f"{m.id}: card: {e}"


def fetch_docs() -> None:
    """Save the DOCS pages as Markdown, each starting with its source URL so the RAG can cite it."""
    DOCS_OUT.mkdir(parents=True, exist_ok=True)
    for name, (repo, path) in DOCS.items():
        url = f"https://raw.githubusercontent.com/{repo}/main/{path}"
        with urlopen(url, timeout=30) as resp:
            text = resp.read().decode("utf-8")
        page = f"https://github.com/{repo}/blob/main/{path}"
        (DOCS_OUT / name).write_text(f"Source : {page} (récupéré le {date.today()})\n\n{text}", encoding="utf-8")
        print(f"{name}: {len(text) // 1000} k caractères")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--per-task", type=int, default=50)
    parser.add_argument("--docs", action="store_true", help="only fetch the RAG reference docs (data/docs)")
    args = parser.parse_args()
    if args.docs:
        fetch_docs()
        return

    (OUT / "cards").mkdir(parents=True, exist_ok=True)
    listed = []
    for task in TASKS:
        listed += api.list_models(
            pipeline_tag=task, sort="downloads", limit=args.per_task,
            expand=["safetensors", "cardData", "library_name", "gated", "downloads", "likes", "pipeline_tag"],
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(tqdm(pool.map(fetch, listed), total=len(listed), desc="models"))

    rows = [row for row, _ in results if row]
    errors = [err for _, err in results if err]
    with open(OUT / "models.jsonl", "w", encoding="utf-8") as f:
        f.writelines(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    (OUT / "SNAPSHOT_DATE").write_text(date.today().isoformat() + "\n")

    print(f"{len(rows)} models written, {sum(r['card_path'] is not None for r in rows)} cards, {len(errors)} errors")
    for err in errors:
        print("  ", err[:200])


if __name__ == "__main__":
    main()
