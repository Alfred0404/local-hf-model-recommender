import json

from hfrec import levels
from hfrec.llm import LLMResponse
from hfrec.schemas import Constraints, Hardware


def fake_chat(reply: str):
    def chat(input, tools=None, **kwargs):
        fake_chat.last_input = input
        return LLMResponse(text=reply, tool_calls=[], output=[], tokens_in=100, tokens_out=20, duration_s=0.5)
    return chat


def test_level0_returns_structured_answer_with_trace(monkeypatch):
    reply = json.dumps({"kind": "answer", "text": "Use X [1].", "recommended": ["org/x"]})
    monkeypatch.setattr(levels.llm, "chat", fake_chat(reply))
    c = Constraints(task="text-generation", hardware=Hardware(vram_gb=8, ram_gb=16, backend="cuda"), licenses=["mit"])
    a = levels.answer("Which LLM?", 0, c)
    assert (a.kind, a.recommended, a.sources) == ("answer", ["org/x"], [])
    assert (a.trace.level, a.trace.tokens_in, a.trace.tokens_out, a.trace.stopped_reason) == (0, 100, 20, "final_answer")
    user_msg = fake_chat.last_input[1]["content"]
    assert "8 GB VRAM" in user_msg and "mit" in user_msg and "Which LLM?" in user_msg


def test_malformed_output_falls_back_to_plain_text(monkeypatch):
    monkeypatch.setattr(levels.llm, "chat", fake_chat("not json"))
    a = levels.answer("hi", 0)
    assert (a.kind, a.text, a.recommended) == ("answer", "not json", [])


def test_describe_cpu_only():
    text = levels.describe(Constraints(hardware=Hardware(vram_gb=None, ram_gb=8), language="fr", comfort=True))
    assert "no dedicated GPU" in text and "8 GB RAM" in text and "fr" in text and "comfortably" in text
