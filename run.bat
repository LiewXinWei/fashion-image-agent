@echo off
rem Start Agent Studio locally (activate your conda env first: conda activate hvv)
cd /d %~dp0backend
if not exist .env copy .env.example .env
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
