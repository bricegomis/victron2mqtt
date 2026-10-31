FROM python:3.12-slim
RUN pip install --no-cache-dir victron-ble paho-mqtt
WORKDIR /app
COPY victron2mqtt.py .
CMD ["python", "-u", "victron2mqtt.py"]
