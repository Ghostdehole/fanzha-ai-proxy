@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo [ERROR] .venv not found. See README for setup.
    pause
    exit /b 1
)

set "PORT=8088"
set "OLDPID="
for /f "tokens=5" %%p in ('netstat -ano ^| findstr /r /c:":%PORT% .*LISTENING"') do set "OLDPID=%%p"

if defined OLDPID (
    echo [WARN] Port %PORT% is already in use by PID !OLDPID!.
    tasklist /fi "PID eq !OLDPID!" /fo table
    echo.
    choice /c YN /n /m "Stop that process and start a new one? [Y/N] "
    if errorlevel 2 (
        echo Cancelled. Close the other window or change PORT in .env.
        pause
        exit /b 1
    )
    taskkill /f /pid !OLDPID! >nul 2>&1
    timeout /t 2 /nobreak >nul
    netstat -ano | findstr /r /c:":%PORT% .*LISTENING" >nul && (
        echo [ERROR] Port %PORT% is still busy. Aborting.
        pause
        exit /b 1
    )
    echo [OK] Port %PORT% freed.
)

echo Starting fanzha-ai-proxy at http://127.0.0.1:%PORT% ...
echo Open http://127.0.0.1:%PORT% in your browser for the chat UI.
echo.
"%PY%" "%~dp0main.py"
pause
