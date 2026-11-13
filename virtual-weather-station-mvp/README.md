# Aeris — Virtual BME280 Weather Station with MQTT

This edition adds real **MQTT publish/subscribe communication** to the software-only weather station. The emulated Bosch BME280 now runs as a separate Python process and sends temperature, humidity, and pressure readings to an MQTT broker; the FastAPI backend subscribes to those readings and persists them in SQLite, while the existing dashboard continues to work.

## MQTT architecture

```text
Python BME280 emulator (`mqtt_publisher.py`)
    -> MQTT topic `aeris/stations/bme280-virtual-01/telemetry`
    -> Mosquitto broker
    -> FastAPI MQTT subscriber (`app/mqtt_bridge.py`)
    -> SQLite (`app/storage.py`)
    -> existing web dashboard at http://localhost:8000
```

The browser still uses HTTP to read dashboard data. Control commands are forwarded to the sensor through an MQTT `/command` topic. By default the MQTT publisher sends **one sample every 2 seconds**.

## Quick start — Docker

If Docker is installed, open a terminal in the project folder and run:

```bash
docker compose up --build
```

Open **http://localhost:8000**. This starts all three services: `broker`, `virtual-sensor`, and `weather-station`. The local demo Admin Key is `demo-local-only`. Stop with Ctrl+C. To remove containers afterward, run `docker compose down`.

## Quick start — Windows PowerShell without Docker

1. Install [Eclipse Mosquitto](https://mosquitto.org/download/) for Windows and launch the broker using the provided `mosquitto.conf` (e.g. `mosquitto -c mosquitto.conf -v` in a terminal where Mosquitto is on PATH). Keep the broker terminal open. This config is **development-only**, listening locally without passwords.
2. Create/activate a Python virtual environment and install dependencies:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

3. In **PowerShell terminal 2** inside the project folder, start the backend subscribed to MQTT:

```powershell
$env:AUTO_SIMULATE='false'
$env:MQTT_ENABLED='true'
$env:MQTT_HOST='127.0.0.1'
$env:MQTT_PORT='1883'
$env:DEMO_CONTROL_KEY='admin123'
python -m uvicorn app.main:app --reload
```

4. In **PowerShell terminal 3** inside the project folder, activate `.venv` if necessary, then start the virtual sensor:

```powershell
$env:MQTT_HOST='127.0.0.1'
$env:SIM_INTERVAL_SECONDS='2'
python mqtt_publisher.py
```

5. Open **http://localhost:8000** and check `/api/health` for `mqtt_connected: true` and an increasing `mqtt_messages_received` counter. In MQTT mode, changes to the weather scenario are sent as MQTT commands.

## Important: Render cloud deployment

The existing `render.yaml` is deliberately left in **legacy built-in simulation mode** so existing Render deployments won't stop working. To use MQTT on Render, you must configure an accessible MQTT broker (preferably secured with TLS, credentials, and proper topic ACLs), set `AUTO_SIMULATE=false` and `MQTT_ENABLED=true` for the web service, and run `mqtt_publisher.py` as a **separate always-running process** that can connect to that broker. Merely uploading this ZIP or deploying the unchanged Render Blueprint does not turn on MQTT in the cloud.

Read the next sections for the original APIs, design notes, and current limitations.

---

# AERIS — Virtual Weather Station MVP

**Runnable, software-only IoT weather station** modeled after the real **Bosch Sensortec BME280** sensor. It generates synthetic temperature, relative humidity and barometric pressure readings and visualizes them through a browser-based cloud-ready dashboard. No ESP32, Arduino, Raspberry Pi, real sensor or other physical device is required.

> **Data integrity notice:** Every reading is *simulated*. This station does not fetch or measure real weather. The BME280 hardware uses **I²C/SPI**, not HTTP/MQTT. The HTTP transmission is produced by an emulated IoT gateway.

## What the MVP can do today

- Simulate a BME280 every **5 seconds** with smoothly changing, correlated readings (not independent random samples).
- Store readings with timestamps and device IDs in **SQLite**.
- Show a polished responsive dashboard with live current conditions, three metric cards, adjustable time-series charts, a telemetry table, health statistics and alerts.
- Seed **48 synthetic historical samples** at first launch so the charts aren't empty.
- Switch between **Normal**, **Heatwave**, **Cold front** and **Low-pressure storm** via a key-protected endpoint/UI.
- Download CSV readings; use a documented HTTP API (`/docs`).
- Accept telemetry from an optional **separate Python gateway** via a key-protected `POST /api/v1/telemetry`.
- Flag simple unexpected sequence reversals and sudden temperature/humidity jumps. These indicate anomalies, **not proven malicious attacks**.
- Deploy the same container to Render, making the dashboard publicly reachable via HTTPS.

## Quick start (easiest: Docker)

Requirements: Docker Desktop/Engine with Compose. From the extracted project folder:

```bash
docker compose up --build
```

Open **http://localhost:8000**. You will immediately see charts and measurements. The dashboard refreshes every four seconds. The scenario control password for the *local Docker demo only* is `demo-local-only`. The demo's HTTP ingestion password is `ingest-local-only`. The `compose.yaml` binds port 8000 to `127.0.0.1`, not the public Internet.

Stop with Ctrl+C; optionally run `docker compose down`. The Docker named volume retains history across local container restarts. To delete it for a fresh demo run use `docker compose down -v`.

### Start without Docker

Requires Python 3.10+:

```bash
python -m venv .venv
# Linux/macOS:
source .venv/bin/activate
# Windows PowerShell (instead of the command above):
# .venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m uvicorn app.main:app --reload
```

Open **http://127.0.0.1:8000**. No credentials are required for viewing the dashboard. Scenario changes are disabled unless you set the `DEMO_CONTROL_KEY` environment variable before starting the server:

```bash
# Linux/macOS
export DEMO_CONTROL_KEY='my-private-key'
export INGEST_API_KEY='my-separate-ingest-key'
python -m uvicorn app.main:app --reload
```

For Windows PowerShell use `$env:DEMO_CONTROL_KEY='my-private-key'` and `$env:INGEST_API_KEY='my-separate-ingest-key'`.

**Note:** This app does not automatically read `.env` files. Set the environment variables in your shell or via a process manager; `.env.example` is a reference.

## Deploy to a cloud dashboard (Render)

The included [`render.yaml`](render.yaml) configures a **single Docker web service** on Render's Free instance plan:

1. Create your own GitHub repository, then commit and push this project (no secrets or SQLite databases).
2. Go to **https://dashboard.render.com/**, choose **New > Blueprint**, and connect your GitHub repository.
3. Approve the `aeris-weather-station` service that Render reads from `render.yaml`.
4. Open the assigned Render URL, typically `https://aeris-weather-station-<suffix>.onrender.com` (the real URL is supplied by Render).
5. The dashboard is now remotely accessible over HTTPS. To change simulation scenarios on the deployed site, retrieve or replace `DEMO_CONTROL_KEY` in Render's service environment settings and enter it in the UI. Keep that key private.

**Free hosting limitations (important):** Render free web services sleep after **15 minutes without inbound traffic** and can take about a minute to restart. Their filesystem is **ephemeral**: the SQLite database is lost on restart, redeploy, or sleep, then freshly seeded. Accordingly, this MVP is suitable for a **live class demo**, not continuous/production collection. For persistent cloud history use a managed PostgreSQL database (e.g., Supabase/Neon or another hosted provider) and switch the storage implementation. Render's free Postgres databases also have a 30-day expiry. Official documentation: https://render.com/docs/free

Because the app's built-in sensor simulator runs in the web process, it generates samples only while the service runs. **Do not start multiple Uvicorn workers or scale to multiple web instances** until the simulator becomes a separate singleton worker or external ingestion source.

## IoT architecture

```text
Real device reference: Bosch BME280 (I2C / SPI)
          |
Python environmental sensor model (`app/sensor.py`)
          |
Virtual gateway + optional external HTTP publisher
          |  POST /api/v1/telemetry (authenticated)
          v
FastAPI server (`app/main.py`)
          |
SQLite reading + alerts repository (`app/storage.py`)
          |
Browser cloud dashboard (`app/static/*`)
```

The default self-running mode combines the virtual gateway and FastAPI in one process for a one-command demo. The optional `gateway_example.py` proves that simulated sensors can publish over the network from another computer.

### HTTP APIs

| Route | Purpose |
|---|---|
| `GET /` | Dashboard |
| `GET /api/health` | Readiness |
| `GET /api/v1/meta` | Model, scenarios, device information |
| `GET /api/v1/latest` | Last reading |
| `GET /api/v1/history?hours=1` | Time-series readings |
| `GET /api/v1/summary?hours=24` | Min/max/avg and pressure change |
| `GET /api/v1/recent` | Latest 8 readings |
| `GET /api/v1/alerts` | Simple rule-based anomaly flags |
| `GET /api/v1/export.csv?hours=24` | Export data |
| `POST /api/v1/scenario` | Change simulator's weather scenario (`X-API-Key`) |
| `POST /api/v1/telemetry` | Ingest external virtual sensor data (`X-API-Key`) |
| `GET /docs` | Interactive OpenAPI documentation |

### Optional: send remote telemetry to the cloud

Run the cloud dashboard first. On a separate laptop/terminal:

```bash
# Linux/macOS:
export WEATHER_API_URL=https://your-actual-app.onrender.com
export INGEST_API_KEY=your-cloud-ingest-key
python gateway_example.py
```

The external sender identifies itself as `bme280-external-01`. It uses only the Python standard library and the same Bosch-inspired model. The built-in simulator may run simultaneously. On a real installation you'd run a gateway that reads BME280 data over I²C instead of calling the virtual model.

## Physical sensor reference

Bosch BME280 is a real **temperature, humidity, and barometric pressure** digital sensor. Product reference: https://www.bosch-sensortec.com/en/products/environmental-sensors/humidity-sensors-bme280/

| Measurement | Published sensor range |
|---|---|
| Temperature | −40 to +85 °C |
| Relative humidity | 0 to 100% RH |
| Barometric pressure | 300 to 1100 hPa |
| Physical interface | I²C / SPI |

Our mathematical dynamics are illustrative and not validated against real BME280 field data. Weather labels describe selected **simulation scenarios**, not precipitation or wind measured by this sensor.

## Project files

```text
virtual-weather-station-mvp/
├── app/
│   ├── main.py               # FastAPI routes and simulator lifecycle
│   ├── sensor.py             # BME280-inspired environmental model
│   ├── storage.py            # SQLite repository
│   └── static/
│       ├── index.html        # Responsive cloud dashboard
│       ├── styles.css
│       └── app.js
├── tests/                     # Automated tests
├── gateway_example.py        # Separate simulated HTTP gateway
├── compose.yaml              # One-command local Docker setup
├── Dockerfile                 # Cloud-buildable container
├── render.yaml                # Render cloud deployment blueprint
├── requirements.txt
├── requirements-dev.txt
└── README.md
```

## Quality checks

```bash
pip install -r requirements-dev.txt
pytest -q
```

## Suggested upgrades for a stronger final project

1. **Real IoT messaging:** attach the existing Mosquitto/Paho MQTT simulator and IDS lab, or add an MQTT-to-HTTP broker bridge.
2. **Persistent cloud storage:** migrate SQLite repository to PostgreSQL and keep the same API contracts.
3. **Sensor realism:** add calibrated time-of-day temperature profiles and documented physical assumptions, plus external weather reference data for comparison.
4. **Cyberattack simulations:** include legitimate normal telemetry, injected spoofed measurements, out-of-order replays, high-rate messages, and controlled analysis of false alarms.
5. **Security:** per-device API keys, replay protection, trusted device identity, request throttling, and TLS end to end.
6. **Analytics:** baseline modeling, Isolation Forest anomaly detection, precision/recall, and detection latency measurements.
7. **Deployment maturity:** separate simulator and server processes, multiple devices, pagination/retention, metrics and tracing.

## Safety note

API keys must stay private, use HTTPS for remote publishing, and never expose local-only development credentials publicly. The dashboard is intentionally readable without logging in; only *changing scenarios* and *uploading telemetry* require secrets. Anomalies detected in this MVP are not a reliable cybersecurity intrusion detector on their own.
