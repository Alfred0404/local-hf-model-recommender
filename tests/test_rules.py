from hfrec.rules import acceptable_models, best_variant, check, estimate_memory
from hfrec.schemas import Constraints, Hardware

LLM_7B = {"id": "org/llm-7b", "task": "text-generation", "params": 7e9, "library": "transformers",
          "license": "apache-2.0", "languages": ["en", "fr"]}
LLM_13B = {**LLM_7B, "id": "org/llm-13b", "params": 13e9}
LLM_7B_GGUF = {**LLM_7B, "id": "org/llm-7b-gguf",
               "quantized_variants": [{"format": "gguf", "bits": 4, "size_bytes": 4.4e9}]}
SD_TURBO = {"id": "stabilityai/sd-turbo", "task": "text-to-image", "params": 0.865e9, "library": "diffusers",
            "license": "other", "license_name": "sai-nc-community", "languages": ["en"]}
NO_PARAMS = {"id": "org/mystery", "task": "text-classification", "params": None, "weights_size_bytes": 1e9,
             "license": "mit", "languages": ["multilingual"]}

GPU_8 = Hardware(vram_gb=8, ram_gb=16, backend="cuda")
CPU_8 = Hardware(vram_gb=None, ram_gb=8)
CPU_16 = Hardware(vram_gb=None, ram_gb=16)
MAC_16 = Hardware(vram_gb=None, ram_gb=16, backend="mps")


def test_estimate_memory_per_variant():
    assert estimate_memory(LLM_7B) == {"fp32": 33.6, "fp16": 16.8, "int8": 8.4, "int4": 4.62}
    assert set(estimate_memory(SD_TURBO)) == {"fp32", "fp16"}  # diffusers: no on-the-fly int8/int4
    assert estimate_memory(NO_PARAMS) == {"fp32": 1.2, "fp16": 1.2}
    assert estimate_memory(LLM_7B_GGUF)["gguf-q4"] == 5.28


def test_best_variant_depends_on_backend():
    assert best_variant(LLM_7B, GPU_8) == "int4"           # fp16 16.8 and int8 8.4 > 7.2
    assert best_variant(LLM_13B, GPU_8) is None            # int4 8.58 > 7.2
    assert best_variant(SD_TURBO, GPU_8) == "fp16"
    assert best_variant(SD_TURBO, CPU_8) == "fp32"         # 4.15 <= 8 * 0.7 * 0.9 = 5.04
    assert best_variant(SD_TURBO, Hardware(vram_gb=None, ram_gb=6)) is None  # 4.15 > 3.78
    assert best_variant(SD_TURBO, MAC_16) == "fp16"
    assert best_variant(LLM_7B, CPU_16) is None            # CPU runs fp32 only: 33.6
    assert best_variant(LLM_7B_GGUF, CPU_16) == "gguf-q4"  # 5.28 <= 10.08


def test_comfort_needs_wider_margin():
    tight = Hardware(vram_gb=None, ram_gb=7.5)  # fit limit 4.73, comfort limit 3.94
    assert best_variant(SD_TURBO, tight) == "fp32"
    assert best_variant(SD_TURBO, tight, comfort=True) is None


def test_check_reports_each_failed_rule():
    c = Constraints(task="text-generation", hardware=GPU_8, licenses=["mit"], language="de", max_params_b=3)
    r = check(LLM_7B, c)
    assert not r["ok"] and len(r["reasons"]) == 3  # license, language, size (memory fits with int4)
    assert r["variant"] == "int4"


def test_license_matches_license_name():
    assert check(SD_TURBO, Constraints(licenses=["sai-nc-community"]))["ok"]
    assert not check(SD_TURBO, Constraints(licenses=["apache-2.0"]))["ok"]


def test_unknown_values_fail_explicit_constraints():
    assert check(NO_PARAMS, Constraints(language="fr"))["ok"]  # multilingual
    assert not check(NO_PARAMS, Constraints(max_params_b=1))["ok"]
    assert not check({**SD_TURBO, "languages": []}, Constraints(language="en"))["ok"]


def test_acceptable_models():
    models = [LLM_7B, LLM_13B, LLM_7B_GGUF, SD_TURBO, NO_PARAMS]
    c = Constraints(task="text-generation", hardware=GPU_8)
    assert acceptable_models(c, models) == {"org/llm-7b", "org/llm-7b-gguf"}
    assert acceptable_models(Constraints(task="text-generation", hardware=CPU_16), models) == {"org/llm-7b-gguf"}
