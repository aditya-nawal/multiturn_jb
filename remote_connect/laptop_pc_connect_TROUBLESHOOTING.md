# Remote Execution Setup — Troubleshooting & Design Log

This document records everything we attempted, every issue we hit, every design
decision we made, and what the final system looks like. Written so that anyone
(or Claude in a future session) can understand the full picture.

---

## 1. Goal

Work on the Paper 2 research project from a **laptop** (at home / remotely)
when the primary machine — a **NUS PC** in the university lab — is not physically
accessible.

**The constraint:** The DGX GPU cluster (`10.246.80.14:6030`) is inside the NUS
LAN and cannot be reached from outside. The NUS PC is the only relay. So:

```
Laptop  ──►  NUS PC  ──►  DGX GPU cluster
```

**What we wanted:**
- Claude Code runs on the laptop
- All file edits happen on the laptop (normal workflow)
- All Python execution, experiment scripts, GPU jobs run on NUS PC / DGX
- No manual steps required — Claude handles routing automatically every session
- Changes made on laptop must reach NUS PC reliably and immediately
- Changes made on NUS PC (when not using laptop) must not get lost or overwritten

---

## 2. Machine Map

| Machine | Hostname | Role | SSH |
|---------|----------|------|-----|
| Laptop | `DESKTOP-8J375JV` | Occasional remote access; Claude Code runs here | — |
| NUS PC | `nv5997442958781` | **Primary** machine; Python env, DGX relay | `ssh nus-pc` (via Tailscale) |
| DGX | `10.246.80.14:6030` | A100 GPU cluster, NUS LAN only | `ssh -p 6030 naren@10.246.80.14` from NUS PC |

**NUS PC project root:** `C:\Users\e1374512\OneDrive - National University of Singapore\Paper_2_Retrieval_admission\`
**NUS PC Python (venv):** `C:\p2\.venv\Scripts\python.exe`
**Symlink:** `C:\p2\` → project root (created to avoid spaces in SCP paths)

---

## 3. What Syncs Files Between Machines

Both machines have the project folder inside **OneDrive**. OneDrive syncs
bidirectionally but is **not instant** (seconds to ~1 minute delay).

This delay is the root cause of most of the design complexity below.

---

## 4. Step-by-Step: What We Tried and What Broke

### 4.1 Initial idea: just use OneDrive

**Idea:** Claude edits on laptop → OneDrive syncs to NUS PC → run via SSH.

**Problem:** OneDrive is not instant. If Claude edits `config.yaml` and
immediately runs `ssh nus-pc "python scripts/main_orchestrator.py"`, the NUS PC
might still have the old version of `config.yaml`.

**Decision:** Need a deterministic sync mechanism on top of OneDrive.

---

### 4.2 SCP push after every edit

**Idea:** After Claude edits any source file, immediately SCP it to NUS PC
before running.

**First attempt — SCP with full path:**
```bash
scp "C:/Users/Admin/OneDrive - National University of Singapore/.../config.yaml" \
    "nus-pc:C:/Users/e1374512/OneDrive - National University of Singapore/.../config.yaml"
```

**Problem:** SCP on Windows cannot handle spaces in the remote path. Multiple
quoting styles were tried (`\"`, `\ `, URL encoding) — all failed with:
```
scp: dest open "...": No such file or directory
```

**Fix: Create a symlink on NUS PC with no spaces:**
```bash
ssh nus-pc "mklink /D C:\p2 \"C:\Users\e1374512\OneDrive - National University of Singapore\Paper_2_Retrieval_admission\""
```

SCP via the symlink works cleanly:
```bash
scp "local/file.yaml" "nus-pc:C:/p2/relative/file.yaml"   # ✓
```

---

### 4.3 "NUS PC is read-only for source files" rule — WRONG

**Initial design mistake:** We wrote a rule saying "never edit source files on
NUS PC directly — laptop is source of truth."

**User correctly objected:** The NUS PC is the PRIMARY machine. The user works
there most of the time. The laptop is the occasional access point.

**Corrected model:**
- NUS PC = source of truth for source files
- Laptop = pulls from NUS PC before editing, pushes back after
- Claude should do: **pull → edit → push** (not just push)

---

### 4.4 OneDrive + SCP conflict concern

**User concern:** If both OneDrive and SCP are writing to the same files, won't
they conflict?

**Analysis:** No conflict in normal usage because:
- SCP only runs when Claude explicitly triggers it (not a background daemon)
- OneDrive syncs passively in the background
- They write at different times, not simultaneously
- The only real conflict scenario is simultaneous editing on both machines —
  mitigated by the pull-first rule (see §6)

---

### 4.5 Manual edits not covered by Claude's SCP

**Problem identified:** Claude SCPs only the files it edits itself. If the user
makes a manual change after Claude (e.g., tweaks a config in VS Code), that
change won't be pushed to NUS PC.

**Solution:** A file watcher script that monitors the project folder and SCPs
any changed file automatically.

---

### 4.6 FileSystemWatcher — FAILED on OneDrive folders

**First implementation:** Used PowerShell's `System.IO.FileSystemWatcher` with
`WaitForChanged()`.

**Problem:** `FileSystemWatcher` is unreliable on OneDrive-managed folders.
OneDrive uses a virtual file system filter driver that intercepts file I/O events.
The watcher never fired despite confirmed file changes. No errors — it just
silently missed events.

**Evidence:** Manual poll of the same files immediately detected changes, but
`WaitForChanged()` with identical filter settings did not.

**Fix:** Replaced with a **polling loop** — scan all tracked files every 2
seconds, compare `LastWriteTimeUtc` against a stored snapshot, SCP any that
changed.

---

### 4.7 Process-check for duplicate watcher — false positives

**Idea:** Before starting the watcher, check if it's already running to avoid
duplicates:
```bash
powershell -Command "Get-WmiObject Win32_Process | Where-Object { $_.CommandLine -like '*watch_and_sync*' }"
```

**Problem:** The check command's own `CommandLine` contains `watch_and_sync`
(since the string is in the command being run). Multiple filter refinements
were tried:
- `'*watch_and_sync*'` — matched bash shell history processes too
- `'*watch_and_sync.ps1*'` — still matched bash shell history (Claude's shell
  snapshots contain the full history of commands run)
- `'*-File*watch_and_sync.ps1*'` — still matched because the check command
  itself contains `-File` in its argument string

**Fix:** Moved the duplicate check **inside** the watcher script itself. At
startup, the script checks if another `powershell.exe` with
`*watch_and_sync.ps1*` in CommandLine is already running (excluding itself via
`$PID`). If yes, exits immediately. This means the caller can always
unconditionally launch the watcher — safe to call multiple times.

---

### 4.8 Polling watcher: race condition during initial scan

**Problem discovered during testing:** The first 729-file scan takes ~11 seconds.
If a file is edited during that window, the scan might record the post-edit
timestamp in the snapshot. Then in the next poll, the file shows no change
(snapshot already has the new timestamp → not detected).

**Evidence:** Test showed `CHANGED:0` when edit was made during the scan.
When edit was made after the scan completed, detection worked perfectly.

**Impact assessment:** Low risk in practice. The watcher starts once at session
start; the user typically edits files minutes/hours later, well after the scan.
OneDrive also provides a backup sync path for the rare case this happens.

**Decision:** Acceptable risk, no code change needed.

---

### 4.9 SCP not working from Start-Process window

**Observed:** When the watcher was launched via `Start-Process powershell
-WindowStyle Normal`, it ran but did not appear to SCP files during early tests.

**Root cause:** Was actually the combination of:
1. Race condition (§4.8) — edits were made during scan
2. Test used `echo >>` from bash for the edit, while verification used a
   separate PowerShell session. The timing overlap caused false `CHANGED:0`.

**Verification:** Isolated test (single PowerShell block, waited for scan to
complete, then edited) showed full working pipeline:
```
SCAN_DONE: 729 files at 10:46:10
[edit made at 10:46:21]
DETECTED: experiment2_retrieval_admission/configs/config.yaml
SCP: 0
NUS PC last line: # FINAL_TEST  ✓
```

---

## 5. Final Architecture

### Files created / modified

| File | What it does |
|------|-------------|
| `~/.claude/CLAUDE.md` | **Global** Claude instructions (all projects). Contains: hostname detection, Tailscale check, pull→edit→push rule, SCP patterns, watcher launch command |
| `<project>/.claude/CLAUDE.md` | Project-specific instructions. Brief pointer to global file + project NUS PC paths |
| `remote_connect/LAPTOP_SESSION.md` | Human-readable reference guide for laptop sessions |
| `remote_connect/watch_and_sync.ps1` | File watcher script (polling-based) |
| `remote_connect/TROUBLESHOOTING.md` | This file |
| `C:\p2` on NUS PC | Symlink → project root (no spaces, enables SCP) |

---

### How Claude behaves at session start

```
Run hostname
  │
  ├── DESKTOP-8J375JV (laptop)
  │     ├── 1. Launch watch_and_sync.ps1 (Start-Process, visible window)
  │     │      Script has duplicate guard — safe to always call
  │     ├── 2. tailscale status → tailscale up if needed
  │     │      (if browser login needed, tell user to open Tailscale app)
  │     ├── 3. ssh -o BatchMode=yes -o ConnectTimeout=10 nus-pc "echo OK"
  │     └── Ready. For every file edit:
  │            Pull (scp nus-pc:C:/p2/... → laptop) → Edit → Push (scp laptop → nus-pc:C:/p2/...)
  │
  └── nv5997442958781 (NUS PC)
        Run everything directly. No SSH wrapper needed.
```

---

### watch_and_sync.ps1 — what it does

- **Mechanism:** Polls every 2 seconds (not FileSystemWatcher — unreliable on OneDrive)
- **Scope:** Project root folder only
- **Syncs:** `.py`, `.yaml`, `.yml`, `.json` files only
- **Ignores:** `__pycache__`, `.git`, `outputs/`, `.venv/`, `.jsonl`
- **Duplicate guard:** Checks for existing instance on startup; exits if found
- **Direction:** Laptop → NUS PC only (never the reverse)
- **Covers:** Both Claude's edits AND user's manual edits — any save from any editor

---

### Sync responsibility matrix

| File type | Primary sync | Backup sync |
|-----------|-------------|-------------|
| Source files (`.py`, `.yaml`, `.json`) edited on laptop | `watch_and_sync.ps1` (2s delay) | OneDrive (~1 min) |
| Source files edited on NUS PC | OneDrive | watcher redundantly SCPs back (harmless) |
| Output files (`.jsonl`, logs, results) from NUS PC | OneDrive | — |
| Edits made on NUS PC while laptop is off | OneDrive (when laptop turns back on) | — |

---

## 6. Scenario Analysis — All Edit Combinations

| # | Who edits | Where | Result | Safe? |
|---|-----------|-------|--------|-------|
| S1 | Claude | Laptop | Watcher detects → SCPs to NUS PC | ✓ |
| S2 | User manually | Laptop | Watcher detects → SCPs to NUS PC | ✓ |
| S3 | Claude then user, same file | Laptop | Two SCPs, last write wins | ✓ |
| S4 | Anyone | Laptop during initial scan (~11s) | Watcher may miss it; OneDrive covers it | ✓ low risk |
| S5 | User manually | NUS PC, laptop ON | OneDrive → laptop → watcher SCPs same content back (harmless) | ✓ |
| S6 | Claude Code | NUS PC | Direct edit; OneDrive → laptop | ✓ |
| S7 | User manually | NUS PC, laptop OFF | NUS PC only until laptop turns on; OneDrive syncs at next opportunity | ✓ |
| S8 | Both machines simultaneously, same file | Both | **Real risk:** Claude edits stale laptop version, overwrites NUS PC changes | ⚠️ Mitigated by pull-first rule |
| S9 | Claude on laptop without pulling first | Laptop | Same as S8 | ⚠️ Mitigated by CLAUDE.md rule |
| S10 | Watcher started twice | Laptop | Duplicate guard exits second instance | ✓ |
| S11 | Experiment writes to config on NUS PC | NUS PC | OneDrive → laptop → watcher SCPs back (same content) | ✓ |

**S8/S9 mitigation (in `~/.claude/CLAUDE.md`):**
> Before editing any file on the laptop, always pull from NUS PC first:
> `scp "nus-pc:C:/p2/<rel>" "local/<rel>"`
> This ensures Claude starts from NUS PC's current state regardless of OneDrive sync timing.

---

## 7. Known Limitations

1. **Tailscale browser re-auth:** If Tailscale session expires and needs browser
   login, Claude cannot automate it. User must open the Tailscale app manually.
   Claude will detect this and tell the user.

2. **Watcher covers laptop edits only:** The watcher runs on the laptop and
   pushes to NUS PC. There is no equivalent watcher on the NUS PC pushing to
   laptop — that direction is handled by OneDrive only.

3. **Initial scan race condition:** Files edited in the first ~11 seconds after
   watcher starts may not be detected. Backed up by OneDrive. Acceptable risk.

4. **Sessions are per-machine:** Claude Code conversation history on NUS PC is
   not accessible from the laptop. Project instructions (`CLAUDE.md`) are shared
   via OneDrive, so both machines have the same context.

5. **`C:\p2` symlink is project-specific:** Currently points to Paper_2. If
   working in a different project, verify or update: `ssh nus-pc "dir C:\p2"`.

---

## 8. User's Only Responsibilities

1. **Keep Tailscale running** on the laptop (Claude checks and reconnects
   automatically; browser re-auth is the one exception)
2. **Keep OneDrive connected** on both machines (for output files to sync back)
3. That's it — everything else is automatic

---

## 9. Incident Note (2026-04-23) - Why SSH/RustDesk Failed, and Prevention

### What happened

Laptop could not reach NUS PC over Tailscale. Symptoms during outage:

- `tailscale status` returned `unexpected state: NoState` and later `Logged out`
- `tailscale ip -4` returned no IP (`NeedsLogin`)
- `tailscale ping 100.71.229.24` failed while logged out
- `Test-NetConnection 100.71.229.24 -Port 22` failed initially
- Both SSH and RustDesk failed at the same time

After re-authentication completed, connectivity recovered:

- `tailscale ip -4` returned `100.85.23.66`
- `tailscale ping 100.71.229.24` returned `pong` (via DERP `sin`)
- `Test-NetConnection ... -Port 22` showed `TcpTestSucceeded : True`
- `ssh nus-pc "hostname"` succeeded and returned `nv5997442958781`

### Root cause (most likely)

This was a **laptop-side Tailscale control-plane/auth state issue**, not a nus-pc SSH key/config issue.

Evidence:

- NUS PC was visible and active in Tailscale admin (`100.71.229.24`)
- Laptop client was in `NoState` / `NeedsLogin`
- Health warning showed: `You are logged out. The last login error was: fetch control key ... context canceled`

`context canceled` is consistent with an interrupted control/auth request (for
example during login flow interruption, network transition, sleep/resume, or
manual interruption with Ctrl+C while a foreground `tailscale up` was running).

### Will this happen again?

It can happen again occasionally on any overlay VPN client, especially when:

- laptop sleeps/resumes during auth
- Wi-Fi/VPN changes rapidly
- auth flow is interrupted before completion
- local client session/token expires and re-auth is deferred

It is **not expected to be frequent**, and usually recovers quickly once login
is completed cleanly.

### How to avoid recurrence

1. When reconnecting, run `tailscale up --reset --force-reauth` and let it finish.
2. Do not press Ctrl+C while `tailscale up` is waiting for browser auth.
3. Prefer running recovery commands in an **Administrator PowerShell**.
4. Verify health before remote work:
   - `tailscale status`
   - `tailscale ip -4`
   - `tailscale ping --timeout 5s 100.71.229.24`
5. If status is still logged out, complete the exact AuthURL shown by CLI (web login alone is not always enough).

### Quick recovery runbook (laptop-only, safe for NUS PC)

```powershell
tailscale logout
tailscale up --reset --force-reauth
# Complete browser auth from the URL printed by CLI
tailscale status
tailscale ip -4
tailscale ping --timeout 5s 100.71.229.24
Test-NetConnection 100.71.229.24 -Port 22
ssh -o BatchMode=yes -o ConnectTimeout=8 nus-pc "hostname"
```

If the final SSH command returns `nv5997442958781`, remote path is fully restored.
