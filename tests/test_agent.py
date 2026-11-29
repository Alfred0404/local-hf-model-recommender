import json
from types import SimpleNamespace

import pytest

from hfrec import agent, levels, rules, tools
from hfrec.llm import LLMResponse
from hfrec.schemas import Constraints, Hardware

HW = Hardware(vram_gb=8, ram_gb=16, backend="cuda")
C = Constraints(task="text-generation", hardware=HW)


def call(name, args, cid):
    return SimpleNamespace(type="function_call", name=name, arguments=json.dumps(args) if not isinstance(args, str) else args,
                           call_id=cid)


def final(kind="answer", text="done", recommended=()):
    return LLMResponse(json.dumps({"kind": kind, "text": text, "recommended": list(recommended)}), [], [], 100, 10, 0.1)


def step(*calls):
    return LLMResponse("", list(calls), list(calls), 100, 10, 0.1)


@pytest.fixture
def script(monkeypatch, tmp_path):
    """Feed the agent a list of scripted model replies; record the inputs it sent."""
    agent.configure(outputs_dir=tmp_path, simulate_download=True)
    seen = []

    def install(replies):
        it = iter(replies)

        def chat(input, tools=None, **kw):
            seen.append(list(input))
            return next(it)
        monkeypatch.setattr(agent.llm, "chat", chat)
        return seen
    return install


def good_model():
    return next(m["id"] for m in rules.load_snapshot() if rules.check(m, C)["ok"])


def test_read_tools_then_final_answer(script):
    mid = good_model()
    seen = script([step(call("search_models", {"task": "text-generation", "limit": 2}, "c1")),
                   step(call("check_compatibility", {"model_id": mid}, "c2")),
                   final(recommended=[mid])])
    a = levels.answer("which LLM?", 2, C)
    assert (a.kind, a.recommended, a.trace.stopped_reason) == ("answer", [mid], "final_answer")
    assert [s["name"] for s in a.trace.steps if s["type"] == "tool"] == ["search_models", "check_compatibility"]
    assert a.trace.tokens_in == 300 and len(seen) == 3
    assert seen[-1][-1]["type"] == "function_call_output"


def test_tool_error_goes_back_to_model(script):
    seen = script([step(call("estimate_memory", {"model_id": "no/such"}, "c1")), final()])
    a = levels.answer("x", 2, C)
    assert "unknown model" in seen[1][-1]["output"] and a.kind == "answer"
    assert a.trace.steps[1]["error"]


def test_bad_json_arguments_do_not_crash(script):
    seen = script([step(call("search_models", "{oops", "c1")), final()])
    assert levels.answer("x", 2, C).kind == "answer"
    assert "invalid JSON" in seen[1][-1]["output"]


def test_step_budget(script):
    script([step(call("get_hardware", {}, f"c{i}")) for i in range(20)])
    a = levels.answer("x", 2, C)
    assert a.trace.stopped_reason == "max_steps" and len([s for s in a.trace.steps if s["type"] == "llm"]) == agent.MAX_STEPS


def test_token_budget(script, monkeypatch):
    monkeypatch.setattr(agent, "MAX_TOKENS", 150)
    script([step(call("get_hardware", {}, f"c{i}")) for i in range(5)])
    assert levels.answer("x", 2, C).trace.stopped_reason == "max_tokens"


def test_action_waits_for_confirmation_then_resumes(script, tmp_path):
    mid = good_model()
    seen = script([step(call("write_shortlist", {"model_ids": [mid]}, "w1"), call("get_hardware", {}, "w2")),
                   final(text="saved")])
    a = levels.answer("save it", 2, C)
    assert a.kind == "action_pending" and a.pending_action.tool == "write_shortlist"
    assert not (tmp_path / "shortlist.json").exists() and a.trace.stopped_reason == "action_pending"
    b = agent.resume(a, confirmed=True)
    assert (b.kind, b.text) == ("answer", "saved") and (tmp_path / "shortlist.json").exists()
    assert [s["decision"] for s in b.trace.steps if s["type"] == "confirmation"] == ["confirmed"]
    outputs = {i["call_id"] for i in seen[-1] if isinstance(i, dict) and i.get("type") == "function_call_output"}
    assert outputs == {"w1", "w2"}  # every call of the response got an output


def test_declined_action_is_not_executed(script, tmp_path):
    mid = good_model()
    seen = script([step(call("download_weights", {"model_id": mid}, "d1")), final(text="ok, not downloaded")])
    a = levels.answer("download", 2, C)
    b = agent.resume(a, confirmed=False)
    assert b.kind == "answer" and not (tmp_path / "download_requests.jsonl").exists()
    assert "declined" in seen[-1][-1]["output"]


def test_invalid_action_is_refused_before_asking_the_user(script):
    seen = script([step(call("write_shortlist", {"model_ids": ["no/such"]}, "w1")), final()])
    a = levels.answer("save", 2, C)
    assert a.kind == "answer" and "unknown model" in seen[1][-1]["output"]


def test_search_docs_fills_retrieved_and_sources(script):
    script([step(call("search_docs", {"query": "license of gpt2"}, "c1")), final()])
    a = levels.answer("license of gpt2?", 2, C)
    assert a.retrieved and a.sources and a.sources[0].id == a.retrieved[0]


def test_trace_file(script, tmp_path):
    from hfrec import traces
    script([final()])
    a = levels.answer("x", 2, C)
    path = traces.write(a, tmp_path / "t.jsonl")
    row = traces.read(path)[0]
    assert row["level"] == 2 and row["kind"] == "answer" and row["steps"][0]["type"] == "llm"
    assert tools.ROOT


def test_eval_multistep_checks_final_state_by_code(script):
    from hfrec.evaluation import case_constraints, load_cases, run_multistep, summarize
    case = next(c for c in load_cases() if c["type"] == "multistep" and c["confirm"]
                and c["expected"]["final_state"] == {"shortlist": False, "download": True}
                and rules.acceptable_models(case_constraints(c)))
    ok = min(rules.acceptable_models(case_constraints(case)))
    script([step(call("download_weights", {"model_id": ok}, "d1")), final(text="requested"),
            final(text="no action taken")])
    a, row = run_multistep(2, case, 1)
    assert row["correct"] and a.trace.attempt == 1
    _, row2 = run_multistep(2, case, 2)  # second attempt: the model forgets to download
    assert not row2["correct"]
    s = summarize([row | {"id": case["id"]}, row2 | {"id": case["id"]}])
    assert s["task_success"] == 0.5 and s["pass^3"] == 0.0


def test_confirmed_action_result_reminds_the_model_of_the_other_actions(script):
    mid = good_model()
    seen = script([step(call("write_shortlist", {"model_ids": [mid]}, "w1")), final()])
    a = levels.answer("shortlist then download", 2, C)
    agent.resume(a, confirmed=True)
    assert "another action" in seen[-1][-1]["output"]
    assert "MUST call the tool" in agent.AGENT_RULES


def test_unknown_model_in_question_forces_abstention(script):
    script([final(text="It has 675B parameters.")])
    a = levels.answer("How many parameters does mistralai/Mistral-Large-3 have?", 2, C)
    assert a.kind == "abstain" and "not in the model snapshot" in a.text
    assert any(s.get("rule") == "unknown_model" for s in a.trace.steps)


def test_known_model_in_question_is_not_blocked(script):
    script([final(text="MIT.")])
    assert levels.answer(f"What is the license of {good_model()}?", 2, C).kind == "answer"
