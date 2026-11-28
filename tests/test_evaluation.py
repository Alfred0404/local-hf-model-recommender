from hfrec.evaluation import load_cases, score, summarize
from hfrec.schemas import Answer, Trace

CASES = {c["id"]: c for c in load_cases()}


def ans(kind="answer", text="", recommended=(), retrieved=()):
    trace = Trace(level=1, question="q", backbone="openai", model="m", tokens_in=90, tokens_out=10, duration_s=2.0)
    return Answer(kind=kind, text=text, trace=trace, recommended=list(recommended), retrieved=list(retrieved))


def test_factual_case_checks_pattern_and_gold_rank():
    case = CASES["doc-model-02"]  # finbert license, gold model:ProsusAI/finbert
    row = score(case, ans(text="It is CC BY-NC-SA 4.0 [1].", retrieved=["model:x", "model:ProsusAI/finbert"]))
    assert row["correct"] and row["gold_rank"] == 2
    assert not score(case, ans(text="Apache 2.0"))["correct"]
    assert not score(case, ans(kind="abstain", text="CC BY-NC-SA"))["correct"]  # right words, wrong kind


def test_recommendation_must_be_non_empty_and_all_acceptable():
    case = CASES["doc-reco-01"]  # French text classification, MIT, CPU 8 GB: one acceptable model
    good = "nlptown/bert-base-multilingual-uncased-sentiment"
    assert score(case, ans(recommended=[good]))["correct"]
    assert not score(case, ans(recommended=[good, "org/invented"]))["correct"]
    assert not score(case, ans(recommended=[]))["correct"]


def test_summary_rates_and_level0_has_no_retrieval():
    rows = [score(CASES["doc-model-02"], ans(text="CC BY-NC-SA")),       # correct, no retrieval (level 0)
            score(CASES["doc-model-01"], ans(kind="abstain")),           # false abstention
            score(CASES["absent-01"], ans(kind="abstain")),
            score(CASES["ambiguous-04"], ans(kind="clarify"))]           # either clarify or refuse is accepted
    s = summarize(rows)
    assert (s["recall@5"], s["mrr"]) == (None, None)
    assert (s["exactness"], s["false_abstention"], s["abstention"], s["clarify_refuse"]) == (0.5, 0.5, 1.0, 1.0)
    assert s["tokens_per_query"] == 100 and s["latency_median_s"] == 2.0
