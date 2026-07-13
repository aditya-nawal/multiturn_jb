# Remote Connection Guide

This document contains the essential commands for connecting to the NUS PC and the remote DGX Server from your laptop.

## 1. Quick Connect to NUS PC
If Tailscale is running on your laptop, you can instantly drop into the NUS PC command line natively without any scripts by running:

```powershell
ssh nus-pc
```

## 2. Direct Tunnel to DGX Server (Ollama)
If you want to use the DGX Server's Ollama instance *directly* on your laptop without network instability, you can create a single JumpHost tunnel through the NUS PC.

Run this command in a terminal and **leave it running**:
```powershell
ssh -J nus-pc -L 11434:127.0.0.1:11434 naren@10.246.80.14 -p 6030 -N
```

Once that tunnel connects, open a **second terminal** on your laptop and you can run your Ollama commands natively:
```powershell
ollama list
```
*(Since we bound it to the default port `11434`, you don't even need to set the `$env:OLLAMA_HOST` variable!)*
