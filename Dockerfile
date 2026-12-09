# Builds the Django backend from the repo root (the repo also holds frontend/ and mobile/).
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/ .

# Railway sets $PORT. Migrations and collectstatic run as the Pre-deploy command.
CMD ["sh", "-c", "gunicorn lpc_backend.wsgi --bind 0.0.0.0:${PORT:-8000}"]
