@echo off
setlocal
cd /d "C:\Users\haror\.gemini\antigravity\scratch\medical-lab-translator"
set "MEDICAL_TRANSLATOR_API_URL=http://127.0.0.1:8001"
".venv\Scripts\python.exe" -m streamlit run dashboard/app.py --server.address 127.0.0.1 --server.port 8501 --server.headless true
