# One container = API + frontend. For a cloud server, set PROMPT_PROVIDER=gemini (no Ollama needed).
#   docker build -t hvv-studio .
#   docker run -d --name hvv -p 8000:8000 -v hvv-data:/data --env-file backend/.env hvv-studio
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    STUDIO_DATA_DIR=/data STUDIO_FRONTEND_DIR=/app/frontend PROMPT_PROVIDER=gemini

WORKDIR /app/backend
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/app ./app
COPY backend/setup_admin.py backend/reset_password.py ./
COPY frontend /app/frontend

RUN useradd --create-home studio && mkdir -p /data && chown studio /data
USER studio
VOLUME /data
EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health')"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
