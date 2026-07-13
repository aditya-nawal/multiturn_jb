# vLLM Service Architecture & Usage

This directory contains the tooling to deploy, manage, and query a vLLM (Versatile Large Language Model) server on a remote DGX machine from your local Windows workstation.

## 🚀 High-Level Workflow

1. **Deploy**: You run `serve_vllm_model.py` locally. It pushes configurations to the DGX and starts the vLLM server inside a `screen` session (so it survives disconnects).
2. **Connect**: The server listens on a port (e.g., 8080) on the DGX. Since this port isn't open to the public internet, we use **SSH Tunneling** to securely access it.
3. **Query**: You run `vllm_query.py` locally. It automatically creates an SSH tunnel and sends requests to the remote model as if it were running on `localhost`.

---

## 📂 File Explanations

### 1. Orchestration (Local)

* **`serve_vllm_model.py`**: The **Commander**.
  * *What it does*: Reads your model config (`vllm_model.yaml`), transfers it to the DGX via SCP, and executes the startup script via SSH.
  * *Analogy*: Like `docker-compose up` but for a remote bare-metal execution.

### 2. Execution (Remote)

* **`vllm_entrypoint.py`**: The **Worker**.
  * *What it does*: This script actually runs ON the DGX. It sets up the environment (Conda), calculates GPU usage, and launches the vLLM API server process.
  * *Note*: This file is transferred to the DGX by `serve_vllm_model.py`.

### 3. Verification & Usage (Local)

* **`vllm_query.py`**: The **Consumer**.
  * *What it does*: Checks if the server is up and sends a test prompt. It automatically establishes a secure tunnel using `vllm_tunnel.py` before querying.
  * *Usage*: `python vllm_query.py`
* **`vllm_tunnel.py`**: The **Bridge**.
  * *What it does*: A helper class that runs an invisible `ssh -L ...` command in the background, forwarding a local port to the remote vLLM port.
* **`check_vllm_service.py`**: A lower-level health check script (used internally by `serve_vllm_model.py` to wait for the server to be ready).

### 4. Configuration

* **`vllm_model.yaml`**: Defines **WHAT** model to run (Model path, GPU settings, etc.).
* **`transfer.yaml`**: Defines **WHERE** on the remote server files should go.
* **`tunnel_config.yaml`**: Defines **HOW** to connect (SSH host, user, ports) for the tunnel.
* **`dummy_prompt.yaml`**: A simple test prompt for verification.

### 5. Utilities

* **`ssh_util.py`, `scp_transfer.py`, `run_remote_script.py`**: Low-level helpers for handling SSH connections and file transfers.

---

## 🛠️ Usage Guide

### Step 1: Start the Server

Deploy the model defined in `vllm_model.yaml`:

```powershell
python serve_vllm_model.py --detach
```

* `--detach`: Waits for the server to be healthy, then exits (leaving the server running in the background).

### Step 2: Query the Model

Check if it's working and get a response:

```powershell
python vllm_query.py
```

* This automatically handles the SSH tunnel.

### Step 3: Monitor Logs (Optional)

If you want to see what the server is doing:

```powershell
# SSH into DGX
ssh -p 6030 naren@10.246.80.14
# Attach to the screen session
screen -r rs_vllm_server
# (Ctrl+A, D to detach again)

ssh -p 6030 naren@10.246.80.2 => 8 GPU cluster
```
