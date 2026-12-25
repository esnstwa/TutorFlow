@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -m scripts.demo
) else (
  uv run --locked python -m scripts.demo
)
if errorlevel 1 pause
