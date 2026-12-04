@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\activate.bat" (
    echo [ERROR] Virtual environment not found at .venv
    echo Run: python -m venv .venv ^&^& .venv\Scripts\pip install -r requirements.txt
    pause
    exit /b 1
)

call ".venv\Scripts\activate.bat"

echo Starting VeriResearch at http://127.0.0.1:8001/ ...
echo Press Ctrl+C in this window to stop the server.

start "" /b cmd /c "timeout /t 2 /nobreak >nul & start http://127.0.0.1:8001/"
uvicorn app.main:app --host 127.0.0.1 --port 8001 --reload
