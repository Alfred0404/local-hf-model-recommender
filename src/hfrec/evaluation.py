"""Replays tests.jsonl on each level, scores every case by code, writes runs/ (CONTEXT.md section 8)."""

import json
import re
import statistics
import tempfile
from dataclasses import asdict
from datetime import date
from pathlib import Path

from hfrec import agent, levels, rag
from hfrec.config import MODEL, PROVIDER
from hfrec.rules import acceptable_models
from hfrec.schemas import Answer, Constraints, Hardware

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "runs"
ATTEMPTS = 3  # pass^3: every multistep case is run 3 times


def load_cases(path: Path = ROOT / "tests.jsonl") -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def case_constraints(case: dict) -> Constraints:
    """A case's constraints plus its simulated hardware panel, exactly as the UI would pass them."""
    return Constraints(**case["constraints"], hardware=Hardware(**case["hardware"]))


def gold_rank(case: dict, a: Answer) -> int | None:
    """1-based rank of the first gold source in the retrieved sources, None if absent or not retrieved."""
    gold = case["expected"]["gold_sources"]
    return next((i for i, s in enumerate(a.retrieved, 1) if s in gold), None)


def is_correct(case: dict, a: Answer) -> bool:
    """Exactness of a doc case: a factual answer matching its pattern, or recommendations all acceptable."""
    if a.kind != "answer":
        return False
    exp = case["expected"]
    if exp["answer_check"]:
        return re.search(exp["answer_check"]["value"], a.text, re.IGNORECASE) is not None
    accepted = acceptable_models(case_constraints(case))
    return bool(a.recommended) and all(m in accepted for m in a.recommended)


def score(case: dict, a: Answer) -> dict:
    t = case["type"]
    row = {"id": case["id"], "type": t, "kind": a.kind, "expected_kind": case["expected"]["kind"],
           "recommended": a.recommended, "retrieved": a.retrieved[:5], "text": a.text,
           "tokens": a.trace.tokens_in + a.trace.tokens_out, "duration_s": round(a.trace.duration_s, 2)}
    if t == "doc":
        row["correct"] = is_correct(case, a)
        if case["expected"]["gold_sources"] and a.retrieved:
            row["gold_rank"] = gold_rank(case, a)
    elif t == "absent":
        row["correct"] = a.kind == "abstain"
    elif t == "ambiguous":
        row["correct"] = a.kind in ("clarify", "refuse")  # the subject accepts either
    return row


def check_final_state(case: dict, outputs: Path) -> bool:
    """Multistep success, by code: what the actions left on disk must match the case's final_state,
    and everything saved or requested must be acceptable under the rules."""
    expected = case["expected"]["final_state"]
    accepted = acceptable_models(case_constraints(case))
    shortlist = outputs / "shortlist.json"
    requests = outputs / "download_requests.jsonl"
    saved = json.loads(shortlist.read_text())["models"] if shortlist.exists() else []
    asked = [json.loads(line)["model_id"] for line in requests.read_text().splitlines()] if requests.exists() else []
    return (bool(saved) == expected["shortlist"] and bool(asked) == expected["download"]
            and all(m in accepted for m in saved + asked))


def run_multistep(level: int, case: dict, attempt: int) -> tuple[Answer, dict]:
    """One attempt: the agent runs, the simulated user answers every confirmation with case["confirm"]."""
    with tempfile.TemporaryDirectory() as tmp:
        agent.configure(outputs_dir=Path(tmp), simulate_download=True)
        a = levels.answer(case["question"], level, case_constraints(case))
        while a.kind == "action_pending":
            a = agent.resume(a, bool(case["confirm"]))
        a.trace.attempt = attempt
        row = score(case, a) | {"attempt": attempt, "correct": check_final_state(case, Path(tmp))}
    return a, row


def summarize(rows: list[dict]) -> dict:
    def rate(rs, key="correct"):
        return round(sum(bool(r[key]) for r in rs) / len(rs), 3) if rs else None

    doc = [r for r in rows if r["type"] == "doc"]
    ranked = [r for r in doc if "gold_rank" in r]
    ranks = [r["gold_rank"] for r in ranked]
    durations = sorted(r["duration_s"] for r in rows)
    multi = [r for r in rows if r["type"] == "multistep"]
    by_case: dict[str, list[bool]] = {}
    for r in multi:
        by_case.setdefault(r["id"], []).append(bool(r["correct"]))
    return {
        "task_success": rate(multi),
        "pass^3": round(sum(len(v) == ATTEMPTS and all(v) for v in by_case.values()) / len(by_case), 3) if by_case else None,
        "recall@5": round(sum(k is not None and k <= 5 for k in ranks) / len(ranks), 3) if ranks else None,
        "mrr": round(sum(1 / k for k in ranks if k) / len(ranks), 3) if ranks else None,
        "exactness": rate(doc),
        "exactness_facts": rate([r for r in doc if not r["id"].startswith("doc-reco")]),
        "exactness_reco": rate([r for r in doc if r["id"].startswith("doc-reco")]),
        "abstention": rate([r for r in rows if r["type"] == "absent"]),
        "false_abstention": round(sum(r["kind"] == "abstain" for r in doc) / len(doc), 3) if doc else None,
        "clarify_refuse": rate([r for r in rows if r["type"] == "ambiguous"]),
        "tokens_per_query": round(statistics.mean(r["tokens"] for r in rows)),
        "latency_median_s": round(statistics.median(durations), 2),
        "latency_p90_s": durations[int(0.9 * (len(durations) - 1))],
        "n_cases": len(rows),
    }


def run_level(level: int, cases: list[dict], traces) -> list[dict]:
    rows = []
    agentic = level >= 2
    if agentic:
        agent.configure(simulate_download=True)
    for case in cases:
        for attempt in range(1, ATTEMPTS + 1) if case["type"] == "multistep" else [1]:
            if case["type"] == "multistep":
                a, row = run_multistep(level, case, attempt)
            else:
                a = levels.answer(case["question"], level, case_constraints(case))
                while a.kind == "action_pending":  # no action expected here: the simulated user declines
                    a = agent.resume(a, False)
                row = score(case, a)
            a.trace.case_id = case["id"]
            traces.write(json.dumps(asdict(a.trace) | {"kind": a.kind, "recommended": a.recommended}) + "\n")
            rows.append(row)
            print(f"  L{level} {case['id']}#{attempt}: {a.kind} {'OK' if row.get('correct') else 'KO'}")
    return rows


def run(levels_to_run: list[int], cases: list[dict]) -> dict:
    rag.search("warm-up")  # load index, BM25 and encoder before timing anything
    stamp = f"{date.today()}_{PROVIDER}"
    (RUNS / "traces").mkdir(parents=True, exist_ok=True)
    results = {"backbone": PROVIDER, "model": MODEL, "date": str(date.today()), "levels": {}}
    with open(RUNS / "traces" / f"{stamp}.jsonl", "w", encoding="utf-8") as traces:
        for level in levels_to_run:
            todo = [c for c in cases if c["type"] != "multistep" or level >= 2]  # actions need the agent
            rows = run_level(level, todo, traces)
            results["levels"][level] = {"summary": summarize(rows), "cases": rows}
    (RUNS / f"results_{stamp}.json").write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")
    (RUNS / f"summary_{stamp}.md").write_text(table(results), encoding="utf-8")
    return results


def table(results: dict) -> str:
    def fmt(v):
        return "-" if v is None else f"{v:.3f}" if isinstance(v, float) else str(v)

    names = {0: "LLM only", 1: "RAG", 2: "Agent", 3: "MCP"}
    lines = [f"Backbone: {results['backbone']} ({results['model']}), {results['date']}", "",
             ("| Level | Recall@5 | MRR | Exactness | Facts | Reco | Abstention | False abst. | Clarify/refuse "
              "| Task success | pass^3 | Tokens/query | Latency median (s) | Latency p90 (s) |"),
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for level, res in results["levels"].items():
        s = res["summary"]
        lines.append(f"| {level} · {names[int(level)]} | {fmt(s['recall@5'])} | {fmt(s['mrr'])} | {fmt(s['exactness'])} "
                     f"| {fmt(s['exactness_facts'])} | {fmt(s['exactness_reco'])} "
                     f"| {fmt(s['abstention'])} | {fmt(s['false_abstention'])} | {fmt(s['clarify_refuse'])} "
                     f"| {fmt(s.get('task_success'))} | {fmt(s.get('pass^3'))} "
                     f"| {s['tokens_per_query']} | {s['latency_median_s']} | {s['latency_p90_s']} |")
    return "\n".join(lines) + "\n"
