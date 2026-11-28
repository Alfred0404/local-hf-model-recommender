"""Settings from .env and the single LLM client (OpenAI or Ollama, same API)."""

import os
from functools import cache

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

PROVIDER = os.getenv("LLM_PROVIDER", "openai")
MODEL = os.getenv("LLM_MODEL") or ("gpt-6-luna" if PROVIDER == "openai" else "qwen2.5:7b")


@cache
def client() -> OpenAI:
    if PROVIDER == "openai":
        return OpenAI()  # reads OPENAI_API_KEY
    if PROVIDER == "ollama":
        # Ollama ignores the key, but the client requires one.
        return OpenAI(base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1"), api_key="ollama")
    raise ValueError(f"LLM_PROVIDER must be 'openai' or 'ollama', got {PROVIDER!r}")
