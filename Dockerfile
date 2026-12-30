FROM python:3.12-slim

RUN apt-get update -qq && \
    apt-get install -y --no-install-recommends ffmpeg fonts-liberation fonts-dejavu-core && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY .env.example ./.env.example

RUN mkdir -p /app/data/outputs /app/data/cache

EXPOSE 8000

CMD ["python", "-m", "app.cli", "serve", "--host", "0.0.0.0", "--port", "8000"]
