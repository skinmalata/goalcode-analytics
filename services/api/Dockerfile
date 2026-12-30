FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends curl nodejs npm && rm -rf /var/lib/apt/lists/*
COPY services/api/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
COPY services/api/package.json services/api/package-lock.json /app/api/
RUN npm ci --omit=dev --prefix /app/api
COPY packages /app/packages
COPY services/api /app/api
COPY workers /app/workers
COPY data /app/data
ENV PYTHONPATH=/app/api:/app
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
