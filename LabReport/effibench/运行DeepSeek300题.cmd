@echo off
setlocal
set "PY=%~dp0..\..\venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

set "ARGS="
if exist "%~dp0deepseek_300_results\settings.json" set "ARGS=--resume"

"%PY%" -u "%~dp0run_deepseek_300.py" %ARGS% %*
set "RC=%ERRORLEVEL%"

echo.
echo Process finished with exit code %RC%. If there is an error above, copy it before closing.
pause
exit /b %RC%
