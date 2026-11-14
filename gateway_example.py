"""Optional external simulated gateway: POST BME280 samples to a cloud URL.

Example:
  export WEATHER_API_URL=https://your-app.onrender.com
  export INGEST_API_KEY=...  # same value configured on server
  python gateway_example.py

Do not use the same device ID as the server's built-in simulator.
"""
import json
import os
import time
from urllib.request import Request, urlopen
from app.sensor import BME280Simulator


def main():
    endpoint = os.getenv("WEATHER_API_URL", "http://127.0.0.1:8000").rstrip("/")
    key = os.getenv("INGEST_API_KEY", "")
    if not key:
        raise SystemExit("Set INGEST_API_KEY before running the HTTP gateway.")
    sensor = BME280Simulator(device_id="bme280-external-01", seed=112)
    print(f"Publishing simulated BME280 readings to {endpoint}/api/v1/telemetry")
    while True:
        data = sensor.read()
        payload = {k:v for k,v in data.items() if k not in ("scenario", "source")}
        req = Request(endpoint + "/api/v1/telemetry", data=json.dumps(payload).encode(),
                      headers={"Content-Type": "application/json", "X-API-Key": key}, method="POST")
        try:
            with urlopen(req, timeout=15) as response:
                print(data["recorded_at"], response.status, payload["temperature_c"])
        except Exception as exc:
            print("Gateway request failed:", exc)
        time.sleep(5)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped")
