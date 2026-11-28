@echo off
title P4 Chatroom Server
cd /d "%~dp0"
echo [*] Starting P4 Server on 0.0.0.0:8888...
python scripts\run_server.py --port 8888
pause
