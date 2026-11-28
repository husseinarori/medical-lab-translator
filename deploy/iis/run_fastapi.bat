@echo off
setlocal
cd /d "C:\Users\haror\.gemini\antigravity\scratch\medical-lab-translator"
".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8001 --proxy-headers --forwarded-allow-ips="127.0.0.1"
