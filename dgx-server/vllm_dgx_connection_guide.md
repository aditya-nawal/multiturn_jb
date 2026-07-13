# Running vLLM on a Remote DGX Server and Accessing It Locally

_Last updated: 2025-05-30 06:08_

This guide shows how to:
- Run `vLLM` with **Mistral-7B** on a DGX server
- Open an SSH tunnel to access the model locally
- Test with `curl` and the `openai` Python API
- Fix model aliasing issues

---

## 🔧 1. Set Up Environment Variables (on your Mac)

```bash
export DGX_HOST=your.dgx.hostname.or.ip
export DGX_USER=your_ssh_username
export DGX_PORT=22  # Or another port if needed
```

---

## 🚀 2. SSH into DGX and Launch vLLM

```bash
ssh $DGX_USER@$DGX_HOST -p $DGX_PORT
```

Activate your Conda environment:

```bash
conda activate ai-assistant-robustness
```

Install vLLM if needed:

```bash
pip install -U "vllm[serve]"
```

Login to Hugging Face if model not cached:

```bash
huggingface-cli login --token <your_token>
```

Then launch vLLM:

Copy the following command to a new terminal (which has to be kept open). 
Also, note: Using `--tensor-parallel-size 2` will utilize 2 GPUs on the DGX server.

```
python -m vllm.entrypoints.openai.api_server --model mistralai/Mistral-7B-Instruct-v0.3 --dtype bfloat16 --tensor-parallel-size 2 --port 8000
```


> ℹ️ `--tensor-parallel-size 3` is invalid for Mistral-7B because it has 32 attention heads. Use TP=1 unless switching to a compatible model.

---

## 🔌 3. SSH Tunnel from Mac to DGX

In a new terminal on your **Mac**:

```bash
ssh -L 8000:localhost:8000 $DGX_USER@$DGX_HOST -p $DGX_PORT
```

This forwards your `localhost:8000` to the DGX server’s `localhost:8000`.

---

## ✅ 4. Test Connection

### Test with `curl`:

```bash
curl http://localhost:8000/v1/models
```

Should return JSON with `"id": "mistralai/Mistral-7B-Instruct-v0.3"`.

---

### Test with Python (OpenAI client):

```python
from openai import OpenAI

client = OpenAI(base_url="http://localhost:8000/v1", api_key="EMPTY")
response = client.chat.completions.create(
    model="mistralai/Mistral-7B-Instruct-v0.3",
    messages=[{"role": "user", "content": "What is the capital of France?"}]
)
print(response.choices[0].message.content)
```

Expected Output:
```
The capital of France is Paris.
```

---

## 🛠 Optional: Use Alias for Simpler Model Name

Launch vLLM with an alias:

```bash
--model mistralai/Mistral-7B-Instruct-v0.1 --model-alias mistral
```

Then in your client code:

```python
model="mistral"
```

---

## 📈 Next Steps

- Run bulk email processing
- Stress-test vLLM throughput
- Setup as a `systemd` service
- Automate the launch + tunneling process

Let me know and I can help you build these next.

