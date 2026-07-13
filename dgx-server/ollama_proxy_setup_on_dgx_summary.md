
# Using a Linux Jump‑Proxy to Install **Ollama** and Pull `llama3.3:70b` on an NUS DGX Server

> **Scenario**: Direct outbound HTTPS to Cloudflare/Hugging Face is blocked on the DGX. We route traffic through a Linux laptop on NUS Wi‑Fi running **Tinyproxy**.

---

## 1  Architecture at a Glance

```
DGX server  ──► http(s)://172.24.130.196:8888 ──► Tinyproxy (Linux laptop) ──► Internet
```

- **DGX** exports `http_proxy` / `https_proxy` → laptop IP\:port.
- **Ollama daemon** (systemd service) uses `HTTPS_PROXY` env var.
- Tinyproxy forwards long HTTPS streams (Timeout ≥ 7200 s).

---

## 2  Set Up Tinyproxy on the Laptop

```bash
# 1. Install
sudo apt update && sudo apt install tinyproxy

# 2. Configure /etc/tinyproxy/tinyproxy.conf
Port 8888           # listen port
Listen 0.0.0.0      # all interfaces
# Remove / comment Allow 127.0.0.1 lines OR add  Allow <DGX-IP>
Timeout 7200        # 2 h idle timeout for 40 GB blobs

# 3. Open firewall (if enabled)
sudo ufw allow 8888/tcp   # or firewalld equivalent

# 4. Start & enable
sudo systemctl restart tinyproxy
sudo systemctl enable tinyproxy
```

Verify:

```bash
ss -lntp | grep 8888   # should list tinyproxy on 0.0.0.0:8888
```

---

## 3  Configure the DGX Shell

```bash
# Replace with laptop’s WLAN IP (172.24.130.196 here)
export http_proxy="http://172.24.130.196:8888"
export https_proxy="$http_proxy"

# Quick reachability test
curl -x $http_proxy -I https://ollama.com/install.sh
```

Expect `HTTP/1.0 200 Connection established`.

---

## 4  Install Ollama on the DGX

```bash
env http_proxy=$http_proxy https_proxy=$https_proxy     bash <(curl -fsSL https://ollama.com/install.sh)
```

> *Ignore the GPU‑detection warning if **``** works.*

---

## 5  Teach the **Ollama systemd service** to use the proxy

```bash
sudo systemctl edit ollama.service
# Add:
[Service]
Environment="HTTPS_PROXY=http://172.24.130.196:8888"
Environment="https_proxy=http://172.24.130.196:8888"

sudo systemctl daemon-reload
sudo systemctl restart ollama
```

Check:

```bash
systemctl show -p Environment ollama
```

---

## 6  Pull the Large Model (`llama3.3:70b`)

```bash
ollama pull llama3.3:70b      # resumable 42 GB download
# or interactively
ollama run llama3.3:70b
```

Monitor:

```bash
journalctl -u ollama -f       # live log
```

If interrupted, rerun `ollama pull …` – it resumes.

---

## 7  Verification & Usage

| Check                 | Command                                     | Expected                   |
| --------------------- | ------------------------------------------- | -------------------------- |
| Tinyproxy listening   | `ss -lntp \| grep 8888`                     | shows tinyproxy            |
| DGX via proxy IP      | `curl -x $http_proxy https://api.ipify.org` | Returns laptop’s public IP |
| Ollama daemon healthy | `systemctl status ollama`                   | *active (running)*         |
| GPU visible           | `nvidia-smi`                                | lists GPUs                 |
| Chat test             | `ollama run llama3.3:70b`                   | prompt appears             |

---

## 8  Troubleshooting Quick‑Ref

| Symptom                    | Fix                                                                                             |
| -------------------------- | ----------------------------------------------------------------------------------------------- |
| `` during pull           | ➊ Confirm `HTTPS_PROXY` in service, ➋ Increase `Timeout` in Tinyproxy, ➌ Re‑pull (resumes).     |
| Tinyproxy closes at 10 min | `Timeout 7200` in `tinyproxy.conf` + restart.                                                   |
| Service ignores proxy      | Ensure edit path `/etc/systemd/system/ollama.service.d/proxy.conf` exists; run `daemon-reload`. |
| Slow Wi‑Fi                 | Pull on laptop → `ollama export` → `scp` → `ollama import` on DGX.                              |

---

### References

- Meta LLaMA 3 / 3.3 announcement & sizes
- Ollama docs: proxy env vars, export/import, GPU back‑ends
- Tinyproxy man page

> **Author**: Naren & ChatGPT setup guide (May 27 2025)
