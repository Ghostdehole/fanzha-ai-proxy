@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1

set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo [ERROR] .venv not found in the project folder.
    echo Run: python -m venv .venv
    echo      .venv\Scripts\python.exe -m pip install -r requirements.txt
    pause
    exit /b 1
)

echo ============================================================
echo  Fetch fanzha-ai token and write it into .env
echo  A browser window will open. Please log in there.
echo ============================================================
echo.
"%PY%" "%~dp0get_token.py" %*
set "RESULT=%ERRORLEVEL%"
echo.
pause
exit /b %RESULT%
