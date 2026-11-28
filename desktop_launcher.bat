@echo off
title P4 Chatroom GUI Client
cd /d "c:\Users\GUOJ1\Documents\antigravity\joyful-volta\p4"
python scripts\run_gui.py
if %errorlevel% neq 0 (
    echo.
    echo An error occurred. Press any key to exit.
    pause >nul
)
