Diagnosis: RustDesk overlay / rightmost-screen enforcement

Summary
- Symptom: On RustDesk connection, all windows were moved to the right-most display and other displays were covered by black overlays.
- Root cause: A startup helper script on the NUS PC launches a PowerShell overlay which enforces the right-most display as primary and moves windows there continuously during RustDesk sessions.

Files / locations (NUS PC)
- Startup launcher: C:\Users\e1374512\AppData\Roaming\Microsoft\Windows\Start Menu\Programs\Startup\rustdesk-overlay.cmd
- Overlay script: C:\Users\e1374512\AppData\Local\RustDeskOverlay\rustdesk-overlay.ps1
- Overlay settings/logs: C:\Users\e1374512\AppData\Local\RustDeskOverlay\vdd_settings.xml (virtual display driver settings) and overlay.log
- RustDesk config: C:\Users\e1374512\AppData\Roaming\RustDesk\config\RustDesk_default.toml (contains "privacy_mode = 'Y'")

What the overlay script does
- Detects active RustDesk remote session windows.
- Identifies the right-most display via Screen.Bounds.Right and treats it as the remote/virtual display.
- Calls WinAPI to set that display primary and moves windows with MoveWindow, and shows topmost black overlay windows on other displays.
- Restores display after session ends.

Actions already taken (reversible)
1. Created disable flag file so the overlay script stops enforcing overlays:
   C:\Users\e1374512\AppData\Local\RustDeskOverlay\disable.flag
2. Disabled auto-start by renaming the launcher in the user's Startup folder to:
   rustdesk-overlay.cmd.disabled
3. Verified overlay log shows session ON/OFF events and that disable.flag exists.

Immediate recommendation for your one-month absence
- Keep the overlay disabled (done). Leave `privacy_mode = 'Y'` if you want a virtual display for privacy, but do NOT run the local fix shortcut which forces privacy_mode = 'N'.
- Optionally keep a dummy HDMI plugged in or power the local monitor off; either works as a local physical privacy measure.

How to re-enable (if desired)
- Remove the disable flag and restore the startup launcher name:
  - Delete: C:\Users\e1374512\AppData\Local\RustDeskOverlay\disable.flag
  - Rename startup file back to `rustdesk-overlay.cmd` in the Startup folder.
- Alternatively, run the overlay script manually if you need to test it.

Notes about repo helper script
- The repository helper `remote_connect\fix_rustdesk.ps1` currently forces `privacy_mode = 'N'` when run. If you want to preserve privacy by default, update that script so it does not overwrite privacy_mode, or add an argument/toggle.

Suggested follow-ups (optional)
- Patch `remote_connect/fix_rustdesk.ps1` to preserve `privacy_mode` (add a prompt or optional flag) so accidental runs do not disable privacy.
- If you prefer the dummy HDMI-only approach, uninstall or remove the virtual display driver files under `C:\VirtualDisplayDriver`/RustDesk local install and set privacy_mode = 'N'.

If you want, I can apply the small patch to `remote_connect/fix_rustdesk.ps1` to avoid forcing `privacy_mode = 'N'` and add a short toggle script for enabling/disabling the overlay safely.

Recorded at: 2026-04-13
