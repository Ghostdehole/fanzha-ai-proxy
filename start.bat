@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1

set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo [ERROR] .venv not found. See README for setup.
    pause
    exit /b 1
)

set "LISTEN_PORT="
for /f "delims=" %%p in ('.venv\Scripts\python.exe -c "from config import config; config.validate_server(); print(config.port)"') do set "LISTEN_PORT=%%p"
if not defined LISTEN_PORT (
    echo [ERROR] Could not load the server configuration.
    pause
    exit /b 1
)

call :find_listener
if not defined LISTENER_PID goto start_server
echo [WARN] Port %LISTEN_PORT% is in use by PID %LISTENER_PID%.
tasklist /fi "PID eq %LISTENER_PID%" /fo table
choice /c YN /n /m "Stop this process and start the proxy? [Y/N] "
if not "%ERRORLEVEL%"=="1" exit /b 1

set "CONFIRMED_PID=%LISTENER_PID%"
call :find_listener
if not defined LISTENER_PID goto start_server
if not "%LISTENER_PID%"=="%CONFIRMED_PID%" (
    echo [ERROR] The listener changed. Run the launcher again.
    exit /b 1
)
taskkill /f /pid %CONFIRMED_PID% || exit /b 1

:start_server
echo Starting fanzha-ai-proxy on its configured port %LISTEN_PORT%.
"%PY%" "%~dp0main.py"
set "RESULT=%ERRORLEVEL%"
pause
exit /b %RESULT%

:find_listener
set "LISTENER_PID="
for /f "tokens=5" %%p in ('netstat -ano ^| findstr /r /c:":%LISTEN_PORT% .*LISTENING"') do set "LISTENER_PID=%%p"
exit /b 0
