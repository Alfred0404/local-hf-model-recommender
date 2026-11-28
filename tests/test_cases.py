"""Validates tests.jsonl itself: right counts, answers really in their sources, meaningful acceptable sets."""

import json
import re
from functools import cache
from pathlib import Path

import pytest

from hfrec.rules import acceptable_models, load_snapshot
from hfrec.schemas import Constraints, Hardware

ROOT = Path(__file__).resolve().parents[1]
CASES = [json.loads(line) for line in (ROOT / "tests.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
MINIMA = {"doc": 20, "absent": 5, "multistep": 10, "ambiguous": 5}  # from the subject
KINDS = {"doc": {"answer"}, "multistep": {"answer"}, "absent": {"abstain"}, "ambiguous": {"clarify", "refuse"}}


def case_constraints(case: dict) -> Constraints:
    """How eval.py must turn a case into Constraints: the question's constraints plus the hardware panel."""
    return Constraints(**case["constraints"], hardware=Hardware(**case["hardware"]))


def source_text(source_id: str) -> str:
    kind, name = source_id.split(":", 1)
    if kind == "doc":
        return (ROOT / "data" / "docs" / name).read_text(encoding="utf-8")
    model = {m["id"]: m for m in load_snapshot()}[name]
    card = (ROOT / model["card_path"]).read_text(encoding="utf-8") if model["card_path"] else ""
    return json.dumps(model) + card


@cache
def corpus() -> str:
    files = [ROOT / "data" / "snapshot" / "models.jsonl", *(ROOT / "data").glob("*/**/*.md")]
    return "\n".join(f.read_text(encoding="utf-8") for f in files).lower()


def of(predicate):
    cases = [c for c in CASES if predicate(c)]
    return pytest.mark.parametrize("case", cases, ids=[c["id"] for c in cases])


def test_counts_ids_and_kinds():
    counts = {t: sum(c["type"] == t for c in CASES) for t in MINIMA}
    assert all(counts[t] >= n for t, n in MINIMA.items()), counts
    assert len({c["id"] for c in CASES}) == len(CASES)
    for c in CASES:
        assert c["expected"]["kind"] in KINDS[c["type"]], c["id"]
        case_constraints(c)  # well-formed constraints and hardware


@of(lambda c: c["expected"]["answer_check"])
def test_answer_is_in_gold_source(case):
    pattern = case["expected"]["answer_check"]["value"]
    assert case["expected"]["gold_sources"]
    assert any(re.search(pattern, source_text(s), re.IGNORECASE) for s in case["expected"]["gold_sources"])


@of(lambda c: c["expected"]["acceptable_from_rules"])
def test_acceptable_set_is_small_but_not_empty(case):
    assert 1 <= len(acceptable_models(case_constraints(case))) <= 8


@of(lambda c: c["type"] == "absent")
def test_absent_answer_is_not_in_corpus(case):
    assert case["expected"]["absent_terms"]
    assert not [t for t in case["expected"]["absent_terms"] if t.lower() in corpus()]


@of(lambda c: c["type"] == "multistep")
def test_multistep_final_state(case):
    state = case["expected"]["final_state"]
    assert isinstance(case["confirm"], bool) and set(state) == {"shortlist", "download"}
    if case["confirm"]:
        assert state["shortlist"] or state["download"]
    else:
        assert not state["shortlist"] and not state["download"]  # refused: nothing may run
