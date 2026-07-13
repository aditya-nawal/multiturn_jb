# SSH Quickstart (NUS PC)

This project includes `connect_nus_pc.ps1` so you can connect quickly using your configured SSH alias (`nus-pc`).

## 1. Connect interactively

From PowerShell in this folder:

```powershell
.\connect_nus_pc.ps1
```

## 2. Test key-based login (non-interactive)

```powershell
.\connect_nus_pc.ps1 -Test
```

Expected output:

```text
ssh-script-ok
```

## 3. Run a one-off command remotely

```powershell
.\connect_nus_pc.ps1 -RemoteCommand "hostname"
```

## Backward compatibility

`connect_nus_gpu.ps1` still works and forwards to `connect_nus_pc.ps1`.

## 4. If script execution is blocked

Run once in PowerShell:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

Then re-run the script.
