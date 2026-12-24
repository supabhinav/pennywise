@echo off
rem Double-click to start PennyWise. The first run installs what it needs.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  python -m venv .venv || goto :fail
)
".venv\Scripts\python.exe" -c "import anthropic, mcp, starlette, uvicorn, openpyxl, reportlab, pypdf" 2>nul || (
  echo Installing packages, please wait...
  ".venv\Scripts\python.exe" -m pip install -q -r requirements.txt || goto :fail
)
".venv\Scripts\python.exe" -m money_manager.web
if not errorlevel 1 exit /b
:fail
echo.
echo Something went wrong. Read the message above.
pause
