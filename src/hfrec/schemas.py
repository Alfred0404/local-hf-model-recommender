"""Shared contract between tracks A and B (CONTEXT.md, section 5). Warn the other before changing it."""

import uuid
from dataclasses import dataclass, field

KINDS = {"answer", "abstain", "clarify", "refuse", "action_pending"}


@dataclass
class Hardware:
    vram_gb: float | None  # None = no GPU
    ram_gb: float
    gpu_name: str | None = None
    backend: str = "cpu"  # "cuda" | "mps" | "cpu"


@dataclass
class Constraints:
    task: str | None = None            # HF pipeline_tag
    hardware: Hardware | None = None
    licenses: list[str] | None = None  # allowed licenses; None = any
    language: str | None = None        # ISO code, e.g. "fr"
    comfort: bool = False              # "comfortably" = wider memory margin
    max_params_b: float | None = None  # latency proxy


@dataclass
class Source:
    id: str       # "model:<repo_id>" or "doc:<file>#<section>"
    title: str
    snippet: str


@dataclass
class Action:
    tool: str     # "write_shortlist" | "download_weights"
    args: dict
    summary: str  # confirmation text shown to the user


@dataclass
class Trace:
    level: int
    question: str
    backbone: str
    model: str
    steps: list[dict] = field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0
    duration_s: float = 0.0
    stopped_reason: str = ""  # final_answer | max_steps | max_tokens | action_pending | error
    case_id: str | None = None
    attempt: int = 1
    run_id: str = field(default_factory=lambda: uuid.uuid4().hex)

    def add(self, step: dict) -> None:
        """Append a step (type: llm | retrieval | tool | confirmation) and sum its tokens."""
        self.steps.append(step)
        self.tokens_in += step.get("tokens_in", 0)
        self.tokens_out += step.get("tokens_out", 0)


@dataclass
class Answer:
    kind: str                           # one of KINDS
    text: str                           # English, with [n] citations
    trace: Trace
    sources: list[Source] = field(default_factory=list)
    recommended: list[str] = field(default_factory=list)  # model ids, checked by eval.py
    retrieved: list[str] = field(default_factory=list)    # source ids in rank order (Recall@5, MRR)
    pending_action: Action | None = None

    def __post_init__(self):
        assert self.kind in KINDS, f"unknown kind {self.kind!r}"
