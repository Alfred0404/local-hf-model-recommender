"""Compare embedding models for the RAG: uv run python -m hfrec.bench_embeddings

Queries: the tests.jsonl cases with a gold source, plus LLM-paraphrased questions about random passages,
generated once and frozen in runs/embedding_queries.jsonl. Writes runs/embeddings_benchmark.md.
"""

import json
import random
import time
from pathlib import Path

from hfrec import llm, rag

ROOT = Path(__file__).resolve().parents[2]
QUERIES = ROOT / "runs" / "embedding_queries.jsonl"
REPORT = ROOT / "runs" / "embeddings_benchmark.md"
PROMPT = """For each numbered passage, write one realistic question that a user of a Hugging Face model advisor
could ask and that this passage answers. Use your own words: do not copy phrases from the passage.
If the passage is about a specific model, mention the model by its name. If a passage contains nothing
a user would ask about (badges, citations, empty boilerplate), return an empty string for it."""
QUESTIONS_FORMAT = {"format": {"type": "json_schema", "name": "questions", "strict": True, "schema": {
    "type": "object", "properties": {"questions": {"type": "array", "items": {"type": "string"}}},
    "required": ["questions"], "additionalProperties": False}}}


def generate_queries(n_model: int = 70, n_doc: int = 30, batch: int = 10) -> list[dict]:
    rng = random.Random(0)
    pool = [c for c in rag.chunks() if len(c.text) >= 400 and not c.title.endswith("(summary)")]
    picked = (rng.sample([c for c in pool if c.source.startswith("model:")], n_model)
              + rng.sample([c for c in pool if c.source.startswith("doc:")], n_doc))
    out = []
    for i in range(0, len(picked), batch):
        group = picked[i:i + batch]
        passages = "\n\n".join(f"[{j}] {c.title}\n{c.text}" for j, c in enumerate(group, 1))
        r = llm.chat([{"role": "system", "content": PROMPT}, {"role": "user", "content": passages}], text=QUESTIONS_FORMAT)
        questions = json.loads(r.text)["questions"]
        out += [{"query": q, "gold": [c.source], "origin": "synthetic"} for q, c in zip(questions, group) if q.strip()]
        print(f"batch {i // batch + 1}: {r.tokens_in}+{r.tokens_out} tokens")
    return out


def load_queries() -> list[dict]:
    if not QUERIES.exists():
        QUERIES.parent.mkdir(exist_ok=True)
        QUERIES.write_text("".join(json.dumps(q) + "\n" for q in generate_queries()), encoding="utf-8")
    synthetic = [json.loads(line) for line in QUERIES.read_text(encoding="utf-8").splitlines()]
    cases = [json.loads(line) for line in (ROOT / "tests.jsonl").read_text(encoding="utf-8").splitlines()]
    from_tests = [{"query": c["question"], "gold": c["expected"]["gold_sources"], "origin": "tests"}
                  for c in cases if c["expected"]["gold_sources"]]
    return from_tests + synthetic


def first_hit(order, gold: list[str], depth: int = 10) -> int | None:
    """1-based rank of the first chunk whose source is a gold source, within depth."""
    corpus = rag.chunks()
    return next((rank for rank, i in enumerate(order[:depth], 1) if corpus[i].source in gold), None)


def scores(ranks: list[int | None]) -> tuple[float, float]:
    recall5 = sum(r is not None and r <= 5 for r in ranks) / len(ranks)
    mrr10 = sum(1 / r for r in ranks if r is not None) / len(ranks)
    return recall5, mrr10


def main() -> None:
    queries = load_queries()
    rows = []
    bm25 = [rag.bm25_ranking(q["query"]) for q in queries]
    rows.append(("BM25 only", "-", "-", scores([first_hit(o, q["gold"]) for o, q in zip(bm25, queries)]), None))
    for name in rag.EMBEDDERS:
        t0 = time.perf_counter()
        rag.embeddings(name)  # encodes the corpus once, then cached on disk
        index_s = time.perf_counter() - t0
        params = sum(p.numel() for p in rag.encoder(name).parameters()) / 1e6
        dense = [rag.dense_ranking(q["query"], name) for q in queries]
        hybrid = [rag.rrf(d, b) for d, b in zip(dense, bm25)]
        for mode, orders in (("dense", dense), ("hybrid (+BM25)", hybrid)):
            ranks = [first_hit(o, q["gold"]) for o, q in zip(orders, queries)]
            rows.append((name, mode, f"{params:.0f}M", scores(ranks), index_s))
        print(f"{name}: indexed in {index_s:.0f}s")

    n_tests = sum(q["origin"] == "tests" for q in queries)
    lines = [
        "# Embedding model benchmark (RAG retrieval)",
        "",
        (f"{len(queries)} queries: {n_tests} from tests.jsonl with a gold source, {len(queries) - n_tests} "
         f"LLM-paraphrased questions about random passages ({QUERIES.name}). Corpus: {len(rag.chunks())} chunks "
         f"({rag.MAX_CHARS} chars, {rag.OVERLAP} overlap). A hit is a chunk whose source (model or doc) is the "
         "gold one. Index time is the one-off CPU encoding of the corpus (0 when cached)."),
        "",
        "| Model | Mode | Params | Recall@5 | MRR@10 | Index time |",
        "|---|---|---|---|---|---|",
    ]
    for name, mode, params, (r5, mrr), index_s in rows:
        t = "-" if index_s is None else f"{index_s:.0f} s"
        lines.append(f"| {name} | {mode} | {params} | {r5:.3f} | {mrr:.3f} | {t} |")
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


CHUNKING = [(800, 100), (1500, 200), (2500, 300)]  # (chars, overlap), overlap kept around 13%


def chunk_sizes() -> None:
    """Same queries, default embedder, several chunk sizes: uv run python -m hfrec.bench_embeddings --chunks"""
    queries = load_queries()
    name = rag.DEFAULT_EMBEDDER
    lines = [
        "# Chunk size benchmark (RAG retrieval)",
        "",
        (f"Embedder {name}, same {len(queries)} queries as embeddings_benchmark.md. The encoder reads at most "
         "512 tokens (~2000 chars), so longer chunks are truncated when embedded (BM25 still sees all the text)."),
        "",
        "| Chunk chars | Overlap | Chunks | Mode | Recall@5 | MRR@10 | Index time |",
        "|---|---|---|---|---|---|---|",
    ]
    for size, overlap in CHUNKING:
        rag.MAX_CHARS, rag.OVERLAP = size, overlap
        for cached in (rag.chunks, rag.bm25, rag.embeddings):
            cached.cache_clear()
        t0 = time.perf_counter()
        rag.embeddings(name)
        index_s = time.perf_counter() - t0
        bm25 = [rag.bm25_ranking(q["query"]) for q in queries]
        dense = [rag.dense_ranking(q["query"], name) for q in queries]
        hybrid = [rag.rrf(d, b) for d, b in zip(dense, bm25)]
        for mode, orders in (("BM25", bm25), ("dense", dense), ("hybrid", hybrid)):
            r5, mrr = scores([first_hit(o, q["gold"]) for o, q in zip(orders, queries)])
            lines.append(f"| {size} | {overlap} | {len(rag.chunks())} | {mode} | {r5:.3f} | {mrr:.3f} | {index_s:.0f} s |")
        print(f"{size} chars: indexed in {index_s:.0f}s")
    (REPORT.parent / "chunking_benchmark.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    import sys
    chunk_sizes() if "--chunks" in sys.argv else main()
