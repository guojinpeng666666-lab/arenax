@echo off
title P4 Chatroom GUI Client
cd /d "%~dp0"
python scripts\run_gui.py
if %errorlevel% neq 0 (
    echo.
    echo An error occurred. Press any key to exit.
    pause >nul
)
