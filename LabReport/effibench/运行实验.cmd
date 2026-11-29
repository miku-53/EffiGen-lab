@echo off
setlocal
python -B "%~dp0run_effilearner.py" %*
exit /b %ERRORLEVEL%
