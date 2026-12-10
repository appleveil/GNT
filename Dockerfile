# Builds the Django backend from the repo root (the repo also holds frontend/ and mobile/).
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/ .

# Build the static files into the image (dummy values: collectstatic never touches the database).
RUN DJANGO_SETTINGS_MODULE=lpc_backend.settings.production SECRET_KEY=build-only DATABASE_URL=postgres://u:p@localhost/db python manage.py collectstatic --noinput

# Railway sets $PORT. Migrations run as the Pre-deploy command.
CMD ["sh", "-c", "gunicorn lpc_backend.wsgi --bind 0.0.0.0:${PORT:-8000} --access-logfile - --error-logfile -"]
