from types import SimpleNamespace as File

from hfrec.snapshot import gguf_variants, mteb_scores, weights_size


def test_weights_size_takes_one_format_only():
    # same weights in three frameworks: count pytorch only, never the sum
    files = [File(rfilename="flax_model.msgpack", size=250), File(rfilename="pytorch_model.bin", size=251),
             File(rfilename="tf_model.h5", size=252)]
    assert weights_size(files) == 251


def test_weights_size_sums_shards_and_prefers_safetensors():
    files = [File(rfilename="model-00001-of-00002.safetensors", size=5),
             File(rfilename="model-00002-of-00002.safetensors", size=3),
             File(rfilename="pytorch_model.bin", size=8)]
    assert weights_size(files) == 8  # 5 + 3, the .bin copy ignored
    assert weights_size([File(rfilename="README.md", size=1)]) is None


def test_weights_size_onnx_takes_largest_variant():
    files = [File(rfilename="onnx/model.onnx", size=90), File(rfilename="onnx/model_quantized.onnx", size=23)]
    assert weights_size(files) == 90


def test_gguf_variants_parse_bits_and_keep_smallest_per_width():
    files = [File(rfilename="M-Q4_K_M.gguf", size=5), File(rfilename="M-Q4_K_S.gguf", size=4),
             File(rfilename="M-Q8_0.gguf", size=9), File(rfilename="M-BF16.gguf", size=18),
             File(rfilename="M-IQ2_XS.gguf", size=3), File(rfilename="M-Q4_K_M-00001-of-00002.gguf", size=2)]
    assert [(v["bits"], v["size_bytes"]) for v in gguf_variants(files)] == [(2, 3), (4, 4), (8, 9), (16, 18)]


def test_mteb_scores_average_mteb_results_only():
    card = {"model-index": [{"results": [
        {"dataset": {"type": "mteb/sts"}, "metrics": [{"value": 80}]},
        {"dataset": {"type": "mteb/nq"}, "metrics": [{"value": 60}]},
        {"dataset": {"type": "squad"}, "metrics": [{"value": 99}]},
    ]}]}
    assert mteb_scores(card) == {"mteb_avg": 70.0, "mteb_n": 2}
    assert mteb_scores({}) == {"mteb_avg": None, "mteb_n": 0}
