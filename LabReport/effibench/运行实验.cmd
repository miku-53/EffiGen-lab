@echo off
setlocal
if exist "C:\Users\zsdng\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe" (
  "C:\Users\zsdng\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe" -B "%~dp0run_effilearner.py" --output "%~dp0replay_results" %*
) else (
  py -3 "%~dp0run_effilearner.py" --output "%~dp0replay_results" %*
)
echo.
echo Done. Check replay_results and the process messages above.
pause
