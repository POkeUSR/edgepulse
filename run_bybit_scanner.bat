@echo off
setlocal

cd /d "%~dp0"

echo Stopping existing Bybit scanner main.py processes...
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-CimInstance Win32_Process -Filter \"name = 'python.exe'\" | Where-Object { $_.CommandLine -match 'main\.py' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"

echo.
echo Starting Bybit scanner...
echo Dashboard: http://localhost:8000
echo.

python -u main.py

echo.
echo Scanner stopped. Press any key to close this window.
pause >nul

