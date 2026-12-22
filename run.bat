@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe py -3.12 -m venv .venv
if not exist .venv\Scripts\python.exe goto fail
.venv\Scripts\python.exe -m pip install -r requirements.txt || goto fail
echo Open http://127.0.0.1:8000 after startup
.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1
:fail
pause
