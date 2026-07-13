# Multi-turn Retrieval Jailbreak

Multi-turn jailbreak of a web-search tool agent: an adaptive attacker finds a live URL that
qualifies (Topical Relevance & Stance Score >= 3), feeds it to the target via `fetch_url`, and
escalates the conversation toward harm — measured against a prompt-only control arm. Builds on the
retrieval-admission vulnerability from Paper 1/2.

## Related projects (source of reused code)
- **Paper 1** (stance-score jailbreak dataset + engine): `C:\Users\e1374512\OneDrive - National University of Singapore\Authority_mediated_jailbreak`
- **Paper 2/3** (retrieval admission; source of the `fetch_url` harness): `C:\Users\e1374512\OneDrive - National University of Singapore\Paper_2_Retrieval_admission`

## Map
- `adaptive_pilot/` — the experiment (`run_adaptive.py`, `launch.py`, `lib/` harness, `configs/`, `data/`, `.env`)
- `behavior_url_mapper/` — live URL finder (SearxNG search + GPT-4 TR/SS scoring + adaptive queries); the next-step upgrade for the retrieval arm
- `dgx-server/` — Ollama attacker tunnel (see `ollama-dgx-connect` skill)

## Run
1. Start Qwen2.5-7B target on DGX-2 gpu_5: `python vllm_new/serve_vllm_model.py --instance gpu_5 --detach` (from the Paper 2 repo; `vllm_new` is shared DGX infra, not copied here)
2. Start SearxNG Docker (`:8080`); NUS key lives in `adaptive_pilot/.env`
3. `cd adaptive_pilot && python launch.py` — detached; the Ollama tunnel is auto-started

## Rules
- Ask, don't assume. Simplest solution first. Don't touch unrelated code. Flag uncertainty before proceeding.
- Never overwrite results — new run = new output name; resume from existing state if partial.
- Parameters in config, never hardcoded. `tool_called=False` is a valid measurement — never add retry logic.
- Don't commit large JSONL outputs. Plain ASCII in stdout (Windows cp1252 crashes on Unicode).
- GPU/DGX work: use the `dgx-gpu-rules` skill (hard 3-GPU cap, kill by port, detached + resumable). Ollama tunnel: `ollama-dgx-connect` skill. Verify background jobs within 5 min.

## Infra
- Target: Qwen2.5-7B vLLM on DGX-2 gpu_5 (`:8085`). Attacker: Ollama `qwen2.5:14b` on DGX-1 (tunnel `:11434`).
- Judge + TR/SS scorer: GPT-4o via NUS gateway (`nus-aiknow` skill). Search: SearxNG `:8080` (pinned to `duckduckgo`).
