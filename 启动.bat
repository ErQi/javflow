@echo off
rem Run JavFlow unattended; the window closes automatically when it finishes.
chcp 65001 >nul
cd /d "%~dp0"

if exist "%~dp0dist\JavFlow.exe" (
    "%~dp0dist\JavFlow.exe" %*
    exit /b %errorlevel%
)
if exist "%~dp0dist\javflow.exe" (
    "%~dp0dist\javflow.exe" %*
    exit /b %errorlevel%
)

where python >nul 2>nul
if errorlevel 1 (
    echo dist\JavFlow.exe not found and python is not available.
    echo Run build.ps1 first, or install Python 3.11+ and: pip install -r requirements.txt
    timeout /t 10 >nul
    exit /b 2
)

python -m javflow %*
exit /b %errorlevel%
