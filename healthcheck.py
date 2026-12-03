#!/usr/bin/env python3
"""
Docker healthcheck: exit 0 only if
  - the retained status topic reads "online", and
  - the retained "ts" topic (timestamp of the last published reading) is
    no older than HEALTHCHECK_MAX_AGE seconds.

The second check catches a frozen BLE scan: the process stays connected to
MQTT (so status stays "online") but no reading is published any more.
Uses the same MQTT_* env vars as victron2mqtt.py.
"""

import os
import sys
import threading
import time

import paho.mqtt.client as mqtt

MQTT_HOST = os.environ.get("MQTT_HOST", "localhost")
MQTT_PORT = int(os.environ.get("MQTT_PORT", "1883"))
MQTT_USER = os.environ.get("MQTT_USER")
MQTT_PASS = os.environ.get("MQTT_PASS")
BASE = os.environ.get("MQTT_BASE_TOPIC", "victron/smartshunt").rstrip("/")
STATUS_TOPIC = f"{BASE}/status"
TS_TOPIC = f"{BASE}/ts"
TIMEOUT = float(os.environ.get("HEALTHCHECK_TIMEOUT", "5"))
# 0 disables the freshness check (status only, previous behaviour)
MAX_AGE = float(os.environ.get("HEALTHCHECK_MAX_AGE", "60"))

values = {}
done = threading.Event()
failed = threading.Event()


def wanted():
    return {STATUS_TOPIC, TS_TOPIC} if MAX_AGE > 0 else {STATUS_TOPIC}


def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code.is_failure:
        print(f"MQTT connect failed: {reason_code}")
        failed.set()
        done.set()
        return
    client.subscribe([(t, 0) for t in wanted()])


def on_message(client, userdata, msg):
    values[msg.topic] = msg.payload.decode(errors="replace")
    if wanted() <= values.keys():
        done.set()


def check():
    if failed.is_set():
        return False
    status = values.get(STATUS_TOPIC)
    if status is None:
        print(f"No message on {STATUS_TOPIC} within {TIMEOUT}s")
        return False
    print(f"{STATUS_TOPIC} = {status}")
    if status != "online":
        return False
    if MAX_AGE <= 0:
        return True
    raw = values.get(TS_TOPIC)
    if raw is None:
        print(f"No message on {TS_TOPIC} within {TIMEOUT}s")
        return False
    try:
        age = time.time() - float(raw)
    except ValueError:
        print(f"{TS_TOPIC} is not a timestamp: {raw!r}")
        return False
    print(f"{TS_TOPIC} = {raw} (age {age:.0f}s, max {MAX_AGE:.0f}s)")
    return age <= MAX_AGE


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
    done.wait(TIMEOUT)
    client.disconnect()
    client.loop_stop()
    return 0 if check() else 1


if __name__ == "__main__":
    sys.exit(main())
