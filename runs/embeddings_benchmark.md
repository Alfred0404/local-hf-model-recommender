# Embedding model benchmark (RAG retrieval)

100 queries: 12 from tests.jsonl with a gold source, 88 LLM-paraphrased questions about random passages (embedding_queries.jsonl). Corpus: 7953 chunks (1500 chars, 200 overlap). A hit is a chunk whose source (model or doc) is the gold one. Index time is the one-off CPU encoding of the corpus (0 when cached).

| Model | Mode | Params | Recall@5 | MRR@10 | Index time |
|---|---|---|---|---|---|
| BM25 only | - | - | 0.970 | 0.873 | - |
| sentence-transformers/all-MiniLM-L6-v2 | dense | 23M | 0.950 | 0.832 | 212 s |
| sentence-transformers/all-MiniLM-L6-v2 | hybrid (+BM25) | 23M | 0.980 | 0.888 | 212 s |
| BAAI/bge-small-en-v1.5 | dense | 33M | 0.960 | 0.911 | 599 s |
| BAAI/bge-small-en-v1.5 | hybrid (+BM25) | 33M | 0.980 | 0.931 | 599 s |
| BAAI/bge-base-en-v1.5 | dense | 109M | 0.990 | 0.927 | 1674 s |
| BAAI/bge-base-en-v1.5 | hybrid (+BM25) | 109M | 1.000 | 0.937 | 1674 s |
| intfloat/multilingual-e5-small | dense | 118M | 0.930 | 0.865 | 552 s |
| intfloat/multilingual-e5-small | hybrid (+BM25) | 118M | 1.000 | 0.925 | 552 s |

## Findings

- **Hybrid beats dense for every model** (+0.02 to +0.07 Recall@5, +0.01 to +0.06 MRR). BM25 alone is already strong
  (0.970 Recall@5) because users name models by their exact repo id, which embeddings handle poorly; the dense side
  adds the paraphrased questions BM25 misses.
- **Model size barely matters once hybrid**: bge-base gains 0.006 MRR over bge-small (1 or 2 queries out of 100,
  within noise) for 3.3x the parameters and 2.8x the indexing time.
- **The multilingual model is the weakest dense model** (0.930 Recall@5): with English questions and an English
  corpus, its capacity spread over ~100 languages does not pay off.
- MiniLM, the classic baseline, has the lowest MRR (0.832 dense): the right source is found but ranked lower.

## Decision

**BAAI/bge-small-en-v1.5, hybrid with BM25 (RRF)**: within 0.006 MRR of the best configuration, at a third of its
size and indexing time, which matters since `eval.py` must rebuild the index on a CPU-only machine.
Limit: with 100 queries, one query is worth 0.01 Recall@5, so differences under ~0.03 are not significant.
