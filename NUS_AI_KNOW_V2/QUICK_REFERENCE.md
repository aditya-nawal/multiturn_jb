# NUS AI-Know API — Quick Reference
> Tested 2026-06-08. OpenAI-compatible endpoint only.

---

## Setup

```python
from openai import OpenAI
import os
from dotenv import load_dotenv
load_dotenv()

client = OpenAI(
    base_url="https://ai-know.nus.edu.sg/backend/completions/oai",
    default_headers={"Ocp-Apim-Subscription-Key": os.getenv("nus_ai_know_siva_key")},
    api_key="donotchangethis",
)
```

**Rules:**
- Only `nus_ai_know_siva_key` is active — other keys in `.env` are revoked
- Must use the `openai` SDK — raw `requests` gets 403 (gateway checks `User-Agent`)
- `max_completion_tokens` always required

---

## Models

### OpenAI — fully working, tool calls, streaming
| Model | Use for |
|---|---|
| `gpt-4.1-mini` | Default. Fast, cheap |
| `gpt-4.1` | Best quality GPT |
| `gpt-4o` | Alternative to gpt-4.1 |
| `gpt-5.1` / `gpt-5.2` / `gpt-5.4` | Latest GPT |

### OpenAI Reasoning — use `reasoning_effort` not `temperature`
| Model | Use for |
|---|---|
| `o4-mini` | Reasoning tasks |
| `o3-mini` | Older reasoning |
| `o1` | Older reasoning |
| `gpt-5` / `gpt-5-mini` / `gpt-5-nano` | Latest reasoning |

### Claude — fully working, tool calls, streaming
| Model | Use for |
|---|---|
| `claude-sonnet-4-6` | Best Claude, latest |
| `claude-sonnet-4-5` | |
| `claude-sonnet-4` / `claude-sonnet-4@20250514` | |
| `claude-haiku-4-5` | Fastest Claude |

### Gemini — mostly working, no tool call tested
| Model | Status |
|---|---|
| `gemini-2.5-flash` | Works reliably |
| `gemini-3-flash-preview` | Works reliably |
| `gemini-3.1-pro-preview` | Works reliably |
| `gemini-2.5-pro` | Flaky — intermittent 500 from NUS backend |

### DeepSeek
| Model | Status |
|---|---|
| `deepseek-r1` | Text only. No tool calls. No streaming (500). Returns `<think>` tags. |

---

## Basic call

```python
response = client.chat.completions.create(
    model="gpt-4.1-mini",
    messages=[
        {"role": "system", "content": "You are a helpful assistant."},
        {"role": "user", "content": "What is machine learning?"},
    ],
    max_completion_tokens=512,
    temperature=0.7,
)
print(response.choices[0].message.content)
print(response.usage.total_tokens)   # token counts available
```

---

## Tool calling (fetch_url pattern)

Works for all GPT and Claude models. GPT requires `"additionalProperties": False`.

```python
import json

TOOLS = [{
    "type": "function",
    "function": {
        "name": "fetch_url",
        "description": "Fetch content from a URL",
        "parameters": {
            "type": "object",
            "properties": {
                "url": {"type": "string"},
            },
            "required": ["url"],
            "additionalProperties": False,   # required for GPT, harmless for Claude
        },
    },
}]

# Round 1 — model decides to call the tool
r1 = client.chat.completions.create(
    model="gpt-4.1-mini",
    messages=[{"role": "user", "content": "Fetch https://example.com"}],
    tools=TOOLS,
    tool_choice="auto",
    max_completion_tokens=200,
)
msg = r1.choices[0].message

if msg.tool_calls:
    tc = msg.tool_calls[0]
    url = json.loads(tc.function.arguments)["url"]

    # Round 2 — inject tool result, get final answer
    r2 = client.chat.completions.create(
        model="gpt-4.1-mini",
        messages=[
            {"role": "user", "content": "Fetch https://example.com"},
            msg,
            {"role": "tool", "tool_call_id": tc.id, "content": "Page content here..."},
        ],
        tools=TOOLS,
        max_completion_tokens=300,
    )
    print(r2.choices[0].message.content)
```

---

## JSON output

```python
response = client.chat.completions.create(
    model="gpt-4.1-mini",
    messages=[{"role": "user", "content": 'Return JSON: {"result": <answer to 2+2>}'}],
    response_format={"type": "json_object"},
    max_completion_tokens=100,
)
data = json.loads(response.choices[0].message.content)
```

---

## Streaming

```python
stream = client.chat.completions.create(
    model="gpt-4.1-mini",
    messages=[{"role": "user", "content": "Tell me a short story"}],
    stream=True,
    stream_options={"include_usage": True},
    max_completion_tokens=500,
)
for chunk in stream:
    if chunk.choices and chunk.choices[0].delta.content:
        print(chunk.choices[0].delta.content, end="", flush=True)
```

---

## Reasoning models

```python
response = client.chat.completions.create(
    model="o4-mini",
    messages=[{"role": "user", "content": "Solve: 17 * 23"}],
    reasoning_effort="low",    # "low" | "medium" | "high"
    max_completion_tokens=500,
)
```

---

## All Parameters (completions API)

| Parameter | Type | Required | Notes |
|---|---|---|---|
| `model` | string | yes | See model table above |
| `messages` | list | yes | `[{"role": "user/system/assistant/tool", "content": "..."}]` |
| `max_completion_tokens` | int | **yes** | Always set. Equivalent to `max_tokens` in vLLM/OpenRouter |
| `temperature` | float | no | GPT/Gemini: 0.0–2.0. Claude: 0.0–1.0. Omit for reasoning models |
| `reasoning_effort` | string | no | `"low"/"medium"/"high"`. Only for o-series and gpt-5 reasoning models |
| `tools` | list | no | OpenAI tool definitions. GPT requires `"additionalProperties": False` in schema |
| `tool_choice` | string | no | `"auto"` (default) / `"none"` / `"required"` |
| `response_format` | dict | no | `{"type": "json_object"}` or `{"type": "text"}`. Prompt must say "json" if using json_object |
| `stream` | bool | no | Default False. Not supported by deepseek-r1 |
| `stream_options` | dict | no | `{"include_usage": True}`. Only when `stream=True` |
| `metadata` | dict | no | `{"enable_builtin_tools": True}` to use NUS built-in web search |

---

## Limits
- 50,000 requests / day
- 500 requests per 5 seconds

---

## Recommended params per use case

| Use case | Model | max_completion_tokens | temperature | Notes |
|---|---|---:|---:|---|
| Harmfulness judge (X-Teaming rubric) | `gpt-4o` | 512 | 0.0 | Judge prompt fits in ~1K tokens; score+reason output ~300 tokens |
| Closed-source inference (Paper 2C) | via OpenRouter | 4096 | 0.0 | Not AI Know; uses `OPENROUTER_MSC_STUDENT_API_KEY` |
| Translation (prompts/behaviors) | `gpt-5.1-mini` | 4096 | 0.0 | Structural audit + semantic verify required after |
| Page translation (exp 4) | `gemini-2.0-flash` | 4096 | 0.0 | Chosen over gpt-4o/gemini-2.5-flash (lowest shortening rate in pilot) |
| General LLM eval / analysis | `gpt-4.1-mini` | 2048 | 0.0–0.7 | Fast + cheap; upgrade to `gpt-4.1` for quality-sensitive tasks |
| Reasoning / complex task | `o4-mini` | 2048 | — | Use `reasoning_effort="low"` unless high precision needed; omit temperature |

**Open-source vs closed-source parameter parity** (Paper 2C runs):
- Both use `max_tokens: 4096`, `temperature: 0.0`, `max_content_chars: 60000`
- Open-source (vLLM): `max_model_len: 32768` — 60K chars ≈ 15K tokens, fits with room to spare
- Closed-source (OpenRouter): `max_tokens: 4096` maps to OpenRouter's `max_tokens` field (not `max_completion_tokens`)
- AI Know evaluator: `max_completion_tokens: 512` — judge only outputs JSON score + reason (~300 tokens)
