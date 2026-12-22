@echo off
rem Starts Race and opens it in your browser. Options are passed on, for example: start.bat --demo
cd /d "%~dp0"
where uv >nul 2>nul
if errorlevel 1 goto nouv
uv run --script race.py %*
set code=%errorlevel%
if not %code%==0 pause
exit /b %code%

:nouv
echo Race needs uv, a small tool that runs Python programs.
echo See how to install it: https://docs.astral.sh/uv/getting-started/installation/
echo If you just installed it, close this window and open a new one.
pause
exit /b 1
