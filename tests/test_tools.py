import json

from hfrec import tools
from hfrec.schemas import Constraints, Hardware

HW = Hardware(vram_gb=8, ram_gb=16, backend="cuda")


def ctx(tmp_path, **kw):
    return tools.Context(Constraints(hardware=HW, **kw), outputs_dir=tmp_path, simulate_download=True)


def first_model(task, **kw):
    from hfrec import rules
    return next(m for m in rules.load_snapshot() if m["task"] == task and rules.check(m, Constraints(task=task, hardware=HW, **kw))["ok"])


def test_every_tool_has_an_effect_and_flat_schema():
    assert {t.effect for t in tools.TOOLS.values()} == {"read", "write", "irreversible"}
    assert sum(t.effect != "read" for t in tools.TOOLS.values()) == 2
    for t in tools.TOOLS.values():
        assert t.schema["type"] == "function" and t.schema["name"] == t.name and "parameters" in t.schema


def test_argument_validation_comes_back_as_error(tmp_path):
    c = ctx(tmp_path)
    assert "missing" in tools.run_tool(c, "estimate_memory", {})["error"]
    assert "unknown argument" in tools.run_tool(c, "estimate_memory", {"model_id": "x", "foo": 1})["error"]
    assert "type" in tools.run_tool(c, "estimate_memory", {"model_id": 3})["error"]
    assert "unknown tool" in tools.run_tool(c, "nope", {})["error"]
    assert "unknown model" in tools.run_tool(c, "estimate_memory", {"model_id": "no/such"})["error"]


def test_read_tools(tmp_path):
    c = ctx(tmp_path)
    assert tools.run_tool(c, "get_hardware", {})["backend"] == "cuda"
    found = tools.run_tool(c, "search_models", {"task": "text-to-image", "limit": 3})
    assert len(found["models"]) == 3 and all(m["task"] == "text-to-image" for m in found["models"])
    mid = found["models"][0]["id"]
    assert "gb_per_variant" in tools.run_tool(c, "estimate_memory", {"model_id": mid})
    assert "ok" in tools.run_tool(c, "check_compatibility", {"model_id": mid})
    assert tools.run_tool(c, "compare_benchmarks", {"model_ids": [mid]})["models"][0]["model_id"] == mid


def test_action_needs_confirmation_then_writes(tmp_path):
    m = first_model("text-generation")
    c = ctx(tmp_path, task="text-generation")
    args = {"model_ids": [m["id"]], "rationale": "fits"}
    r = tools.call_tool(c, "write_shortlist", args)
    assert r["status"] == "confirmation_required" and not (tmp_path / "shortlist.json").exists()
    r = tools.call_tool(c, "write_shortlist", args, confirmed=True)
    assert json.loads((tmp_path / "shortlist.json").read_text())["models"] == [m["id"]]


def test_actions_refused_by_code_when_rules_broken(tmp_path):
    c = ctx(tmp_path, task="text-generation")
    assert "unknown model" in tools.call_tool(c, "write_shortlist", {"model_ids": ["no/such"]})["error"]
    assert "empty" in tools.call_tool(c, "write_shortlist", {"model_ids": []})["error"]
    too_big = next(m for m in tools.rules.load_snapshot() if m["task"] == "text-generation"
                   and not tools.rules.check(m, c.constraints)["ok"])
    r = tools.call_tool(c, "download_weights", {"model_id": too_big["id"]}, confirmed=True)
    assert "not compatible" in r["error"] and not (tmp_path / "download_requests.jsonl").exists()


def test_simulated_download_is_logged_not_done(tmp_path):
    m = first_model("text-generation")
    c = ctx(tmp_path, task="text-generation")
    assert tools.call_tool(c, "download_weights", {"model_id": m["id"]})["status"] == "confirmation_required"
    assert tools.call_tool(c, "download_weights", {"model_id": m["id"]}, confirmed=True)["simulated"]
    assert json.loads((tmp_path / "download_requests.jsonl").read_text())["model_id"] == m["id"]


def test_context_roundtrip_through_env(tmp_path):
    c = ctx(tmp_path, licenses=["mit"], language="fr")
    back = tools.Context.from_env(c.to_env())
    assert back.constraints == c.constraints and back.outputs_dir == tmp_path and back.simulate_download


def test_check_compatibility_uses_only_the_user_filters(tmp_path):
    mid = first_model("text-generation", licenses=["mit"])["id"]
    c = ctx(tmp_path, task="text-generation", licenses=["mit"])
    assert tools.run_tool(c, "check_compatibility", {"model_id": mid})["ok"]
    # the model cannot add a constraint of its own any more
    assert "unknown argument" in tools.run_tool(c, "check_compatibility", {"model_id": mid, "constraints": {}})["error"]
