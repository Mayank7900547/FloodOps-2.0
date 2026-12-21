@echo off
setlocal
cd /d "%~dp0"
title FloodOps 2.0 - local app (simulated data)
where python >nul 2>nul
if errorlevel 1 (
  echo Python was not found. Install Python 3.10 or newer from python.org, tick "Add python to PATH", then run this again.
  pause & exit /b 1
)
python -c "import networkx, ortools, numpy, pandas, sklearn, joblib" >nul 2>nul
if errorlevel 1 (
  echo First run: installing the required packages. This can take a few minutes.
  python -m pip install -r requirements.txt
  if errorlevel 1 ( echo Package install failed. Check your internet connection. & pause & exit /b 1 )
)
set PYTHONPATH=src
echo Starting FloodOps 2.0. This takes about 30-40 seconds. Your browser opens by itself when it is ready.
echo Keep this window open while you use the dashboard. Close it to stop the app.
start "" /b powershell -NoProfile -Command "for($i=0;$i -lt 180;$i++){try{if((Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8765/api/health).StatusCode -eq 200){Start-Process 'http://127.0.0.1:8765';break}}catch{};Start-Sleep 1}"
python scripts\serve_dashboard.py --port 8765
pause
