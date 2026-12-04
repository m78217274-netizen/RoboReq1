@echo off
title RoboReq Server
echo Starting RoboReq Backend & Web App at http://127.0.0.1:5000 ...
start "" http://127.0.0.1:5000
"C:\Users\Lenovo\Downloads\RoboReq\backend\.venv\Scripts\python.exe" "C:\Users\Lenovo\Downloads\RoboReq\backend\app.py"
pause
