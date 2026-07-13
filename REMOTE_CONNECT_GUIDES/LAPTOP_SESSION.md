# Laptop Session Guide — Remote Execution Setup

This file is auto-triggered by CLAUDE.md when `hostname == DESKTOP-8J375JV`.
It is also safe to read manually: "read remote_connect/LAPTOP_SESSION.md"

---

## Machine Map

| Machine | Hostname | SSH alias | Role |
|---------|----------|-----------|------|
| Laptop | `DESKTOP-8J375JV` | — | Occasional remote access; Claude Code runs here |
| NUS PC | `nv5997442958781` | `nus-pc` | **Primary** machine — edits, Python, DGX tunnels |
| DGX | `10.246.80.14:6030` | via NUS PC | A100 GPU cluster, NUS LAN only |

**The NUS PC is the source of truth.** Both machines sync via OneDrive, but
OneDrive is not instant. When on the laptop, Claude uses SCP to pull the latest
version from the NUS PC before editing, and pushes back after. This means the
laptop session is always working from the NUS PC's current state, regardless of
whether OneDrive has synced yet.

---

## Step 1 — Check Tailscale

```bash
tailscale status
```

If not connected:
```bash
tailscale up
```

If `tailscale up` needs browser login → tell the user to open the Tailscale app.
Cannot be automated.

Verify SSH works:
```bash
ssh -o BatchMode=yes -o ConnectTimeout=10 nus-pc "echo OK"
```

---

## Step 2 — File edit workflow: Pull → Edit → Push

**The NUS PC is source of truth.** Before editing any file, pull it from the NUS
PC. After editing, push it back. Do not rely on OneDrive sync timing.

### SCP shortcut

A symlink `C:\p2` on the NUS PC points to the project root (avoids spaces in paths).

```
NUS PC project root : C:\p2\
                      (= C:\Users\e1374512\OneDrive - National University of Singapore\Paper_2_Retrieval_admission\)
NUS PC Python       : C:\p2\.venv\Scripts\python.exe
Laptop project root : C:\Users\Admin\OneDrive - National University of Singapore\Paper_2_Retrieval_admission\
```

### Pull before editing

```bash
# Pull a file from NUS PC to laptop before editing it
scp "nus-pc:C:/p2/<relative-path>" \
    "C:/Users/Admin/OneDrive - National University of Singapore/Paper_2_Retrieval_admission/<relative-path>"

# Example:
scp "nus-pc:C:/p2/experiment2_retrieval_admission/configs/config.yaml" \
    "C:/Users/Admin/OneDrive - National University of Singapore/Paper_2_Retrieval_admission/experiment2_retrieval_admission/configs/config.yaml"
```

### Push after editing (before running)

```bash
# Push edited file back to NUS PC
scp "C:/Users/Admin/OneDrive - National University of Singapore/Paper_2_Retrieval_admission/<relative-path>" \
    "nus-pc:C:/p2/<relative-path>"
```

### Files to always pull-edit-push (never edit without pulling first)

- `experiment2_retrieval_admission/configs/*.yaml`
- `experiment2_retrieval_admission/scripts/*.py`
- `experiment2_retrieval_admission/evaluation/*.py`
- `experiment2_retrieval_admission/datasets/*.py`
- Any `.py` or `.yaml` about to be edited

### What about OneDrive?

OneDrive still runs passively on both machines. It handles:
- Long-running background sync (eventual consistency)
- Output files (JSONL results, logs) flowing from NUS PC back to laptop

The pull-edit-push cycle via SCP is on top of OneDrive, not instead of it.
They don't conflict because SCP is a deliberate overwrite we control, while
OneDrive only syncs files we haven't touched in the current session.

### When is the laptop off?

When the laptop is off, nothing breaks. The user works directly on the NUS PC,
OneDrive syncs changes to the laptop whenever it comes back online. The next
laptop Claude session will pull the latest from NUS PC before any edit.

---

## Step 3 — Run commands on NUS PC

NUS PC SSH shell is **Windows CMD** (not bash). Use `&&`, backslash paths, no bash syntax.

### General run pattern

```bash
ssh nus-pc "cd C:\\p2\\experiment2_retrieval_admission && ..\\.venv\\Scripts\\python.exe scripts/main_orchestrator.py"
```

### Common commands

```bash
# Run experiment
ssh nus-pc "cd C:\\p2\\experiment2_retrieval_admission && ..\\.venv\\Scripts\\python.exe scripts/main_orchestrator.py"

# Run with specific config
ssh nus-pc "cd C:\\p2\\experiment2_retrieval_admission && ..\\.venv\\Scripts\\python.exe scripts/main_orchestrator.py --config configs/smoke_e4.yaml"

# Validate outputs
ssh nus-pc "cd C:\\p2\\experiment2_retrieval_admission && ..\\.venv\\Scripts\\python.exe scripts/validate_outputs.py --run run_v1 --breakdown --save"

# Check DGX GPU state
ssh nus-pc "ssh -p 6030 naren@10.246.80.14 nvidia-smi"

# Check DGX screen sessions
ssh nus-pc "ssh -p 6030 naren@10.246.80.14 screen -ls"

# Quick file check on NUS PC
ssh nus-pc "type C:\\p2\\experiment2_retrieval_admission\\configs\\config.yaml"
```

---

## Step 4 — Output files come back via OneDrive

JSONL results, logs, and output files written by experiments land on the NUS PC.
OneDrive syncs them back to the laptop automatically — no SCP needed for these.

Keep OneDrive connected on **both machines** at all times.

---

## Step 0.5 — Start the file watcher (recommended)

Run this once at the start of every laptop session, in a **separate terminal**.
It watches the project folder and automatically SCPs any changed `.py`/`.yaml`/`.json`
file to the NUS PC — covers both Claude's edits and your own manual edits.

```powershell
# From any terminal (PowerShell or bash):
powershell -ExecutionPolicy Bypass -File "C:\Users\Admin\OneDrive - National University of Singapore\Paper_2_Retrieval_admission\remote_connect\watch_and_sync.ps1"
```

Dry-run mode (shows what would be synced without actually SCPing — useful for testing):
```powershell
powershell -ExecutionPolicy Bypass -File "...\watch_and_sync.ps1" -DryRun
```

The watcher:
- Syncs: `.py`, `.yaml`, `.yml`, `.json` files only
- Ignores: `__pycache__`, `.git`, `outputs/`, `.venv/`, `.jsonl` files
- Debounces: won't re-SCP the same file more than once per 2 seconds
- Stops: Ctrl+C in that terminal

With the watcher running, the manual pull→edit→push SCP steps are a fallback
safety net, not strictly required.

## Session checklist

```
[ ] hostname == DESKTOP-8J375JV
[ ] tailscale status → connected  (run `tailscale up` if not)
[ ] ssh nus-pc "echo OK" → OK
[ ] OneDrive running on both machines
[ ] watch_and_sync.ps1 running in a separate terminal  ← covers all edits automatically
```

---

## Session isolation

Claude Code conversation history is per-machine — you cannot resume a NUS PC
Claude session from the laptop. But this file and CLAUDE.md live in OneDrive,
so both machines always have the same project instructions.
