#!/usr/bin/env python3
"""
SmartShunt (Victron BLE "Instant Readout") -> MQTT
Écoute les annonces BLE du SmartShunt, les déchiffre avec la clé
VictronConnect et publie toutes les valeurs décodées sur MQTT.
"""
import asyncio
import json
import logging
import os
import time
from enum import Enum

import paho.mqtt.client as mqtt
from bleak import BleakScanner
from bleak.args.bluez import OrPattern
from bleak.assigned_numbers import AdvertisementDataType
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
# Une ligne de résumé dans les logs toutes les N secondes (0 = jamais)
LOG_SUMMARY_INTERVAL = float(os.environ.get("LOG_SUMMARY_INTERVAL", "3600"))
# Délai sans donnée avant de signaler la perte du SmartShunt
STALE_AFTER = float(os.environ.get("STALE_AFTER", "300"))
# "active" (défaut) ou "passive". En actif, BlueZ arrête et relance le scan toutes
# les ~10 s (fin de la découverte LE) : sur un Raspberry Pi 3, qui perd des octets
# sur l'UART du Bluetooth intégré, une réponse perdue à ces commandes bloque hci0.
# Le passif (AdvertisementMonitor, bluetoothd lancé avec --experimental) scanne
# en continu sans relance, et ne demande pas de scan response (2x moins de trafic).
# Si BlueZ ne le permet pas, on retombe sur l'actif.
SCAN_MODE = os.environ.get("SCAN_MODE", "active").strip().lower()
# Intervalle minimal entre deux logs d'une même erreur répétée
ERROR_LOG_INTERVAL = 300.0

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("victron2mqtt")

client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="victron2mqtt")
if MQTT_USER:
    client.username_pw_set(MQTT_USER, MQTT_PASS)
client.will_set(f"{BASE}/status", "offline", retain=True)


def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code.is_failure:
        log.warning("Connexion MQTT refusée : %s", reason_code)
        return
    log.info("Connecté au broker MQTT %s:%s", MQTT_HOST, MQTT_PORT)
    # Publié à chaque (re)connexion, une fois la connexion réellement établie
    client.publish(f"{BASE}/status", "online", retain=True)


def on_disconnect(client, userdata, flags, reason_code, properties):
    log.warning("Déconnecté du broker MQTT : %s", reason_code)


client.on_connect = on_connect
client.on_disconnect = on_disconnect
client.connect_async(MQTT_HOST, MQTT_PORT)
client.loop_start()

last_pub = 0.0
last_data = None
published_since_summary = 0
last_summary = time.time()
stale = True  # pas encore de donnée reçue
decode_errors = 0
last_error_log = 0.0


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
    global last_pub, last_data, published_since_summary, stale
    global decode_errors, last_error_log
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
        # Une annonce BLE arrive plusieurs fois par seconde : on limite les logs
        decode_errors += 1
        if now - last_error_log >= ERROR_LOG_INTERVAL:
            log.error("Décodage impossible (clé incorrecte ?) : %s [%d erreur(s)]",
                      e, decode_errors)
            last_error_log = now
            decode_errors = 0
        return
    if stale:
        log.info("SmartShunt %s reçu (rssi %s)", MAC, adv.rssi)
        stale = False
    last_pub = now
    data["rssi"] = adv.rssi
    data["ts"] = int(now)
    client.publish(f"{BASE}/state", json.dumps(data), retain=True)
    for k, v in data.items():
        client.publish(f"{BASE}/{k}", "" if v is None else str(v), retain=True)
    last_data = data
    published_since_summary += 1
    log.debug("%s", json.dumps(data))


async def watchdog():
    """Résumé périodique et détection de perte du SmartShunt."""
    global last_summary, published_since_summary, stale
    while True:
        await asyncio.sleep(30)
        now = time.time()
        if not stale and last_pub and now - last_pub > STALE_AFTER:
            log.warning("Aucune donnée du SmartShunt depuis %d s", now - last_pub)
            stale = True
        if LOG_SUMMARY_INTERVAL > 0 and now - last_summary >= LOG_SUMMARY_INTERVAL:
            if last_data is not None:
                log.info("%d publication(s) depuis le dernier résumé, dernière : %s",
                         published_since_summary, json.dumps(last_data))
            else:
                log.info("Aucune donnée publiée depuis le démarrage")
            published_since_summary = 0
            last_summary = now


def make_scanner(mode: str) -> BleakScanner:
    if mode == "passive":
        # Données constructeur Victron (company ID 0x02E1, little-endian) + trame
        # Instant Readout (0x10) : BlueZ ne nous remonte que ces annonces.
        pattern = OrPattern(0, AdvertisementDataType.MANUFACTURER_SPECIFIC_DATA,
                            VICTRON_ID.to_bytes(2, "little") + b"\x10")
        return BleakScanner(detection_callback=on_adv, scanning_mode="passive",
                            bluez={"or_patterns": [pattern]})
    return BleakScanner(detection_callback=on_adv)


async def main():
    mode = SCAN_MODE if SCAN_MODE in ("active", "passive") else "active"
    scanner = make_scanner(mode)
    # Au démarrage du Pi, l'adaptateur peut ne pas être encore allumé : on réessaie
    retries = 0
    while True:
        try:
            await scanner.start()
            break
        except BleakError as e:
            if mode == "passive" and "experimental" in str(e):
                log.warning("Scan passif impossible (%s) : repli sur le scan actif", e)
                mode = "active"
                scanner = make_scanner(mode)
                continue
            if retries % 30 == 0:  # au plus un log toutes les 5 min
                log.warning("Bluetooth indisponible (%s), nouvel essai toutes les 10 s", e)
            retries += 1
            await asyncio.sleep(10)
    log.info("Scan BLE %s démarré, attente du SmartShunt %s", mode, MAC)
    await watchdog()


if __name__ == "__main__":
    asyncio.run(main())
