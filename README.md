# clean-your-rag

Local search, auto-generated wikis, cited Q&A, and deep research across all Git repositories on a workstation or shared server. Three Python dependencies (`Flask`, `waitress`, `numpy`), SQLite FTS5, NumPy embeddings, vanilla JS, and [Ollama](https://ollama.com). No Docker, no vector database, no cloud APIs.

![Preview](preview.png)

## Quickstart

Requires **Linux or macOS** (WSL on Windows), **Python 3.11+**, `git`, [Ollama](https://ollama.com), and optionally `pdftotext`.

```bash
git clone https://github.com/robinpnalex/clean-your-rag
cd clean-your-rag
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp summer.example.toml summer.toml
```

Edit `roots` in `summer.toml` to point at your repository folders, pull the models, index, and run:

```bash
ollama pull qwen3-embedding:0.6b
ollama pull gemma4:e4b

.venv/bin/python refresh.py
.venv/bin/python library.py
.venv/bin/python vectors.py     # optional: search code and docs by meaning
.venv/bin/python wiki.py        # optional: pre-generate project wikis
.venv/bin/python app.py
```

Embedding a large workspace can take hours the first time (about 10 chunks per second on a GTX 1080). You can stop and resume it, later runs only embed what changed, and search matches words until it is done.

Open `http://127.0.0.1:8765`. Ask in plain words ("how is depth turned into a point cloud") or search exact names (`class PPO`). Search supports inline filters (`repo:`, `path:`, `ext:`/`lang:`, `author:`).

## Deep Research

For questions that span several files or projects, pick **Deep research** in the search box. Up to three agents search and read files at the same time, look again for whatever is still missing, then write a longer cited answer in a few minutes. It uses the same Ollama server and model as Ask by default. The `research` settings in `summer.toml` choose others or turn it off.

Two environment variables help on the Ollama service (`sudo systemctl edit ollama` on Linux):

- `OLLAMA_NUM_PARALLEL=3` lets the agents work at the same time (about 5.5 GB of video memory with `gemma4:e4b`). Without it they take turns.
- `LLAMA_ARG_CACHE_RAM=0` stops Ollama from keeping up to 8 GB of old conversations in RAM.

## Configuration

Machine- and team-specific settings live in `summer.toml` (gitignored; see [summer.example.toml](summer.example.toml)): scan roots, branding, Ollama endpoints/models, optional NVIDIA VRAM gating (`gpu_index`), host allowlist, and ownership/domain rules.

Only files committed at `HEAD` are indexed. Common secret/email patterns are redacted on a best-effort basis, and sensitive filenames (`.env`, `*secret*`, `*private_key*`, etc.) are skipped.

## MCP Server

Expose the local index to coding agents (Claude Code, Codex, Cursor, etc.) over stdio—no extra dependencies and works even when Ollama is stopped:

```json
{
  "mcpServers": {
    "summer": {
      "command": "/path/to/clean-your-rag/.venv/bin/python",
      "args": ["/path/to/clean-your-rag/mcp_server.py"]
    }
  }
}
```

## Deploy & Test

- **Shared server:** Example `systemd` user units, Apache proxy config, and Avahi `.local` announcer are in `deploy/`. There is no built-in login; expose only on `127.0.0.1` or a private LAN/VPN.
- **Tests (offline, no Ollama needed):** `.venv/bin/python -m unittest -v test_explorer test_research`
- **Manual ownership override:** `.venv/bin/python classify.py PROJECT_ID original`

## License

[MIT](LICENSE)
