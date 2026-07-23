FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Storage needs to persist across restarts — mount a volume at /app/storage
# and /app/prime_experts.db on your hosting provider if it supports one.
RUN mkdir -p storage/layouts

ENV PORT=8000
EXPOSE 8000

CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT}"]
