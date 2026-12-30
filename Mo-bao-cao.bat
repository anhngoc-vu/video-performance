@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  py -3 -m venv .venv || goto :end
  .venv\Scripts\python.exe -m pip install -q -r requirements.txt || goto :end
)
.venv\Scripts\python.exe app.py
:end
pause
