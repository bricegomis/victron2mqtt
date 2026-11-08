#!/usr/bin/env python3
"""
Docker healthcheck: exit 0 if the retained status topic reads "online".
Uses the same MQTT_* env vars as victron2mqtt.py.
"""

import os
import sys
import threading

import paho.mqtt.client as mqtt

MQTT_HOST = os.environ.get("MQTT_HOST", "localhost")
MQTT_PORT = int(os.environ.get("MQTT_PORT", "1883"))
MQTT_USER = os.environ.get("MQTT_USER")
MQTT_PASS = os.environ.get("MQTT_PASS")
BASE = os.environ.get("MQTT_BASE_TOPIC", "victron/smartshunt").rstrip("/")
STATUS_TOPIC = f"{BASE}/status"
TIMEOUT = float(os.environ.get("HEALTHCHECK_TIMEOUT", "5"))

done = threading.Event()
healthy = False


def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code.is_failure:
        print(f"MQTT connect failed: {reason_code}")
        done.set()
        return
    client.subscribe(STATUS_TOPIC)


def on_message(client, userdata, msg):
    global healthy
    healthy = msg.payload == b"online"
    print(f"{STATUS_TOPIC} = {msg.payload.decode(errors='replace')}")
    done.set()


def main():
    # Random client id so it never kicks the bridge's own session.
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    if MQTT_USER:
        client.username_pw_set(MQTT_USER, MQTT_PASS)
    client.on_connect = on_connect
    client.on_message = on_message
    try:
        client.connect(MQTT_HOST, MQTT_PORT, keepalive=10)
    except OSError as e:
        print(f"MQTT unreachable: {e}")
        return 1
    client.loop_start()
    if not done.wait(TIMEOUT):
        print(f"No message on {STATUS_TOPIC} within {TIMEOUT}s")
    client.disconnect()
    client.loop_stop()
    return 0 if healthy else 1


if __name__ == "__main__":
    sys.exit(main())
