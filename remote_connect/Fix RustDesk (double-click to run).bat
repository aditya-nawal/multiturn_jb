@echo off
:: Double-click this file on the laptop to fix RustDesk on the NUS PC.
:: It SSHes in, kills zombie processes, fixes config, and restarts the service.
:: After it finishes, reconnect RustDesk.
setlocal EnableDelayedExpansion

set MAX_RETRIES=90
set WAIT_SECONDS=10

title Fix RustDesk - NUS PC
echo Checking NUS PC reachability over SSH...
echo.

ssh -o BatchMode=yes -o ConnectTimeout=5 nus-pc "echo online" >nul 2>&1
if errorlevel 1 (
	echo NUS PC is not reachable right now. It may be rebooting after update.
	echo Waiting and retrying for up to %MAX_RETRIES% attempts...
	echo.

	for /L %%i in (1,1,%MAX_RETRIES%) do (
		echo [%%i/%MAX_RETRIES%] waiting %WAIT_SECONDS%s...
		timeout /t %WAIT_SECONDS% /nobreak >nul
		ssh -o BatchMode=yes -o ConnectTimeout=5 nus-pc "echo online" >nul 2>&1
		if !errorlevel! EQU 0 (
			echo NUS PC is back online.
			echo.
			goto :RUN_FIX
		)
	)

	echo ERROR: NUS PC did not come online in time.
	echo NOTE: SSH cannot wake a fully powered-off PC by itself.
	echo       For wake-from-off, enable Wake-on-LAN in BIOS/network.
	goto :END
)

:RUN_FIX
echo Connecting to NUS PC and fixing RustDesk...
echo.

ssh nus-pc "powershell -ExecutionPolicy Bypass -File C:\\p2\\remote_connect\\fix_rustdesk.ps1 -HardenService -DisplayMode internal"

if errorlevel 1 (
	echo.
	echo WARNING: Recovery command returned an error.
	echo Try again once the remote desktop user session is fully loaded.
)

:END
echo.
echo Done. You can now reconnect RustDesk on this laptop.
pause
