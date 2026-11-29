@echo off
setlocal
if exist "%~dp0..\..\venv\Scripts\python.exe" (
  "%~dp0..\..\venv\Scripts\python.exe" -u "%~dp0run_deepseek_300.py" %*
) else (
  python -u "%~dp0run_deepseek_300.py" %*
)
exit /b %ERRORLEVEL%
