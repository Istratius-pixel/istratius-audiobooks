@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    echo First run install.bat to install dependencies and download the model.
    pause
    exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" "app.py" %*
