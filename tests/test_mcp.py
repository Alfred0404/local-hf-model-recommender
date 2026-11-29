import json

from test_agent import C, call, final, good_model, script, step  # noqa: F401  (script is a fixture)

from hfrec import agent, levels, mcp_client, tools


def test_level3_same_loop_over_mcp(script, tmp_path):  # noqa: F811
    mid = good_model()
    seen = script([step(call("get_hardware", {}, "c1")),
                   step(call("write_shortlist", {"model_ids": [mid], "rationale": "r"}, "w1")),
                   final(text="saved")])
    a = levels.answer("save a shortlist", 3, C)
    try:
        assert a.kind == "action_pending" and a.pending_action.tool == "write_shortlist"
        assert not (tmp_path / "shortlist.json").exists()
        hw = json.loads(seen[1][-1]["output"])
        assert hw["backend"] == "cuda"  # context went through the MCP server process
        b = agent.resume(a, confirmed=True)
    finally:
        agent.discard(a)
    assert b.kind == "answer" and json.loads((tmp_path / "shortlist.json").read_text())["models"] == [mid]


def test_mcp_exposes_tools_and_hides_confirmed(tmp_path):
    t = mcp_client.McpTools(tools.Context(C, outputs_dir=tmp_path))
    try:
        names = {s["name"] for s in t.schemas()}
        assert names == set(tools.TOOLS)
        assert {n: t.effect(n) for n in names} == {n: tools.TOOLS[n].effect for n in names}
        assert all("confirmed" not in s["parameters"]["properties"] for s in t.schemas())
        assert "error" in t.call("estimate_memory", {"model_id": "no/such"})
    finally:
        t.close()
