FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PORT=8080

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY scripts ./scripts
COPY sql ./sql
COPY database ./database
COPY web/public/vpo-logo.png ./web/public/vpo-logo.png
RUN mkdir -p warehouse/registry
COPY warehouse/registry/*.json ./warehouse/registry/

CMD ["sh", "-c", "uvicorn app.vpo_corp_api:app --host 0.0.0.0 --port ${PORT}"]
