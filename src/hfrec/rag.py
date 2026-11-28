"""RAG retrieval: chunking of cards and docs, BM25, dense embeddings, hybrid fusion (RRF)."""

import hashlib
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import numpy as np
from rank_bm25 import BM25Okapi

from hfrec.rules import load_snapshot

ROOT = Path(__file__).resolve().parents[2]
INDEX_DIR = ROOT / "data" / "index"

MAX_CHARS = 1500  # ~375 tokens, under the 512-token limit of the small embedders
OVERLAP = 200
RRF_K = 60        # standard reciprocal rank fusion constant

# model -> (query prefix, passage prefix), as each model card prescribes
EMBEDDERS = {
    "sentence-transformers/all-MiniLM-L6-v2": ("", ""),
    "BAAI/bge-small-en-v1.5": ("Represent this sentence for searching relevant passages: ", ""),
    "BAAI/bge-base-en-v1.5": ("Represent this sentence for searching relevant passages: ", ""),
    "intfloat/multilingual-e5-small": ("query: ", "passage: "),
}
DEFAULT_EMBEDDER = "BAAI/bge-small-en-v1.5"  # winner of runs/embeddings_benchmark.md


@dataclass(frozen=True)
class Chunk:
    source: str  # "model:<repo id>" or "doc:<file>", the unit cited and scored
    title: str   # model id or doc name, plus section heading
    text: str


def split(text: str) -> list[tuple[str, str]]:
    """(heading, body) per Markdown section, long sections cut into overlapping windows."""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)  # license headers, editor comments
    parts = re.split(r"^(#{1,3} .+)$", text, flags=re.MULTILINE)
    sections = [("", parts[0])] + [(parts[i].lstrip("# ").strip(), parts[i + 1]) for i in range(1, len(parts) - 1, 2)]
    out = []
    for heading, body in sections:
        body = body.strip()
        for start in range(0, max(len(body), 1), MAX_CHARS - OVERLAP):
            if piece := body[start:start + MAX_CHARS].strip():
                out.append((heading, piece))
    return out


def model_sheet(m: dict) -> str:
    """Structured facts of one model as text, so they are retrievable like any passage."""
    params = f"{m['params'] / 1e9:.3g} B" if m["params"] else "unknown"
    langs = m["languages"]
    lang_text = ", ".join(langs[:20]) + (f" and {len(langs) - 20} more" if len(langs) > 20 else "") or "not declared"
    return (f"Model {m['id']}. Task: {m['task']}. Parameters: {params}. License: {m['license_name'] or m['license']}. "
            f"Languages: {lang_text}. Library: {m['library']}. "
            f"Gated: {'yes' if m['gated'] else 'no'}. Downloads: {m['downloads']}.")


@cache
def chunks() -> tuple[Chunk, ...]:
    out = []
    for m in load_snapshot():
        out.append(Chunk(f"model:{m['id']}", f"{m['id']} (summary)", model_sheet(m)))
        if m["card_path"]:
            for heading, body in split((ROOT / m["card_path"]).read_text(encoding="utf-8")):
                out.append(Chunk(f"model:{m['id']}", f"{m['id']} - {heading}".rstrip(" -"), body))
    for path in sorted((ROOT / "data" / "docs").glob("*.md")):
        for heading, body in split(path.read_text(encoding="utf-8")):
            out.append(Chunk(f"doc:{path.name}", f"{path.stem} - {heading}".rstrip(" -"), body))
    return tuple(out)


def tokenize(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


@cache
def bm25() -> BM25Okapi:
    return BM25Okapi([tokenize(f"{c.title} {c.text}") for c in chunks()])


@cache
def encoder(name: str):
    # slow import, only paid when dense search is used
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer(name, device="cpu")


@cache
def embeddings(name: str) -> np.ndarray:
    """Normalized passage embeddings, cached on disk per model and corpus version."""
    passage_prefix = EMBEDDERS[name][1]
    texts = [f"{passage_prefix}{c.title}\n{c.text}" for c in chunks()]
    digest = hashlib.sha1("\n".join(texts).encode()).hexdigest()[:10]
    path = INDEX_DIR / f"{name.replace('/', '__')}-{digest}.npy"
    if path.exists():
        return np.load(path)
    vectors = encoder(name).encode(texts, batch_size=64, normalize_embeddings=True, show_progress_bar=True)
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    np.save(path, vectors)
    return vectors


def dense_ranking(query: str, name: str) -> np.ndarray:
    q = encoder(name).encode(EMBEDDERS[name][0] + query, normalize_embeddings=True)
    return np.argsort(-(embeddings(name) @ q))


def bm25_ranking(query: str) -> np.ndarray:
    return np.argsort(-bm25().get_scores(tokenize(query)))


def rrf(*rankings: np.ndarray, depth: int = 100) -> list[int]:
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, i in enumerate(ranking[:depth]):
            scores[int(i)] = scores.get(int(i), 0.0) + 1 / (RRF_K + rank + 1)
    return sorted(scores, key=scores.get, reverse=True)


def search(query: str, k: int = 5, mode: str = "hybrid", model: str = DEFAULT_EMBEDDER) -> list[Chunk]:
    """Top-k chunks. mode: "hybrid" (dense + BM25, RRF), "dense" or "bm25"."""
    if mode == "bm25":
        order = bm25_ranking(query)
    elif mode == "dense":
        order = dense_ranking(query, model)
    else:
        order = rrf(dense_ranking(query, model), bm25_ranking(query))
    corpus = chunks()
    return [corpus[i] for i in order[:k]]
