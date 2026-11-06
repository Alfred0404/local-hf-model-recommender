<div align="center">

# Conseiller de modèles Hugging Face

![Python](https://img.shields.io/badge/python-3.12-blue.svg)
![PyTorch](https://img.shields.io/badge/PyTorch-2.11-red.svg)
![Ollama](https://img.shields.io/badge/Ollama-local-black.svg)
![Gradio](https://img.shields.io/badge/Gradio-6.31-orange.svg)
![uv](https://img.shields.io/badge/uv-package%20manager-blueviolet.svg)

![License](https://img.shields.io/badge/license-MIT-green.svg)

[Sujet du projet (PDF)](Projet_IA_Generative_2026_1.pdf)

</div>

Cet assistant recommande des **modèles ouverts Hugging Face** en fonction de la tâche visée et de la configuration matérielle de l'utilisateur : RAM, GPU/VRAM, langue, licence et latence. Le projet suit le parcours Texte du mineur IA générative. Il est construit en quatre niveaux, chacun comparé aux précédents sur un même protocole de test :
- **Niveau 0** : LLM seul
- **Niveau 1** : RAG
- **Niveau 2** : agent outillé
- **Niveau 3** : extension par un serveur **MCP**

Les outils retenus à ce stade sont **Ollama** pour exécuter le LLM en local et **Gradio** pour l'interface.

---

## Installation

1. Installer **uv** :
    ```bash
    # Linux / macOS
    curl -LsSf https://astral.sh/uv/install.sh | sh
    # Windows
    powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
    ```
2. Créer l'environnement et installer les dépendances :
    ```bash
    uv sync
    ```
    *Sous Windows et Linux, PyTorch est installé dans sa version CUDA 12.8. Sous macOS, c'est la version standard, qui utilise MPS.*
3. Activer l'environnement *(facultatif, `uv run` suffit)* :
    ```bash
    # Linux
    source .venv/bin/activate
    # macOS
    source .venv/bin/activate
    # Windows
    .venv\Scripts\activate
    ```
4. Installer [Ollama](https://ollama.com/download).
5. Copier `.env.example` vers `.env` et renseigner les variables.
6. *(Alternative sans uv)* Installer les dépendances avec pip :
    ```bash
    pip install -r requirements.txt
    ```

---

## Sources
- [Hugging Face Hub API](https://huggingface.co/docs/huggingface_hub/index)
- [MTEB Leaderboard](https://huggingface.co/spaces/mteb/leaderboard)
- [Ollama](https://ollama.com/)
- [Gradio](https://www.gradio.app/docs)
- [Model Context Protocol](https://modelcontextprotocol.io/)
- [uv](https://docs.astral.sh/uv/)

<p align="center">
	<img src="https://raw.githubusercontent.com/catppuccin/catppuccin/main/assets/footers/gray0_ctp_on_line.svg?sanitize=true" />
</p>
