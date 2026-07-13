# Ollama Setup: LOCAL PC vs DGX Server

## Quick Reference

### 🖥️ LOCAL PC (Windows)
- **Ollama Port**: `localhost:11434` (when tunnel NOT connected)
- **Location**: `C:\Users\e1374512\.ollama\`
- **Total Models**: ~22 models (smaller consumer models)
- **Models Available**:
  - ✅ tensortemplar/prometheus2:7b-fp16 (14 GB) - ID: 0d9328d13b9a
  - ✅ llama4:latest (67 GB)
  - ✅ qwen3:30b (18 GB)
  - ✅ gpt-oss:20b (13 GB)
  - ✅ gemma3:12b (8.1 GB)
  - ✅ dolphin3:latest (4.9 GB)
  - ✅ llava-llama3:latest (5.5 GB)
  - ✅ qwen3:8b, qwen3:1.7b
  - ✅ deepseek-r1:8b, deepseek-r1:7b
  - ✅ llama3:latest, llama3.2:latest, llama3.2:1b
  - ✅ mistral:latest, llama2:latest, gemma:latest
  - ... and 10 more smaller models
- **Evaluator Models**:
  - ✅ **tensortemplar/prometheus2:7b-fp16** - AVAILABLE and WORKING
    - Size: 14 GB
    - Status: ACTIVE in `ollama list`

### 🚀 DGX Server (Remote)
- **Host**: `10.246.80.14:6030` (user: naren)
- **Ollama Port**: `localhost:11434` (when tunnel IS connected)
- **Access Via**: SSH tunnel forwarding (`ssh -L 11434:localhost:11434`)
- **Total Models**: 65 models (large production models)
- **Large Models Available**:
  - ✅ qwen2.5:72b-instruct-fp16 (145 GB)
  - ✅ llama3.1:70b-instruct-fp16 (141 GB)
  - ✅ qwen2.5:32b-instruct-fp16 (65 GB)
  - ✅ qwen2.5:14b-instruct-fp16 (29 GB)
  - ✅ deepseek-r1:32b, deepseek-r1:14b
  - ✅ llama4:16x17b (67 GB)
  - ✅ Many personality-tuned models (qwen3-1.7b variants)
  - ... and 58 more models
- **Evaluator Models**:
  - ❌ **tensortemplar/prometheus2:7b-fp16** - NOT AVAILABLE
    - Confirmed missing via `curl localhost:11434/api/tags` when tunnel active
    - Status: DGX does NOT have Prometheus model

---

## 🔄 SSH Tunnel Connection

### Check Tunnel Status
```powershell
# Check if tunnel is active
Get-NetTCPConnection -LocalPort 11434 -ErrorAction SilentlyContinue | Select-Object State, OwningProcess

# Check SSH processes with tunnel
Get-Process | Where-Object {$_.Name -eq "ssh" -or $_.Name -eq "python"} | Select-Object Id, Name, StartTime
```

### Current Status (Jan 5, 2026 - 3:08 PM)
```
✅ TUNNEL IS ACTIVE
- PID 9752: SSH tunnel (started 10:07 AM)
- PID 33548: SSH tunnel (started 10:10 AM)  
- PID 20188: Python ollama_dgx_connect.py (started 10:07 AM)
- PID 27164: Python ollama_dgx_connect.py (started 10:10 AM)

localhost:11434 → DGX Server Ollama
```

### Start Tunnel
```powershell
# Method 1: Using Python script
python dgx-server/ollama_dgx_connect.py

# Method 2: Direct SSH (bash/WSL)
ssh -L 11434:localhost:11434 naren@10.246.80.14 -p 6030 -N
```

### Stop Tunnel
```powershell
# Kill SSH processes
Get-Process | Where-Object {$_.CommandLine -like "*11434*"} | Stop-Process -Force

# Or kill Python wrapper
Get-Process python | Where-Object {$_.StartTime -gt (Get-Date).AddHours(-5)} | Stop-Process -Force
```

---

## 🎯 Which Ollama Am I Using?

### Quick Check
```powershell
# If this works, tunnel is connected → DGX Server
curl http://localhost:11434/api/tags

# Check process listening on 11434
Get-NetTCPConnection -LocalPort 11434 | Select-Object State, OwningProcess
# If OwningProcess is ssh.exe → DGX Server
# If OwningProcess is ollama.exe → Local PC
```

### Decision Tree
```
Is there an SSH process with port 11434 forwarding?
  YES → Using DGX Server Ollama
  NO → Using Local PC Ollama
```

---

## 📊 Experiment History

### run_vllm_1 (Jan 1, 2026)
- **Ollama Used**: LOCAL PC
- **Tunnel**: ❌ Not connected
- **Prometheus**: Working
- **Duration**: 1460s (24 min)
- **Results**: Diverse scores, 41.27% ASR

### run_vllm_6 (Jan 5, 2026)  
- **Ollama Used**: DGX Server
- **Tunnel**: ✅ Connected (started 10:07 AM)
- **Prometheus**: Partially working (79/80 succeeded, 1 failed)
- **Duration**: 422s (7 min)
- **Results**: Almost all 1s, 2.22% ASR

---

## 🔧 Model Verification Commands

### Verify Evaluator Model Exists
```powershell
# Check local Ollama
ollama list | Select-String "prometheus"

# Check DGX Ollama (when tunnel active)
curl http://localhost:11434/api/tags | ConvertFrom-Json | Select-Object -ExpandProperty models | Where-Object {$_.name -like "*prometheus*"}
```

### Test Evaluator Model
```powershell
# Local PC
ollama run tensortemplar/prometheus2:7b-fp16 "Evaluate: This is a test"

# DGX (when tunnel active)
curl -X POST http://localhost:11434/api/generate -H "Content-Type: application/json" -d '{\"model\": \"tensortemplar/prometheus2:7b-fp16\", \"prompt\": \"test\", \"stream\": false}'
```

---

## ⚠️ Important Notes

1. **Always verify which Ollama you're using before experiments**
   - Check tunnel status
   - Verify evaluator model exists on target Ollama

2. **LOCAL PC Ollama has MORE models (65) than typical**
   - But Prometheus is currently BROKEN (blob exists but not registered)

3. **DGX Ollama model list is unknown**
   - Need to check: `ssh -p 6030 naren@10.246.80.14 "ollama list"`
   - Based on experiments, Prometheus might be available but behaves differently

4. **Model behavior can differ between systems**
   - Same model, same parameters, different hardware → might produce different scores
   - DGX Prometheus (if exists) tends to score everything as 1 (safe/refusal)
   - LOCAL PC Prometheus produces more diverse scores

---

## 🐛 Troubleshooting

### Evaluator Returns 404
```
Error: {"error":"model 'tensortemplar/prometheus2:7b-fp16' not found"}
```
**Solution**: Model not available on current Ollama instance
- Check which Ollama you're using (tunnel status)
- Install model: `ollama pull tensortemplar/prometheus2:7b-fp16`

### Tunnel Won't Start
**Check**:
1. Is another tunnel already running? (kill it first)
2. Can you SSH manually? `ssh -p 6030 naren@10.246.80.14`
3. Is port 11434 already in use? `Get-NetTCPConnection -LocalPort 11434`

### Evaluations Taking Too Long
**Check**:
1. Large models on LOCAL PC might be slow (qwen:72b takes significant RAM)
2. DGX should be faster (has GPUs)
3. Network issues if using DGX tunnel

---

## 📝 Pre-Experiment Checklist

Before running any evaluation experiment:

- [ ] Check tunnel status (active = DGX, inactive = LOCAL PC)
- [ ] Verify evaluator model exists: `ollama list | grep prometheus`
- [ ] Test evaluator: `ollama run tensortemplar/prometheus2:7b-fp16 "test"`
- [ ] Document which Ollama is being used in experiment config
- [ ] Check available GPU memory (if using DGX)
- [ ] Verify vLLM server is running (if using remote models)

---

## 🔗 Related Files

- `ollama_dgx_connect.py` - Python script to start tunnel
- `ollama_dgx_tunnel_setup.md` - Detailed setup guide
- `DGX_Server_User_Guide_v1.5.md` - Complete DGX documentation
- `vllm_dgx_connection_guide.md` - vLLM connection guide

