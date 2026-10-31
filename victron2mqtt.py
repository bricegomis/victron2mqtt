#!/usr/bin/env python3
"""
SmartShunt (Victron BLE "Instant Readout") -> MQTT
Écoute les annonces BLE du SmartShunt, les déchiffre avec la clé
VictronConnect et publie toutes les valeurs décodées sur MQTT.
"""
import asyncio
import json
import os
import time
from enum import Enum

import paho.mqtt.client as mqtt
from bleak import BleakScanner
from bleak.exc import BleakError
from victron_ble.devices import detect_device_type

VICTRON_ID = 0x02E1  # Company ID Bluetooth de Victron

def norm_mac(m: str) -> str:
    return m.replace(":", "").replace("-", "").upper()


MAC = norm_mac(os.environ["VICTRON_MAC"])
KEY = os.environ["VICTRON_KEY"]
MQTT_HOST = os.environ.get("MQTT_HOST", "localhost")
MQTT_PORT = int(os.environ.get("MQTT_PORT", "1883"))
MQTT_USER = os.environ.get("MQTT_USER")
MQTT_PASS = os.environ.get("MQTT_PASS")
BASE = os.environ.get("MQTT_BASE_TOPIC", "victron/smartshunt").rstrip("/")
INTERVAL = float(os.environ.get("PUBLISH_INTERVAL", "10"))  # secondes

client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="victron2mqtt")
if MQTT_USER:
    client.username_pw_set(MQTT_USER, MQTT_PASS)
client.will_set(f"{BASE}/status", "offline", retain=True)


def on_connect(client, userdata, flags, reason_code, properties):
    # Publié à chaque (re)connexion, une fois la connexion réellement établie
    client.publish(f"{BASE}/status", "online", retain=True)


client.on_connect = on_connect
client.connect_async(MQTT_HOST, MQTT_PORT)
client.loop_start()

last_pub = 0.0


def to_json_value(v):
    if isinstance(v, Enum):
        return v.name
    return v


def decode(raw: bytes) -> dict:
    parser = detect_device_type(raw)(KEY)
    parsed = parser.parse(raw)
    out = {}
    # On récupère tout ce que la lib sait décoder (get_voltage, get_soc, ...)
    for name in dir(parsed):
        if name.startswith("get_") and callable(getattr(parsed, name)):
            try:
                val = getattr(parsed, name)()
            except Exception:
                continue
            out[name[4:]] = to_json_value(val)
    return out


def on_adv(device, adv):
    global last_pub
    if norm_mac(device.address) != MAC:
        return
    raw = adv.manufacturer_data.get(VICTRON_ID)
    if not raw or raw[0] != 0x10:  # 0x10 = trame "Instant Readout"
        return
    now = time.time()
    if now - last_pub < INTERVAL:
        return
    try:
        data = decode(raw)
    except Exception as e:
        print(f"Décodage impossible (clé incorrecte ?) : {e}", flush=True)
        return
    last_pub = now
    data["rssi"] = adv.rssi
    data["ts"] = int(now)
    client.publish(f"{BASE}/state", json.dumps(data), retain=True)
    for k, v in data.items():
        client.publish(f"{BASE}/{k}", "" if v is None else str(v), retain=True)
    print(json.dumps(data), flush=True)


async def main():
    scanner = BleakScanner(detection_callback=on_adv)
    # Au démarrage du Pi, l'adaptateur peut ne pas être encore allumé : on réessaie
    while True:
        try:
            await scanner.start()
            break
        except BleakError as e:
            print(f"Bluetooth indisponible ({e}), nouvel essai dans 10 s", flush=True)
            await asyncio.sleep(10)
    print(f"Scan BLE démarré, attente du SmartShunt {MAC}", flush=True)
    while True:
        await asyncio.sleep(3600)


if __name__ == "__main__":
    asyncio.run(main())