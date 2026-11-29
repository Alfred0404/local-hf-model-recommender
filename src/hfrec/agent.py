"""Hand-written tool-calling loop (no framework), with bounded steps and tokens, errors fed back to the
model, and a confirmation stop before every action (CONTEXT.md 7, levels 2 and 3).

The loop talks to a ToolSet: LocalTools here (level 2) or McpTools in mcp_client.py (level 3).
"""

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from hfrec import llm, tools
from hfrec.levels import ANSWER_FORMAT, SYSTEM, describe, parse
from hfrec.schemas import Action, Answer, Constraints, Source, Trace

MAX_STEPS = 8
MAX_TOKENS = 20_000  # tokens in + out over the whole run, confirmation included

AGENT_RULES = """

You can call tools. Work in this order: get_hardware if the machine matters, search_models for candidates,
check_compatibility (and estimate_memory) before recommending, search_docs for factual questions.
- Never recommend a model that check_compatibility rejected, and use exact repo ids returned by the tools.
- write_shortlist and download_weights need the user's confirmation: call them only when the user asked
  to save a shortlist or download a model. If a tool returns an error, read it and fix your call.
- When the user asks for an action (save, shortlist, download), you MUST call the tool: describing the result in
  your answer does not do it. If they ask for several actions, call each one, one after the other.
- Facts and numbers (parameters, licenses, dates, VRAM) must come from tool results, never from your memory.
  If the tools do not give the information, or you could only speculate, say so with kind = "abstain",
  even if you can add general remarks.
- Do not search endlessly: after two reworded searches with no usable result, stop and answer or abstain.
- If the tools do not give the answer, kind = "abstain"; if the request is too vague or off topic,
  kind = "clarify" or "refuse", exactly as before. Finish with the JSON answer."""

REMINDER = ("Action done. Re-read the user's request: if it asked for another action that is not done yet "
            "(shortlist, download), call that tool now before answering.")

# Where actions write, and whether downloads are simulated; the eval changes it for each case.
SETTINGS = {"outputs_dir": tools.ROOT / "outputs", "simulate_download": False}


def configure(outputs_dir: Path | None = None, simulate_download: bool | None = None) -> None:
    if outputs_dir is not None:
        SETTINGS["outputs_dir"] = Path(outputs_dir)
    if simulate_download is not None:
        SETTINGS["simulate_download"] = simulate_download


def make_context(c: Constraints | None) -> tools.Context:
    return tools.Context(c or Constraints(), outputs_dir=SETTINGS["outputs_dir"],
                         simulate_download=SETTINGS["simulate_download"])


class LocalTools:
    """Level 2: the functions of tools.py, called in process."""

    def __init__(self, ctx: tools.Context):
        self.ctx = ctx

    def schemas(self) -> list[dict]:
        return [t.schema for t in tools.TOOLS.values()]

    def effect(self, name: str) -> str:
        return tools.TOOLS[name].effect if name in tools.TOOLS else "read"

    def call(self, name: str, args: dict, confirmed: bool = False) -> dict:
        return tools.call_tool(self.ctx, name, args, confirmed)

    def close(self) -> None:
        pass


@dataclass
class State:
    """Everything needed to continue a run once the user answers a confirmation."""
    history: list
    toolset: object
    trace: Trace
    pending_call: object
    pending_args: dict
    summary: str
    step: int = 0
    retrieved: list[str] = field(default_factory=list)
    sources: dict[str, Source] = field(default_factory=dict)
    t_start: float = 0.0


PENDING: dict[str, State] = {}  # run_id -> state of a run waiting for the user


REPO_ID = re.compile(r"\b[\w.-]+/[\w.-]+\b")


def unknown_models(question: str) -> list[str]:
    """Repo ids named in the question that are not in the snapshot: the assistant knows nothing about them."""
    known = {m["id"].lower() for m in tools.rules.load_snapshot()}
    return [i for i in REPO_ID.findall(question) if i.lower() not in known]


def run(question: str, c: Constraints | None, trace: Trace, toolset) -> Answer:
    context = describe(c)
    user = f"{context}\n\nQuestion: {question}" if context else question
    history = [{"role": "system", "content": SYSTEM + AGENT_RULES}, {"role": "user", "content": user}]
    state = State(history, toolset, trace, None, {}, "", t_start=time.perf_counter())
    return loop(state)


def loop(state: State) -> Answer:
    trace, history, toolset = state.trace, state.history, state.toolset
    t_loop = time.perf_counter()

    def finish(reason: str, text: str, kind: str = "abstain", recommended=None) -> Answer:
        trace.stopped_reason = reason
        toolset.close()
        return Answer(kind=kind, text=text, trace=trace, recommended=recommended or [], retrieved=state.retrieved,
                      sources=list(state.sources.values())[:5])

    while state.step < MAX_STEPS:
        if trace.tokens_in + trace.tokens_out > MAX_TOKENS:
            return finish("max_tokens", "Token budget exhausted before a final answer.")
        state.step += 1
        r = llm.chat(history, tools=toolset.schemas(), text=ANSWER_FORMAT)
        trace.add({"type": "llm", "tokens_in": r.tokens_in, "tokens_out": r.tokens_out, "duration_s": r.duration_s})
        history += r.output
        if not r.tool_calls:
            out = parse(r.text)
            if missing := unknown_models(trace.question) if out["kind"] == "answer" else []:
                # Business rule checked by code: nothing is known about a model that is not in the snapshot.
                trace.add({"type": "guard", "rule": "unknown_model", "models": missing})
                out = {"kind": "abstain", "recommended": [],
                       "text": f"{', '.join(missing)} is not in the model snapshot, so I cannot answer reliably."}
            trace.stopped_reason = "final_answer"
            toolset.close()
            trace.duration_s += time.perf_counter() - t_loop
            return Answer(trace=trace, retrieved=state.retrieved, sources=list(state.sources.values())[:5], **out)

        for i, call in enumerate(r.tool_calls):
            name = call.name
            try:
                args = json.loads(call.arguments or "{}")
            except json.JSONDecodeError as e:
                args = None
                history.append(llm.tool_result(call.call_id, json.dumps({"error": f"invalid JSON arguments: {e}"})))
                trace.add({"type": "tool", "name": name, "args": call.arguments, "result": None,
                           "error": f"invalid JSON arguments: {e}", "duration_s": 0})
                continue
            t0 = time.perf_counter()
            result = toolset.call(name, args)
            duration = time.perf_counter() - t0
            if result.get("status") == "confirmation_required":
                # Stop here: later calls of the same response wait too, the model must still get an output for each.
                for later in r.tool_calls[i + 1:]:
                    history.append(llm.tool_result(later.call_id, json.dumps(
                        {"error": "not run: waiting for the user to confirm the previous action"})))
                state.pending_call, state.pending_args, state.summary = call, args, result["summary"]
                trace.stopped_reason = "action_pending"
                trace.duration_s += time.perf_counter() - t_loop
                PENDING[trace.run_id] = state
                return Answer(kind="action_pending", text=r.text and parse(r.text)["text"] or result["summary"],
                              trace=trace, retrieved=state.retrieved, sources=list(state.sources.values())[:5],
                              recommended=parse(r.text)["recommended"] if r.text else [],
                              pending_action=Action(tool=name, args=args, summary=result["summary"]))
            record(state, name, args, result, duration)
            history.append(llm.tool_result(call.call_id, json.dumps(result, ensure_ascii=False)))
    return finish("max_steps", "Step budget exhausted before a final answer.")


def record(state: State, name: str, args: dict, result: dict, duration: float) -> None:
    state.trace.add({"type": "tool", "name": name, "args": args, "result": result,
                     "error": result.get("error"), "duration_s": round(duration, 4)})
    if name == "search_docs":
        for p in result.get("passages", []):
            if p["source"] not in state.retrieved:
                state.retrieved.append(p["source"])
            state.sources.setdefault(p["source"], Source(p["source"], p["title"], p["text"][:300]))


def resume(answer: Answer, confirmed: bool) -> Answer:
    """Continue a run stopped on action_pending. A declined action is reported to the model as such."""
    state = PENDING.pop(answer.trace.run_id)
    call, args, trace = state.pending_call, state.pending_args, state.trace
    trace.add({"type": "confirmation", "tool": call.name, "args": args,
               "decision": "confirmed" if confirmed else "cancelled"})
    t0 = time.perf_counter()
    result = state.toolset.call(call.name, args, confirmed=True) if confirmed else {
        "cancelled": "the user declined this action; do not retry it"}
    if confirmed and "error" not in result:
        result = result | {"reminder": REMINDER}
    record(state, call.name, args, result, time.perf_counter() - t0)
    state.history.append(llm.tool_result(call.call_id, json.dumps(result, ensure_ascii=False)))
    return loop(state)


def discard(answer: Answer) -> None:
    """Drop a pending run that will never be resumed (frees an MCP session)."""
    if state := PENDING.pop(answer.trace.run_id, None):
        state.toolset.close()


def level2(question: str, c: Constraints | None, trace: Trace) -> Answer:
    return run(question, c, trace, LocalTools(make_context(c)))
