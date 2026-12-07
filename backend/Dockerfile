# Backend image — FastAPI on Python 3.12 (ADR-0001).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Dependencies first so the layer is cached across app-only changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN chmod +x entrypoint.sh

EXPOSE 8000

# entrypoint.sh is the first-startup ingestion gate (ADR-0002), then execs uvicorn.
CMD ["sh", "entrypoint.sh"]
