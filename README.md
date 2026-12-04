# victron2mqtt

Bridge Victron SmartShunt (Bluetooth LE « Instant Readout ») → MQTT.

Écoute les annonces BLE du SmartShunt, les déchiffre avec la clé VictronConnect et publie
toutes les valeurs décodées (tension, courant, SOC, etc.) sur MQTT.

## Image Docker

L'image est construite par GitHub Actions (`.github/workflows/docker.yml`) pour `linux/arm64` et `linux/amd64`, et publiée sur GHCR :

```
ghcr.io/bricegomis/victron2mqtt
```

| Tag | Quand |
|-----|-------|
| `latest` | Chaque push sur `main` |
| `sha-xxxxxxx` | Chaque build (permet un retour arrière) |
| `1.2.3`, `1.2` | Tag git `v1.2.3` |

Utilisation : voir [`docker-compose.example.yml`](docker-compose.example.yml). Le conteneur doit tourner
en `network_mode: host` avec `/run/dbus` monté, pour parler à BlueZ (`bluetoothd`) sur l'hôte.

Mise à jour :

```bash
sudo docker compose pull victron2mqtt && sudo docker compose up -d victron2mqtt
```

Publier une version : `git tag v1.2.3 && git push origin v1.2.3`.

Build local (développement) : `docker build -t victron2mqtt .`

Ce dépôt est intégré comme sous-module dans [homebox](https://github.com/bricegomis/homebox) (`projects/victron2mqtt`).

## Mise en place

### 1. Trouver l'adresse MAC du SmartShunt

```bash
# Sur le Raspberry Pi, scanner les appareils BLE à proximité
sudo bluetoothctl
# Dans le prompt :
# > scan on
# > devices
# Chercher le SmartShunt dans la liste (souvent « Victron » ou le nom de l'appareil)
```

Ou avec `hcitool` :
```bash
sudo hcitool lescan
```

Noter l'adresse MAC (ex. `AA:BB:CC:DD:EE:FF`).

### 2. Récupérer la clé de chiffrement dans VictronConnect

1. Installer **VictronConnect** (iOS, Android, Windows, macOS).
2. Appairer le SmartShunt en Bluetooth.
3. Dans VictronConnect : Paramètres → Bluetooth → [SmartShunt] → Clé de chiffrement.
4. Copier la clé hexadécimale de 32 caractères (ex. `0123456789abcdef0123456789abcdef`).

Si la clé est introuvable :
- Vérifier que le firmware du SmartShunt est en v3.13 ou plus.
- Vérifier le nom Bluetooth réel de l'appareil, qui peut différer du nom affiché.

### 3. Configurer `.env`

```bash
VICTRON_MAC=AA:BB:CC:DD:EE:FF
VICTRON_KEY=0123456789abcdef0123456789abcdef
```

### 4. Vérifier que le Bluetooth est actif

Le conteneur utilise le D-Bus et BlueZ de l'hôte :
```bash
sudo systemctl status bluetooth
sudo systemctl start bluetooth     # s'il n'est pas lancé
```

## Variables d'environnement

| Variable | Défaut | Rôle |
|----------|--------|------|
| `VICTRON_MAC` | — (obligatoire) | Adresse BLE du SmartShunt |
| `VICTRON_KEY` | — (obligatoire) | Clé de chiffrement (32 hex) |
| `MQTT_HOST` | `localhost` | Broker MQTT |
| `MQTT_PORT` | `1883` | Port MQTT |
| `MQTT_USER` / `MQTT_PASS` | — | Authentification MQTT (optionnelle) |
| `MQTT_BASE_TOPIC` | `victron/smartshunt` | Préfixe des topics |
| `PUBLISH_INTERVAL` | `10` | Intervalle minimal entre deux publications (s) |
| `LOG_LEVEL` | `INFO` | `DEBUG` pour logger chaque mesure publiée, `WARNING` pour ne garder que les problèmes |
| `SCAN_MODE` | `active` | `passive` : scan BLE passif continu, recommandé sur Raspberry Pi 3 (voir ci-dessous). Repli automatique sur `active` si BlueZ ne le permet pas |
| `LOG_SUMMARY_INTERVAL` | `3600` | Une ligne de résumé (nb de publications + dernière mesure) toutes les N s ; `0` pour désactiver |
| `STALE_AFTER` | `300` | Avertit si aucune donnée du SmartShunt depuis N s |

## Logs

En `INFO` (défaut), le service ne logge que les événements utiles : démarrage, connexion/déconnexion
MQTT, première réception du SmartShunt, perte du signal, erreurs (limitées à une ligne toutes les
5 min si elles se répètent) et un résumé par heure. Les mesures elles-mêmes ne sont loggées qu'en `DEBUG`.

L'exemple `docker-compose.example.yml` borne aussi la taille des logs Docker (`max-size`/`max-file`).

## Topics MQTT

- `victron/smartshunt/state` — JSON de toutes les valeurs décodées
- `victron/smartshunt/<champ>` — champs individuels (ex. `voltage`, `current`, `soc`)
- `victron/smartshunt/status` — `online` / `offline` (Last Will)

Tous sont publiés en **retained**.

Exemple de `state` :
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

## Healthcheck

`healthcheck.py`, déclaré dans le Dockerfile (`HEALTHCHECK`) : le conteneur est sain si
les deux conditions sont vraies :

- `victron/smartshunt/status` vaut `online` ;
- `victron/smartshunt/ts` (horodatage de la dernière mesure publiée) date de moins de
  `HEALTHCHECK_MAX_AGE` secondes.

La seconde condition détecte un scan BLE figé : le process reste connecté à MQTT (donc
`status` reste `online`) mais ne publie plus rien. Avec le `HEALTHCHECK` du Dockerfile
(60 s × 3 essais), le conteneur passe `unhealthy` environ 3 min après la dernière mesure,
et un `autoheal` éventuel le redémarre. Si le blocage vient de BlueZ sur l'hôte, redémarrer
le conteneur ne suffit pas : il faut redémarrer `bluetooth` sur l'hôte.

| Variable              | Défaut | Rôle |
|-----------------------|--------|------|
| `HEALTHCHECK_MAX_AGE` | `60`   | Âge maximal de `ts`, en secondes ; `0` = ne vérifier que `status` |
| `HEALTHCHECK_TIMEOUT` | `5`    | Attente maximale des messages retained, en secondes |

Pour le lancer à la main :

```bash
sudo docker exec victron2mqtt python healthcheck.py; echo "exit=$?"
```

## Dépannage

**Le bridge ne voit pas le SmartShunt :**
- Vérifier `VICTRON_MAC` (insensible à la casse, `:` ou `-` acceptés).
- Vérifier que le SmartShunt est allumé et à portée.
- Vérifier que le Bluetooth est actif : `bluetoothctl show`.
- Consulter les logs : `docker compose logs victron2mqtt`.

**« Décodage impossible (clé incorrecte ?) » :**
- Vérifier que `VICTRON_KEY` correspond à VictronConnect.
- La clé fait 32 caractères hexadécimaux, sans espace ni tiret.

**Pas de connexion MQTT :**
- Vérifier `MQTT_HOST` et `MQTT_PORT` (défaut : `localhost:1883`).
- Vérifier que Mosquitto tourne : `docker compose ps mosquitto`.

## Scan passif (`SCAN_MODE=passive`)

En scan actif, BlueZ arrête et relance la découverte LE toutes les ~10 s. Sur le Bluetooth intégré du
Raspberry Pi 3 (puce reliée en UART, qui perd des octets : `oe:` dans `/proc/tty/driver/ttyAMA`,
`Frame reassembly failed` dans `journalctl -k`), une réponse perdue à l'une de ces commandes bloque
`hci0` (`command 0x200c tx timeout`, puis `Unable to disable scanning: -16`) jusqu'à un reset HCI.

Le scan passif passe par `org.bluez.AdvertisementMonitor1` : scan continu sans relance, et sans
scan response (deux fois moins de trafic). Il faut lancer `bluetoothd` avec `--experimental` :

```bash
sudo mkdir -p /etc/systemd/system/bluetooth.service.d
printf '[Service]\nExecStart=\nExecStart=/usr/libexec/bluetooth/bluetoothd --experimental\n' \
  | sudo tee /etc/systemd/system/bluetooth.service.d/experimental.conf
sudo systemctl daemon-reload && sudo systemctl restart bluetooth
```

Au démarrage, le log indique `Scan BLE passive démarré` (ou le repli sur l'actif).
