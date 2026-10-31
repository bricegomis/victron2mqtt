# victron2mqtt — SmartShunt BLE to MQTT bridge

Publishes Victron SmartShunt data (voltage, current, SOC, etc.) from Bluetooth LE "Instant Readout" frames to MQTT.

## Setup

### 1. Find your SmartShunt MAC address

```bash
# On the Raspberry Pi, scan for nearby BLE devices
sudo bluetoothctl
# In the prompt:
# > scan on
# > devices
# Look for your SmartShunt in the list (usually shows "Victron" or device name)
```

Or use `hcitool`:
```bash
sudo hcitool lescan
```

Note the MAC address (e.g., `AA:BB:CC:DD:EE:FF`).

### 2. Get the encryption key from VictronConnect

1. Install **VictronConnect** on your phone or computer (iOS, Android, Windows, macOS).
2. Pair your SmartShunt via Bluetooth.
3. In VictronConnect, go to: Settings → Bluetooth → [Your SmartShunt] → Encryption key.
4. Copy the 32-character hex key (e.g., `0123456789abcdef0123456789abcdef`).

If you cannot find the key:
- Ensure your SmartShunt is running firmware v3.13+.
- Check the device's actual Bluetooth name; it may differ from the friendly name.

### 3. Configure `.env`

```bash
VICTRON_MAC=AA:BB:CC:DD:EE:FF
VICTRON_KEY=0123456789abcdef0123456789abcdef
```

### 4. Verify Bluetooth is enabled

The container needs access to the host's D-Bus and BlueZ:
```bash
sudo systemctl status bluetooth
sudo systemctl start bluetooth     # if not running
```

## MQTT topics

Once running, the SmartShunt publishes to:
- `victron/smartshunt/state` — JSON dump of all decoded values
- `victron/smartshunt/<field>` — individual fields (e.g., `voltage`, `current`, `soc`)
- `victron/smartshunt/status` — `online` / `offline` (retained)

Example state:
```json
{
  "voltage": 48.2,
  "current": 5.3,
  "soc": 85,
  "state_of_health": 100,
  "rssi": -52,
  "ts": 1698765432
}
```

## Troubleshooting

**Bridge sees no SmartShunt:**
- Check `VICTRON_MAC` is correct (case-insensitive, colons or dashes).
- Ensure SmartShunt is in range and powered on.
- Check Bluetooth is enabled: `bluetoothctl show`.
- Inspect logs: `docker compose logs victron2mqtt`.

**"Decoding impossible (clé incorrecte ?)":**
- Verify `VICTRON_KEY` matches VictronConnect.
- Key format must be 32 hex characters; no spaces or dashes.

**No MQTT connection:**
- Check `MQTT_HOST` and `MQTT_PORT` (defaults: `localhost:1883`).
- Verify Mosquitto is running: `docker compose ps mosquitto`.
