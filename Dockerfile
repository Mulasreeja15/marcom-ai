# MarCom AI - container image for free-tier hosts (Render, Hugging Face Spaces, Koyeb, ...).
# Configuration comes ONLY from environment variables set in the host's dashboard; .env is never copied.
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8000 \
    MARCOM_DB=/tmp/marcom/marcom.db
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY static ./static
COPY knowledge ./knowledge

RUN useradd --create-home appuser
USER appuser
EXPOSE 8000
# SQLite lives on the container's ephemeral disk: the demo re-seeds itself on every cold start.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
