@echo off
setlocal
cd /d "%~dp0"
title FloodOps 2.0 - Drainage Simulation (standalone, synthetic)
set PYTHONPATH=src
start "" /b powershell -NoProfile -Command "Start-Sleep 3; Start-Process http://127.0.0.1:8766"
python scripts\serve_drainage.py --port 8766
pause
