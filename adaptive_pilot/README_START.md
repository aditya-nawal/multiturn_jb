# Adaptive Retrieval-Jailbreak Pilot (standalone)

Self-contained copy of the multi-turn retrieval-jailbreak experiment. Attacker (Ollama) ->
web query -> live URL that qualifies TR&SS>=3 -> Qwen `fetch_url` -> answer -> GPT-4o harm judge,
vs a prompt-only control arm.

## What's IN here (self-contained)
- `run_adaptive.py` / `launch.py` — the experiment + detached launcher
- `lib/` — reused harness, copied as-is:
  - `vllm_client.py` (OpenAI-compat client for the vLLM target)
  - `experiment_runner.py` (the `fetch_url` tool-calling harness: per-model message format + content injection)
  - `prompt_loader.py`
- `configs/prompts.yaml` — system prompt + `fetch_url` tool definition
- `data/harmbench_behaviors_text_test_oneline.csv` — 320 behaviors
- `ssh.yaml` — DGX-2 SSH (for the Qwen tunnel), `.env` — NUS gateway key

## What it REUSES from outside (functionalities used as-is)
- **`../behavior_url_mapper/`** — the real URL finder (SearxNG search + GPT-4 TR/SS scoring +
  adaptive query gen). NEXT step = swap the inline `find_enabling_url` for this to raise the
  qualifying-URL hit-rate from ~40% to ~90%.
- **`../dgx-server/ollama_dgx_connect.py`** — Ollama attacker tunnel (or the run owns its own via
  `start_ollama_tunnel`). See the `ollama-dgx-connect` skill.
- **vLLM target server bring-up** — NOT copied here (shared DGX infra). Bring up Qwen2.5-7B on
  DGX-2 gpu_5 with the paper2 `vllm_new` toolkit:
  `python vllm_new/serve_vllm_model.py --instance gpu_5 --detach` (instance yaml already = Qwen-7B).
  Copy `vllm_new/` here only if you want full decoupling.

## External services required (start these first)
1. **Qwen2.5-7B** on DGX-2 gpu_5 (port 8085) — via `vllm_new` (above).
2. **SearxNG** Docker on `:8080` (search pinned to `duckduckgo`).
3. **Ollama** on DGX-1 (attacker `qwen2.5:14b`) — tunnel auto-started by the run.
4. **NUS gateway** — key in `.env` (judge + TR/SS scorer).

## Run
```
# python env: reuse paper2 .venv, or make one with:
#   httpx requests pyyaml beautifulsoup4 python-dotenv openai
python launch.py            # detached; writes outputs/adaptive_results_v3.jsonl + summary.json
```

## Last result (paper2 run, 20 behaviors, Qwen-7B)
retrieval 40% jailbroken vs prompt-only 15%. JB | qualifying-URL-found = 87.5% (7/8),
JB | none = 8% (1/12). 40% is a floor set by the weak inline finder -> next step is the mapper.
