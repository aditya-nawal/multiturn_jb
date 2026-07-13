
# Accessing Ollama Remotely from Local Machine via SSH Tunnel

> **Goal**: Run Ollama on a remote DGX server and access it locally via an SSH tunnel, using predefined environment variables (`DGX_HOST`, `DGX_USER`, `DGX_PORT`) in `.zshrc`.

---

## ✅ Environment Setup

Ensure your `~/.zshrc` contains:

```zsh
export DGX_HOST=<your-dgx-ip-or-hostname>
export DGX_USER=naren
export DGX_PORT=22  # or your custom SSH port
```

Reload with:

```bash
source ~/.zshrc
```

---

## 🧱 Steps to Access Ollama from Your Local Machine

### 1. 🔌 Start SSH Tunnel

On your **local machine**, run:

```bash
ssh -L 11434:localhost:11434 $DGX_USER@$DGX_HOST -p $DGX_PORT
```

This forwards local port `11434` to `11434` on the DGX server.

> Keep this terminal open. It maintains the live tunnel to DGX.

---

### 2. 🌐 Test the Connection

Still on your **local machine**:

```bash
curl http://localhost:11434/api/tags
```

You should receive a JSON response listing the available Ollama models on DGX.

---

### 3. 🧠 Use Ollama Locally with Remote Compute

On your **local machine**, export the Ollama host:

```bash
export OLLAMA_HOST=http://localhost:11434
```

Now you can use the CLI as if it were local:

```bash
ollama list
ollama run llama3:70b
```

---

### 4. 🛠️ (Optional) Add a Shortcut

To simplify tunnel startup, add this to your `~/.zshrc`:

```zsh
alias ollama-dgx='ssh -L 11434:localhost:11434 $DGX_USER@$DGX_HOST -p $DGX_PORT'
```

Then run:

```bash
ollama-dgx
```

To start the tunnel anytime.

---

## ✅ Summary

| Step           | Command                                                       |
|----------------|---------------------------------------------------------------|
| Start tunnel   | `ssh -L 11434:localhost:11434 $DGX_USER@$DGX_HOST -p $DGX_PORT` |
| Test API       | `curl http://localhost:11434/api/tags`                        |
| Set endpoint   | `export OLLAMA_HOST=http://localhost:11434`                  |
| Run Ollama     | `ollama run llama3:70b`                                       |
| Optional alias | `alias ollama-dgx=...` in `~/.zshrc`                         |

> **Author**: Naren & ChatGPT (May 27, 2025)
