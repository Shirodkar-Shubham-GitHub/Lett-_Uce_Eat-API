FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

# Install build tools, dos2unix (fixes Windows CRLF in start.sh), and MySQL client headers if needed
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    dos2unix \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Fix Windows line endings and make start.sh executable
RUN if [ -f /app/docker/start.sh ]; then dos2unix /app/docker/start.sh && chmod +x /app/docker/start.sh; fi

# Collect static files (provide dummy SECRET_KEY in case settings.py requires it at build time)
RUN SECRET_KEY=build-placeholder python manage.py collectstatic --noinput

EXPOSE 8000

CMD ["gunicorn", "--bind", "0.0.0.0:8000", "config.wsgi:application"]