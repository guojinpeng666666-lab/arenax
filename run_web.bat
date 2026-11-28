@echo off
title ArenaX P4 Web Gaming Arena
cd /d "%~dp0"
python start_all.py
if %errorlevel% neq 0 (
    echo.
    echo An error occurred. Press any key to exit.
    pause >nul
)
