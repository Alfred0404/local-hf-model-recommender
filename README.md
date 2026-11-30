<div align="center">

# Hugging Face Model Advisor

![Python](https://img.shields.io/badge/python-3.12-blue.svg)
![PyTorch](https://img.shields.io/badge/PyTorch-2.15-red.svg)
![OpenAI](https://img.shields.io/badge/OpenAI-API-black.svg)
![Gradio](https://img.shields.io/badge/Gradio-6.31-orange.svg)
![MCP](https://img.shields.io/badge/MCP-server-purple.svg)
![uv](https://img.shields.io/badge/uv-package%20manager-blueviolet.svg)

![License](https://img.shields.io/badge/license-MIT-green.svg)

[Project brief (PDF, in French)](Projet_IA_Generative_2026_1.pdf)

*Ethan Petain and Alfred de Vulpian · Generative AI minor, ECE · Dr. Issam Falih*

</div>

This assistant recommends **open Hugging Face models** based on the target task and the user's hardware: RAM, GPU/VRAM, language, license and latency. It reads the user's hardware configuration and checks the constraints (memory, license, language) with coded rules. It only downloads a model after the user explicitly confirms. The project follows the Text track and is built in four levels, each compared to the previous ones on the same test protocol:
- **Level 0**: LLM only
- **Level 1**: RAG
- **Level 2**: tool-using agent
- **Level 3**: extension with an **MCP** server

The interface offers a chat where you pick the level, from 0 to 3, and a page that compares the metrics of the four levels.

The tools chosen so far are the **OpenAI API** as the LLM, with **Ollama** as an option for local execution, and **Gradio** for the interface.

---

## Installation

1. Install **uv**:
    ```bash
    # Linux / macOS
    curl -LsSf https://astral.sh/uv/install.sh | sh
    # Windows
    powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
    ```
2. Create the environment and install the dependencies:
    ```bash
    uv sync
    ```
    *PyTorch is only used to compute the RAG embeddings locally: no GPU is required.*
3. Activate the environment *(optional, `uv run` is enough)*:
    ```bash
    # Linux
    source .venv/bin/activate
    # macOS
    source .venv/bin/activate
    # Windows
    .venv\Scripts\activate
    ```
4. Copy `.env.example` to `.env` and set `OPENAI_API_KEY` *(the `gpt-6-luna` model is configured by default)*.
5. *(Optional)* For a local LLM, install [Ollama](https://ollama.com/download) and set `LLM_PROVIDER=ollama`.
6. *(Alternative without uv)* Install the dependencies with pip:
    ```bash
    pip install -r requirements.txt
    ```

---

## Usage

```bash
uv run python app.py      # Gradio interface: assistant (levels 0 to 3), evaluation results, failure analysis
uv run python eval.py     # replays tests.jsonl on the levels and writes runs/
```

Deliverables:
- `tests.jsonl` *(repo root)*: the 48 test cases.
- `runs/`: raw results per level, summaries, failure analysis and JSONL traces (`runs/traces/`).
- `report/`: the report (`rapport.pdf`) and its HTML source (`rapport.html`).

**Level 2 (agent)** is a tool-calling loop written by hand in `src/hfrec/agent.py` (no framework): at most 8 steps and
20 000 tokens, tool errors are sent back to the model, and the two actions (`write_shortlist`, `download_weights`) stop
the loop until the user confirms. Before asking, the code checks the business rules (the models must exist, be
compatible and fit in memory); a refused action is reported to the model instead. Each run is appended to
`runs/traces/` as JSONL. During the evaluation, the user's answer comes from the test case and downloads are only logged.

**Level 3 (MCP)** runs the same loop with the tools fetched from an MCP server (`src/hfrec/mcp_server.py`, stdio),
so levels 2 and 3 differ only by the transport.

To inspect the server or plug it into a client:

```bash
uv run mcp dev src/hfrec/mcp_server.py
```

Claude Desktop (`claude_desktop_config.json`), with the absolute path of this folder:

```json
{"mcpServers": {"hf-model-recommender": {"command": "uv", "args": ["run", "--directory", "/path/to/local-hf-model-recommender", "python", "-m", "hfrec.mcp_server"]}}}
```

The two tools that act return a confirmation request first and only run when called again with `confirmed=true`.

---

## Sources
- [Hugging Face Hub API](https://huggingface.co/docs/huggingface_hub/index)
- [MTEB Leaderboard](https://huggingface.co/spaces/mteb/leaderboard)
- [OpenAI API](https://platform.openai.com/docs)
- [Ollama](https://ollama.com/)
- [Gradio](https://www.gradio.app/docs)
- [Model Context Protocol](https://modelcontextprotocol.io/)
- [uv](https://docs.astral.sh/uv/)

<p align="center">
	<img src="https://raw.githubusercontent.com/catppuccin/catppuccin/main/assets/footers/gray0_ctp_on_line.svg?sanitize=true" />
</p>
