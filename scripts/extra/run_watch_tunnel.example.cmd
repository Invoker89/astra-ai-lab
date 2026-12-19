@echo off
rem Example launcher: persistent tunnel/gateway monitor on Windows (Task Scheduler, at logon).
rem Put this file and watch_tunnel.py into the same folder (for example "monitor"), adjust
rem ADB_PATH/ADB_SERIAL, then create a task, e.g.:
rem   schtasks /Create /TN AstraAILabTunnelWatch /SC ONLOGON /RL LIMITED /TR "cmd /c \"C:\path\to\monitor\run_watch_tunnel.cmd\""
rem or use New-ScheduledTaskAction with cmd.exe /c "<folder>\run_watch_tunnel.cmd".
setlocal
set "ADB_PATH=C:\platform-tools\adb.exe"
set "ADB_SERIAL=YOUR_DEVICE_SERIAL"
set "HELPER_STATUS_URL=http://127.0.0.1:19120/status"
set "SHADOW_LINK_DIAG=/data/data/io.github.ewenloy.byedpixtg/files/nova_diagnostic_log.txt"
set "WATCH_HOURS=0"
set "WATCH_LOG=%~dp0tunnel_watch.log"
"%ADB_PATH%" -s %ADB_SERIAL% forward tcp:19120 tcp:9120 >nul 2>&1
start "" pythonw.exe "%~dp0watch_tunnel.py"
