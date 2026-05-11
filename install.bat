@echo off
title ContentAI - Installing...
echo.
echo  ==========================================
echo    ContentAI - Install
echo  ==========================================
echo.

echo [1/3] Installing Python packages...
pip install -r requirements.txt
if %errorlevel% neq 0 (
    echo.
    echo ERROR: pip install failed. Make sure Python is installed.
    pause
    exit /b 1
)

echo.
echo [2/3] Setting up configuration...
if not exist .env (
    copy .env.example .env
    echo     Created .env from template.
) else (
    echo     .env already exists, skipping.
)

echo.
echo [3/3] Done!
echo.
echo  ==========================================
echo    NEXT STEPS:
echo    1. Edit .env and add your GEMINI_API_KEY
echo    2. Run:  run.bat
echo    3. Open: http://localhost:8000
echo    4. Login: admin / admin123
echo  ==========================================
echo.
pause
