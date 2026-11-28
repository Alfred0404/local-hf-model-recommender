# Chunk size benchmark (RAG retrieval)

Embedder BAAI/bge-small-en-v1.5, same 100 queries as embeddings_benchmark.md. The encoder reads at most 512 tokens (~2000 chars), so longer chunks are truncated when embedded (BM25 still sees all the text).

| Chunk chars | Overlap | Chunks | Mode | Recall@5 | MRR@10 | Index time |
|---|---|---|---|---|---|---|
| 800 | 100 | 10503 | BM25 | 0.970 | 0.888 | 1070 s |
| 800 | 100 | 10503 | dense | 0.960 | 0.891 | 1070 s |
| 800 | 100 | 10503 | hybrid | 0.980 | 0.927 | 1070 s |
| 1500 | 200 | 7953 | BM25 | 0.970 | 0.873 | 0 s |
| 1500 | 200 | 7953 | dense | 0.960 | 0.911 | 0 s |
| 1500 | 200 | 7953 | hybrid | 0.980 | 0.931 | 0 s |
| 2500 | 300 | 6950 | BM25 | 0.960 | 0.881 | 468 s |
| 2500 | 300 | 6950 | dense | 0.960 | 0.914 | 468 s |
| 2500 | 300 | 6950 | hybrid | 0.990 | 0.942 | 468 s |

## Findings

- **Hybrid is the best mode at every size**, confirming the embedding benchmark.
- **Differences between sizes are within noise**: hybrid MRR goes 0.927 (800) / 0.931 (1500) / 0.942 (2500), i.e.
  one or two queries out of 100. Recall@5 is 0.980-0.990 everywhere.
- **2500-char chunks are truncated by the encoder** (512 tokens), so their dense vector only sees ~80% of the text,
  and they make every level-1 prompt ~65% longer (5 passages of 2500 instead of 1500 chars).
- **800-char chunks** give 32% more chunks and the slowest indexing (1070 s) for no gain.
- Bias to keep in mind: the paraphrased queries were written from 1500-char passages.

## Decision

**Keep 1500 chars with 200 overlap**: same retrieval quality within noise, no truncation by the encoder, and a
level-1 prompt cost well below 2500-char chunks.
