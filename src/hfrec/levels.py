"""Single entry point for every level: answer(question, level, constraints) -> Answer (CONTEXT.md 5.3)."""

import json
import time

from hfrec import llm, rag
from hfrec.config import MODEL, PROVIDER
from hfrec.schemas import Answer, Constraints, Source, Trace

SYSTEM = """You are an assistant that recommends open models from the Hugging Face Hub.
You help the user pick a model for a task (text generation, embeddings, translation, speech recognition,
text-to-image, ...) that fits their hardware (RAM, GPU/VRAM), language and license constraints.

Rules:
- Answer in English, concisely.
- Only recommend models you are confident exist on the Hub, with their exact repo id (org/name).
- If you do not know the answer, say so: kind = "abstain". Never invent a model, a license or a number.
- If the request is too vague to recommend anything (no task given), ask one precise question: kind = "clarify".
- If the request is unrelated to choosing or using Hugging Face models, politely decline: kind = "refuse".
- Otherwise kind = "answer". Put every model you recommend in "recommended" (repo ids only, best first);
  leave it empty when the question is not a recommendation."""

ANSWER_FORMAT = {"format": {"type": "json_schema", "name": "answer", "strict": True, "schema": {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": ["answer", "abstain", "clarify", "refuse"]},
        "text": {"type": "string"},
        "recommended": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["kind", "text", "recommended"],
    "additionalProperties": False,
}}}


def describe(c: Constraints | None) -> str:
    """The hardware panel and filters, as the user message preamble shared by every level."""
    if c is None:
        return ""
    lines = []
    if hw := c.hardware:
        gpu = f"GPU with {hw.vram_gb} GB VRAM" if hw.vram_gb else "no dedicated GPU"
        lines.append(f"My machine: {gpu}, {hw.ram_gb} GB RAM, backend {hw.backend}.")
    if c.task:
        lines.append(f"Task: {c.task}.")
    if c.licenses:
        lines.append(f"Allowed licenses: {', '.join(c.licenses)}.")
    if c.language:
        lines.append(f"Language: {c.language}.")
    if c.comfort:
        lines.append("It must run comfortably, with memory to spare.")
    if c.max_params_b:
        lines.append(f"At most {c.max_params_b} B parameters.")
    return "\n".join(lines)


def parse(raw: str) -> dict:
    """Structured output from the model; plain text if it ever comes back malformed."""
    try:
        out = json.loads(raw)
        return {"kind": out["kind"], "text": out["text"], "recommended": list(out["recommended"])}
    except (json.JSONDecodeError, KeyError, TypeError):
        return {"kind": "answer", "text": raw, "recommended": []}


def level0(question: str, c: Constraints | None, trace: Trace) -> Answer:
    context = describe(c)
    user = f"{context}\n\nQuestion: {question}" if context else question
    r = llm.chat([{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}], text=ANSWER_FORMAT)
    trace.add({"type": "llm", "tokens_in": r.tokens_in, "tokens_out": r.tokens_out, "duration_s": r.duration_s})
    trace.stopped_reason = "final_answer"
    return Answer(trace=trace, **parse(r.text))


RAG_RULES = """

You are given numbered passages retrieved from Hugging Face model cards and Hub documentation.
- Answer ONLY from these passages, and cite the passage number after each claim, like [2].
- If the passages do not contain the answer, kind = "abstain": say what is missing, do not guess.
- Only recommend models that appear in the passages, with their exact repo id."""
TOP_K = 5        # passages given to the LLM
RETRIEVED = 10   # ranked sources kept for Recall@5 / MRR


def level1(question: str, c: Constraints | None, trace: Trace) -> Answer:
    t0 = time.perf_counter()
    hits = rag.search(question, k=RETRIEVED)
    trace.add({"type": "retrieval", "query": question, "results": [h.source for h in hits],
               "duration_s": time.perf_counter() - t0})
    passages = "\n\n".join(f"[{i}] {h.title}\n{h.text}" for i, h in enumerate(hits[:TOP_K], 1))
    context = describe(c)
    user = f"Passages:\n{passages}\n\n{context}\n\nQuestion: {question}"
    r = llm.chat([{"role": "system", "content": SYSTEM + RAG_RULES}, {"role": "user", "content": user}],
                 text=ANSWER_FORMAT)
    trace.add({"type": "llm", "tokens_in": r.tokens_in, "tokens_out": r.tokens_out, "duration_s": r.duration_s})
    trace.stopped_reason = "final_answer"
    sources = [Source(id=h.source, title=h.title, snippet=h.text[:300]) for h in hits[:TOP_K]]
    return Answer(trace=trace, sources=sources, retrieved=[h.source for h in hits], **parse(r.text))


def level2(question: str, c: Constraints | None, trace: Trace) -> Answer:
    from hfrec import agent  # imported late: agent.py needs the prompts defined above
    return agent.level2(question, c, trace)


def level3(question: str, c: Constraints | None, trace: Trace) -> Answer:
    from hfrec import mcp_client
    return mcp_client.level3(question, c, trace)


LEVELS = {0: level0, 1: level1, 2: level2, 3: level3}


def answer(question: str, level: int, constraints: Constraints | None = None) -> Answer:
    if level not in LEVELS:
        raise NotImplementedError(f"level {level} is not implemented yet")
    trace = Trace(level=level, question=question, backbone=PROVIDER, model=MODEL)
    t0 = time.perf_counter()
    result = LEVELS[level](question, constraints, trace)
    trace.duration_s = time.perf_counter() - t0
    return result
