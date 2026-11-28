import numpy as np

from hfrec import rag
from hfrec.bench_embeddings import scores


def test_split_by_heading_strips_comments_and_caps_size():
    text = "<!-- license -->intro\n## Usage\n" + "x" * 3000 + "\n### Notes\nshort"
    parts = rag.split(text)
    assert parts[0] == ("", "intro")
    assert [h for h, _ in parts[1:]] == ["Usage", "Usage", "Usage", "Notes"]  # 3000 chars -> 3 windows
    assert all(len(body) <= rag.MAX_CHARS for _, body in parts)
    assert "license" not in "".join(body for _, body in parts)


def test_model_sheet_caps_language_list():
    m = {"id": "a/b", "task": "translation", "params": 2e8, "license": "mit", "license_name": None,
         "languages": [f"l{i}" for i in range(30)], "library": "transformers", "gated": False, "downloads": 1}
    sheet = rag.model_sheet(m)
    assert "0.2 B" in sheet and "and 10 more" in sheet and "l25" not in sheet


def test_rrf_rewards_documents_ranked_well_by_both():
    dense, lexical = np.array([1, 2, 3]), np.array([3, 1, 4])
    assert rag.rrf(dense, lexical)[0] == 1  # 1st and 2nd beats 3rd and 1st


def test_scores():
    assert scores([1, 3, None, 6]) == (0.5, (1 + 1 / 3 + 1 / 6) / 4)
