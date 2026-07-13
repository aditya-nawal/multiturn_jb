# Codex Remote Commands

Use `remote_connect\run_on_nus_pc.ps1` for NUS PC repo work from the laptop.

Do not use raw `ssh nus-pc "..."` for Codex-driven repo commands. The wrapper
always sets the remote shell and cwd before running the command:

```powershell
.\remote_connect\run_on_nus_pc.ps1 "git status --short"
.\remote_connect\run_on_nus_pc.ps1 "Get-ChildItem"
.\remote_connect\run_on_nus_pc.ps1 -Shell Cmd "dir"
```

Defaults:

- Host: `nus-pc`
- Remote cwd: `C:\p2\experiment2_retrieval_admission`
- Shell: Windows PowerShell with `-NoLogo -NoProfile -NonInteractive`
- SSH mode: non-interactive, with connection and keepalive timeouts

If the NUS PC repo root is actually `C:\p2`, override it explicitly:

```powershell
.\remote_connect\run_on_nus_pc.ps1 -RemoteRoot "C:\p2" "git status --short"
```

To inspect the NUS PC shell/profile state from the laptop:

```powershell
.\remote_connect\diagnose_nus_pc_shell.ps1
```

Use `-AllowPassword` only for manual tests. Codex automation should keep the
default non-interactive SSH behavior so it fails fast instead of waiting for a
password prompt.

Current diagnosis from this laptop session:

- Local Windows PowerShell profile files are absent, so local profile startup is
  not the source of the delay.
- `pwsh` is not installed locally.
- The OneDrive project copy has offline-only files while OneDrive is not running.
  Avoid using the long OneDrive path as the remote working directory.
- The sandbox session cannot read the real user `.ssh` config, so host alias
  validation must be done in the normal user shell if `nus-pc` does not resolve.
