"""One JSONL line per run in runs/traces/<date>_<backbone>.jsonl (CONTEXT.md 5.4)."""

import json
from dataclasses import asdict
from datetime import date
from pathlib import Path

from hfrec.config import PROVIDER
from hfrec.schemas import Answer

TRACES_DIR = Path(__file__).resolve().parents[2] / "runs" / "traces"


def trace_line(a: Answer) -> str:
    return json.dumps(asdict(a.trace) | {"kind": a.kind, "recommended": a.recommended}, ensure_ascii=False)


def write(a: Answer, path: Path | None = None) -> Path:
    """Append the run of an answer to the trace file of the day and return that file."""
    path = path or TRACES_DIR / f"{date.today()}_{PROVIDER}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(trace_line(a) + "\n")
    return path


def read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
