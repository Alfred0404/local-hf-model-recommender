import pytest

from hfrec.schemas import Answer, Trace


def test_trace_sums_tokens():
    t = Trace(level=2, question="q", backbone="openai", model="m")
    t.add({"type": "llm", "tokens_in": 100, "tokens_out": 20})
    t.add({"type": "tool", "name": "estimate_memory"})
    assert (t.tokens_in, t.tokens_out, len(t.steps)) == (100, 20, 2)


def test_answer_rejects_unknown_kind():
    t = Trace(level=0, question="q", backbone="openai", model="m")
    with pytest.raises(AssertionError):
        Answer(kind="maybe", text="", trace=t)
