"""Gradio interface: assistant (levels 0-3), evaluation results, failure analysis.  Run: uv run python app.py"""

import json
from dataclasses import asdict
from pathlib import Path

import gradio as gr

from hfrec import agent, levels, rules, traces
from hfrec.hardware import detect
from hfrec.schemas import Answer, Constraints, Hardware

RUNS = Path(__file__).parent / "runs"
LEVEL_NAMES = {0: "0 · LLM seul", 1: "1 · RAG", 2: "2 · Agent", 3: "3 · MCP"}
LEVEL_CHOICES = [(name, level) for level, name in LEVEL_NAMES.items()]
TASKS = sorted({m["task"] for m in rules.load_snapshot()})
LICENSES = sorted({m["license"] for m in rules.load_snapshot() if m["license"]})
LANGUAGES = ["fr", "en", "es", "de", "zh", "multilingual"]
BACKENDS = ["cuda", "mps", "cpu"]
KIND_LABELS = {"answer": "Réponse", "abstain": "Abstention", "clarify": "Question de précision",
               "refuse": "Refus", "action_pending": "Action en attente de confirmation"}


# --- helpers ----------------------------------------------------------------------------------

def build_constraints(vram, ram, backend, gpu_name, task, licenses, language, comfort) -> Constraints:
    hw = Hardware(vram_gb=float(vram) if vram else None, ram_gb=float(ram or 8), gpu_name=gpu_name or None,
                  backend=backend)
    return Constraints(task=task or None, hardware=hw, licenses=licenses or None, language=language or None,
                       comfort=bool(comfort))


def cost_line(a: Answer) -> str:
    t = a.trace
    n_tools = sum(s["type"] == "tool" for s in t.steps)
    parts = [f"⏱ {t.duration_s:.1f} s", f"{t.tokens_in + t.tokens_out:,} tokens".replace(",", " ")]
    if t.level >= 2:
        parts.append(f"{n_tools} appel{'s' if n_tools > 1 else ''} d'outils")
    return " · ".join(parts)


def format_answer(a: Answer) -> str:
    out = f"**{KIND_LABELS[a.kind]}**\n\n{a.text}"
    if a.recommended:
        out += "\n\n**Recommandé :** " + ", ".join(f"`{m}`" for m in a.recommended)
    if a.sources:
        out += "\n\n**Sources**\n" + "\n".join(f"- [{i}] `{s.id}` : {s.title}" for i, s in enumerate(a.sources, 1))
    if a.pending_action:
        out += f"\n\n⚠ {a.pending_action.summary}"
    return out + f"\n\n<sub>{cost_line(a)}</sub>"


def trace_view(a: Answer | None) -> dict:
    return asdict(a.trace) | {"kind": a.kind, "recommended": a.recommended} if a else {}


def run_question(question: str, level: int, c: Constraints) -> Answer:
    return levels.answer(question, level, c)


# --- assistant tab ----------------------------------------------------------------------------

def ask(message, history, level, vram, ram, backend, gpu_name, task, licenses, language, comfort, pending):
    history = history or []
    if not message.strip():
        return history, "", pending, gr.update(), gr.update(), gr.update()
    if pending is not None:  # a new question abandons the action still waiting
        agent.discard(pending)
    history = history + [{"role": "user", "content": message}]
    c = build_constraints(vram, ram, backend, gpu_name, task, licenses, language, comfort)
    try:
        a = run_question(message, int(level), c)
    except Exception as e:  # noqa: BLE001  shown to the user instead of a blank screen
        history.append({"role": "assistant", "content": f"**Erreur** : {type(e).__name__}: {e}"})
        return history, "", None, gr.update(visible=False), gr.update(visible=False), {}
    history.append({"role": "assistant", "content": format_answer(a)})
    pending_now = a.kind == "action_pending"
    if not pending_now:
        traces.write(a)
    return history, "", (a if pending_now else None), gr.update(visible=pending_now), gr.update(visible=pending_now), trace_view(a)


def decide(history, pending, confirmed):
    if pending is None:
        return history, None, gr.update(visible=False), gr.update(visible=False), {}
    history = history + [{"role": "user", "content": "✅ Confirmer" if confirmed else "❌ Annuler"}]
    try:
        a = agent.resume(pending, confirmed)
    except Exception as e:  # noqa: BLE001
        history.append({"role": "assistant", "content": f"**Erreur** : {type(e).__name__}: {e}"})
        return history, None, gr.update(visible=False), gr.update(visible=False), {}
    history.append({"role": "assistant", "content": format_answer(a)})
    pending_now = a.kind == "action_pending"
    if not pending_now:
        traces.write(a)
    return history, (a if pending_now else None), gr.update(visible=pending_now), gr.update(visible=pending_now), trace_view(a)


def detect_hardware():
    hw = detect()
    return hw.vram_gb or 0, hw.ram_gb, hw.backend, hw.gpu_name or ""


def compare(question, vram, ram, backend, gpu_name, task, licenses, language, comfort):
    """The same question on the four levels; actions stay unexecuted in this mode."""
    c = build_constraints(vram, ram, backend, gpu_name, task, licenses, language, comfort)
    md, tr = [], []
    for level, name in LEVEL_NAMES.items():
        try:
            a = run_question(question, level, c)
            note = ""
            if a.kind == "action_pending":
                agent.discard(a)
                note = "\n\n*Action non exécutée en mode comparaison.*"
            md.append(f"### {name}\n\n{format_answer(a)}{note}")
            tr.append(trace_view(a))
        except Exception as e:  # noqa: BLE001
            md.append(f"### {name}\n\n**Erreur** : {type(e).__name__}: {e}")
            tr.append({})
    return [*md, *tr]


# --- evaluation tab ---------------------------------------------------------------------------

def result_files() -> list[str]:
    return sorted((p.name for p in RUNS.glob("results_*.json")), reverse=True)


def load_results(name: str | None) -> dict | None:
    return json.loads((RUNS / name).read_text(encoding="utf-8")) if name else None


def fmt(v):
    return "–" if v is None else f"{v:.2f}" if isinstance(v, float) else v


def summary_table(res: dict | None):
    import pandas as pd
    if not res:
        return pd.DataFrame()
    rows = []
    for lv, d in res["levels"].items():
        s = d["summary"]
        rows.append({"Niveau": LEVEL_NAMES[int(lv)], "Recall@5": fmt(s["recall@5"]), "MRR": fmt(s["mrr"]),
                     "Exactitude": fmt(s["exactness"]), "Abstention": fmt(s["abstention"]),
                     "Fausses abst.": fmt(s["false_abstention"]), "Précision/refus": fmt(s["clarify_refuse"]),
                     "Succès tâches": fmt(s.get("task_success")), "pass^3": fmt(s.get("pass^3")),
                     "Tokens/requête": s["tokens_per_query"], "Latence méd. (s)": s["latency_median_s"]})
    return pd.DataFrame(rows)


def cost_benefit(res: dict | None):
    import pandas as pd
    if not res:
        return pd.DataFrame({"Tokens par requête": [], "Exactitude": [], "Niveau": []})
    return pd.DataFrame([{"Tokens par requête": d["summary"]["tokens_per_query"],
                          "Exactitude": d["summary"]["exactness"] or 0, "Niveau": LEVEL_NAMES[int(lv)]}
                         for lv, d in res["levels"].items()])


def by_type(res: dict | None):
    import pandas as pd
    if not res:
        return pd.DataFrame()
    types = ["doc", "absent", "multistep", "ambiguous"]
    rows = []
    for lv, d in res["levels"].items():
        row = {"Niveau": LEVEL_NAMES[int(lv)]}
        for t in types:
            rs = [r for r in d["cases"] if r["type"] == t]
            row[t] = f"{sum(bool(r.get('correct')) for r in rs)}/{len(rs)}" if rs else "–"
        rows.append(row)
    return pd.DataFrame(rows)


def show_run(name):
    res = load_results(name)
    head = f"Backbone : **{res['backbone']}** ({res['model']}), {res['date']}" if res else "Aucun résultat dans `runs/`."
    return head, summary_table(res), cost_benefit(res), by_type(res)


# --- failure analysis tab ---------------------------------------------------------------------

def failing_ids(res: dict, only_failures: bool) -> list[str]:
    ids = list(dict.fromkeys(r["id"] for d in res["levels"].values() for r in d["cases"]))
    if not only_failures:
        return ids
    return [i for i in ids if any(not r.get("correct") for d in res["levels"].values() for r in d["cases"] if r["id"] == i)]


def case_choices(name, only_failures):
    res = load_results(name)
    ids = failing_ids(res, only_failures) if res else []
    return gr.update(choices=ids, value=ids[0] if ids else None)


def find_trace(name: str, level: str, case_id: str) -> dict:
    path = RUNS / "traces" / name.removeprefix("results_").replace(".json", ".jsonl")
    if not path.exists():
        return {}
    rows = [t for t in traces.read(path) if t.get("case_id") == case_id and t["level"] == int(level)]
    return rows[-1] if rows else {}


def show_case(name, case_id):
    res = load_results(name)
    out = []
    for lv, label in LEVEL_NAMES.items():
        d = (res or {}).get("levels", {}).get(str(lv))
        row = next((r for r in (d or {}).get("cases", []) if r["id"] == case_id), None)
        if row is None:
            out += [f"### {label}\n\n*non évalué*", {}]
            continue
        mark = "✓" if row.get("correct") else "✗"
        if row.get("correct"):
            why = ""
        elif row["kind"] == row["expected_kind"]:
            why = f"\n\n*Type attendu (`{row['kind']}`), mais contenu incorrect.*"
        else:
            why = f"\n\n*Attendu : `{row['expected_kind']}`, obtenu : `{row['kind']}`.*"
        reco = f"\n\nRecommandé : {', '.join(row['recommended'])}" if row["recommended"] else ""
        out += [f"### {label} {mark}\n\n{row['text']}{reco}{why}", find_trace(name, str(lv), case_id)]
    return out


# --- layout -----------------------------------------------------------------------------------

def build() -> gr.Blocks:
    files = result_files()
    with gr.Blocks(title="Conseiller de modèles Hugging Face") as demo:
        gr.Markdown("# Conseiller de modèles Hugging Face")
        with gr.Tab("Assistant"):
            pending = gr.State(None)
            with gr.Row():
                with gr.Column(scale=1, min_width=280):
                    level = gr.Dropdown(LEVEL_CHOICES, value=2, label="Niveau")
                    gr.Markdown("**Matériel**")
                    detect_btn = gr.Button("Détecter")
                    vram = gr.Number(value=8, label="VRAM (Go, 0 = pas de GPU)", precision=1)
                    ram = gr.Number(value=16, label="RAM (Go)", precision=1)
                    backend = gr.Dropdown(BACKENDS, value="cuda", label="Backend")
                    gpu_name = gr.Textbox(label="GPU", value="")
                    task = gr.Dropdown(TASKS, value=None, label="Tâche (optionnel)")
                    licenses = gr.Dropdown(LICENSES, value=[], multiselect=True, label="Licences autorisées")
                    language = gr.Dropdown(LANGUAGES, value=None, label="Langue (optionnel)")
                    comfort = gr.Checkbox(label="Confortablement (marge mémoire plus large)")
                    compare_btn = gr.Button("Comparer les niveaux")
                with gr.Column(scale=3):
                    chat = gr.Chatbot(label="Discussion", height=460, render_markdown=True)
                    with gr.Row():
                        confirm_btn = gr.Button("Confirmer", variant="primary", visible=False)
                        cancel_btn = gr.Button("Annuler", visible=False)
                    box = gr.Textbox(label="Question", placeholder="Trouve un modèle d'image qui tient dans 8 Go de VRAM")
                    with gr.Accordion("Trace de la dernière exécution", open=False):
                        trace = gr.JSON(label="Trace")
            inputs = [level, vram, ram, backend, gpu_name, task, licenses, language, comfort]
            detect_btn.click(detect_hardware, None, [vram, ram, backend, gpu_name])
            outs = [chat, box, pending, confirm_btn, cancel_btn, trace]
            box.submit(ask, [box, chat, *inputs, pending], outs)
            decide_outs = [chat, pending, confirm_btn, cancel_btn, trace]
            confirm_btn.click(lambda h, p: decide(h, p, True), [chat, pending], decide_outs)
            cancel_btn.click(lambda h, p: decide(h, p, False), [chat, pending], decide_outs)

            gr.Markdown("### Comparaison des niveaux (la question ci-dessus est envoyée aux 4 niveaux)")
            with gr.Row():
                cmp_md = [gr.Markdown(f"### {n}") for n in LEVEL_NAMES.values()]
            with gr.Accordion("Traces de la comparaison", open=False), gr.Row():
                cmp_tr = [gr.JSON(label=n) for n in LEVEL_NAMES.values()]
            compare_btn.click(compare, [box, *inputs[1:]], [*cmp_md, *cmp_tr])

        with gr.Tab("Évaluation"):
            run_pick = gr.Dropdown(files, value=files[0] if files else None, label="Run")
            head, table, plot, types = (gr.Markdown(), gr.Dataframe(label="Niveaux"),
                                        gr.ScatterPlot(x="Tokens par requête", y="Exactitude", color="Niveau",
                                                       title="Coût / bénéfice", label="Coût / bénéfice"),
                                        gr.Dataframe(label="Réussites par type de cas"))
            run_pick.change(show_run, run_pick, [head, table, plot, types])
            demo.load(show_run, run_pick, [head, table, plot, types])

        with gr.Tab("Analyse des échecs"):
            with gr.Row():
                run_pick2 = gr.Dropdown(files, value=files[0] if files else None, label="Run")
                only_fail = gr.Checkbox(value=True, label="Échecs uniquement")
                case_pick = gr.Dropdown([], label="Cas")
            with gr.Row():
                case_md = [gr.Markdown() for _ in LEVEL_NAMES]
            with gr.Row():
                case_tr = [gr.JSON(label=f"Trace {n}") for n in LEVEL_NAMES.values()]
            for trigger in (run_pick2.change, only_fail.change):
                trigger(case_choices, [run_pick2, only_fail], case_pick)
            demo.load(case_choices, [run_pick2, only_fail], case_pick)
            case_pick.change(show_case, [run_pick2, case_pick],
                             [x for pair in zip(case_md, case_tr, strict=True) for x in pair])
    return demo


if __name__ == "__main__":
    build().queue().launch()
