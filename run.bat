@echo off
chcp 65001 >nul
cd /d "%~dp0"

where pyw >nul 2>nul
if %errorlevel%==0 (
    py -c "import psutil" >nul 2>nul
    if %errorlevel%==0 (
        start "" pyw main.py
        exit /b 0
    )
)

where py >nul 2>nul
if %errorlevel%==0 (
    py -c "import psutil" >nul 2>nul
    if %errorlevel% neq 0 (
        echo [SleepGuard] psutil is not installed. Installing from requirements.txt...
        py -m pip install -r requirements.txt
    )
    py main.py
    exit /b 0
)

echo [SleepGuard] Python was not found. Please install Python 3.10+ from python.org
pause
