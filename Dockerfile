FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY victron2mqtt.py healthcheck.py ./

HEALTHCHECK --interval=60s --timeout=10s --start-period=30s --retries=3 \
    CMD ["python", "healthcheck.py"]

CMD ["python", "-u", "victron2mqtt.py"]
