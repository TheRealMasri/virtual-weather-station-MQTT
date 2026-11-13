"""FastAPI virtual weather station with optional MQTT ingestion."""
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import csv
import io
import os
from pathlib import Path
import secrets

from fastapi import FastAPI, HTTPException, Header, Query
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .sensor import BME280Simulator, SCENARIOS
from .storage import Storage
from .telemetry import ReadingIn, validated_reading

STATIC_DIR = Path(__file__).parent / "static"


class ScenarioIn(BaseModel):
    scenario: str


def classify_alert(previous: dict | None, reading: dict) -> list[tuple[str, str]]:
    """Simple illustrative heuristics, not validated cyberattack detection."""
    if not previous:
        return []
    alerts = []
    try:
        age = (datetime.fromisoformat(reading["recorded_at"]) -
               datetime.fromisoformat(previous["recorded_at"])).total_seconds()
    except (ValueError, TypeError):
        age = 0

    if reading["sequence"] <= previous["sequence"]:
        alerts.append(("SEQUENCE_ANOMALY", "Sequence repeated or decreased; possible replay or restart"))

    if 0 <= age <= 30:
        if abs(reading["temperature_c"] - previous["temperature_c"]) > 8:
            alerts.append(("SUDDEN_TEMPERATURE_CHANGE", "Temperature changed by more than 8°C in 30 seconds"))
        if abs(reading["humidity_pct"] - previous["humidity_pct"]) > 25:
            alerts.append(("SUDDEN_HUMIDITY_CHANGE", "Relative humidity changed by more than 25 points in 30 seconds"))
    return alerts


def create_app(*, db_file: str | Path | None = None, auto_simulate: bool | None = None,
               interval: float | None = None, demo_key: str | None = None,
               ingest_key: str | None = None, bootstrap_points: int | None = None) -> FastAPI:
    db_file = db_file or os.getenv("DB_PATH", "data/weather.sqlite3")
    auto_simulate = auto_simulate if auto_simulate is not None else os.getenv("AUTO_SIMULATE", "true").lower() == "true"
    interval = interval if interval is not None else float(os.getenv("SIM_INTERVAL_SECONDS", "5"))
    if interval < 0.2:
        raise ValueError("SIM_INTERVAL_SECONDS must be at least 0.2")
    demo_key = demo_key if demo_key is not None else os.getenv("DEMO_CONTROL_KEY", "")
    ingest_key = ingest_key if ingest_key is not None else os.getenv("INGEST_API_KEY", "")
    bootstrap_points = bootstrap_points if bootstrap_points is not None else int(os.getenv("BOOTSTRAP_POINTS", "48"))
    if not 0 <= bootstrap_points <= 1000:
        raise ValueError("BOOTSTRAP_POINTS must be 0..1000")

    mqtt_enabled = os.getenv("MQTT_ENABLED", "false").lower() == "true"
    if mqtt_enabled and auto_simulate:
        raise ValueError("Set AUTO_SIMULATE=false when MQTT_ENABLED=true to avoid duplicate readings")

    storage = Storage(db_file)
    sensor = BME280Simulator()
    bridge = None
    if mqtt_enabled:
        from .mqtt_bridge import MqttBridge
        bridge = MqttBridge(lambda reading: store_reading(reading))

    def store_reading(reading: dict):
        previous = storage.previous_for(reading["device_id"])
        findings = classify_alert(previous, reading)
        storage.insert(reading)
        for kind, detail in findings:
            storage.alert(reading, kind, detail)

    async def generator():
        while True:
            await asyncio.sleep(interval)
            store_reading(sensor.read())

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        task = None
        if bridge is not None:
            bridge.start()
        if auto_simulate:
            if storage.count() == 0:
                # Explicitly simulated historical samples so first launch has a useful chart.
                now = datetime.now(timezone.utc)
                for n in reversed(range(bootstrap_points)):
                    store_reading(sensor.read(now - timedelta(seconds=(n + 1) * 30)))
            store_reading(sensor.read())
            task = asyncio.create_task(generator())
        try:
            yield
        finally:
            if bridge is not None:
                bridge.stop()
            if task is not None:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

    app = FastAPI(title="Aeris - Virtual BME280 Weather Station", version="0.1.0", lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/health")
    def health():
        return {"status": "ok", "simulator_enabled": auto_simulate, "reading_count": storage.count(),
                "mqtt_enabled": mqtt_enabled,
                "mqtt_connected": bool(bridge and bridge.connected),
                "mqtt_messages_received": bridge.messages_received if bridge else 0,
                "mqtt_messages_rejected": bridge.messages_rejected if bridge else 0}

    @app.get("/api/v1/meta")
    def meta():
        latest = storage.latest() if mqtt_enabled else None
        return {
            "device_id": latest["device_id"] if latest else sensor.device_id,
            "sensor_model": "Bosch BME280 (software-emulated)",
            "scenario": latest["scenario"] if latest else sensor.scenario,
            "scenarios": {key: value["label"] for key, value in SCENARIOS.items()},
            "simulator_enabled": auto_simulate,
            "transport": "mqtt" if mqtt_enabled else "http-internal",
            "mqtt_connected": bool(bridge and bridge.connected),
            "sample_interval_seconds": interval,
            "demo_controls_enabled": bool(demo_key),
            "cloud_mode": os.getenv("RENDER", "").lower() == "true",
            "simulated_data_only": True,
        }

    @app.get("/api/v1/latest")
    def latest():
        return storage.latest()

    @app.get("/api/v1/history")
    def history(hours: float = Query(default=1, ge=0.05, le=168),
                limit: int = Query(default=1500, ge=1, le=5000)):
        return storage.history(hours, limit)

    @app.get("/api/v1/recent")
    def recent(limit: int = Query(default=8, ge=1, le=100)):
        return storage.recent(limit)

    @app.get("/api/v1/alerts")
    def alerts(limit: int = Query(default=6, ge=1, le=100)):
        return storage.recent_alerts(limit)

    @app.get("/api/v1/summary")
    def summary(hours: float = Query(default=24, ge=0.05, le=168)):
        return storage.summary(hours)

    @app.get("/api/v1/export.csv")
    def export(hours: float = Query(default=24, ge=0.05, le=168)):
        columns = ["device_id", "sequence", "recorded_at", "temperature_c", "humidity_pct", "pressure_hpa", "scenario", "source"]

        def generate_csv():
            buffer = io.StringIO()
            writer = csv.DictWriter(buffer, fieldnames=columns, extrasaction="ignore")
            writer.writeheader()
            yield buffer.getvalue()
            buffer.seek(0)
            buffer.truncate(0)
            for item in storage.stream_history(hours):
                writer.writerow(item)
                yield buffer.getvalue()
                buffer.seek(0)
                buffer.truncate(0)

        return StreamingResponse(generate_csv(), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=weather-readings.csv"})

    @app.post("/api/v1/scenario")
    def update_scenario(body: ScenarioIn, x_api_key: str | None = Header(default=None)):
        if not demo_key:
            raise HTTPException(status_code=403, detail="Demo controls disabled")
        if not x_api_key or not secrets.compare_digest(x_api_key, demo_key):
            raise HTTPException(status_code=401, detail="Incorrect admin key")
        if body.scenario not in SCENARIOS:
            raise HTTPException(status_code=422, detail="Unknown scenario")
        if mqtt_enabled:
            try:
                bridge.publish_scenario(sensor.device_id, body.scenario)
            except RuntimeError as exc:
                raise HTTPException(status_code=503, detail=str(exc)) from exc
            return {"ok": True, "scenario": body.scenario, "queued": True}
        sensor.set_scenario(body.scenario)
        store_reading(sensor.read())
        return {"ok": True, "scenario": body.scenario, "queued": False}

    @app.post("/api/v1/telemetry", status_code=201)
    def ingest(body: ReadingIn, x_api_key: str | None = Header(default=None)):
        if not ingest_key:
            raise HTTPException(status_code=403, detail="External ingestion disabled")
        if not x_api_key or not secrets.compare_digest(x_api_key, ingest_key):
            raise HTTPException(status_code=401, detail="Incorrect ingestion key")
        now = datetime.now(timezone.utc)
        if abs((now - body.recorded_at).total_seconds()) > 60 * 60 * 24:
            raise HTTPException(status_code=422, detail="Timestamp must be within one day of server time")
        reading = validated_reading(body.model_dump(mode="json"),
                                    scenario="external", source="http-gateway")
        store_reading(reading)
        return {"accepted": True, "device_id": body.device_id, "sequence": body.sequence}

    app.state.storage = storage
    app.state.sensor = sensor
    app.state.mqtt_bridge = bridge
    return app


app = create_app()
