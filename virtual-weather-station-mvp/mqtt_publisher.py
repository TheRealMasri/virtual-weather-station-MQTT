"""Virtual ESP32-like MQTT gateway for a simulated Bosch BME280 sensor.

Reads the existing simulation model and publishes MQTT messages every 2s by
default. Commands arrive over a separate MQTT topic, not via HTTP.
"""
import json
import logging
import os
import ssl
import threading
import time

import paho.mqtt.client as mqtt

from app.sensor import BME280Simulator, SCENARIOS
from app.mqtt_bridge import topic_root

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("aeris.publisher")


def main():
    device_id = os.getenv("DEVICE_ID", "bme280-virtual-01")
    interval = float(os.getenv("SIM_INTERVAL_SECONDS", "2"))
    if interval < 0.2:
        raise SystemExit("SIM_INTERVAL_SECONDS must be >= 0.2")
    sensor = BME280Simulator(device_id=device_id)
    broker = os.getenv("MQTT_HOST", "127.0.0.1")
    port = int(os.getenv("MQTT_PORT", "1883"))
    root = topic_root()
    telemetry = f"{root}/{device_id}/telemetry"
    command = f"{root}/{device_id}/command"
    status = f"{root}/{device_id}/status"
    online = threading.Event()
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                         client_id=f"aeris-sensor-{device_id}")
    username = os.getenv("MQTT_USERNAME", "")
    if username:
        client.username_pw_set(username, os.getenv("MQTT_PASSWORD", "") or None)
    if os.getenv("MQTT_TLS", "false").lower() == "true":
        client.tls_set(cert_reqs=ssl.CERT_REQUIRED)
    client.will_set(status, payload="offline", qos=1, retain=True)

    def on_connect(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            online.clear()
            logger.warning("MQTT connect rejected: %s", reason_code)
            return
        client.subscribe(command, qos=1)
        client.publish(status, "online", qos=1, retain=True)
        online.set()
        logger.info("Connected to %s:%s; publishing on %s", broker, port, telemetry)

    def on_disconnect(client, userdata, flags, reason_code, properties):
        online.clear()
        logger.warning("Disconnected from MQTT: %s", reason_code)

    def on_message(client, userdata, msg):
        if msg.topic != command:
            return
        try:
            data = json.loads(msg.payload)
            value = data["scenario"]
            if value not in SCENARIOS:
                raise ValueError("Invalid scenario")
            sensor.set_scenario(value)
            logger.info("Scenario switched to %s", value)
        except (ValueError, KeyError, TypeError) as exc:
            logger.warning("Ignored invalid command: %s", exc)

    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    client.connect_async(broker, port, 60)
    client.loop_start()
    logger.info("Virtual BME280 started (every %.1fs); waiting for MQTT", interval)

    try:
        while True:
            if online.wait(timeout=1):
                reading = sensor.read()
                result = client.publish(telemetry, json.dumps(reading), qos=1, retain=False)
                if result.rc != mqtt.MQTT_ERR_SUCCESS:
                    logger.warning("Publish failed with code %s", result.rc)
                else:
                    logger.info("Published #%s: %.2f°C, %.1f%% RH, %.1f hPa",
                                reading["sequence"], reading["temperature_c"],
                                reading["humidity_pct"], reading["pressure_hpa"])
                time.sleep(interval)
    except KeyboardInterrupt:
        logger.info("Sensor stopped")
    finally:
        if online.is_set():
            client.publish(status, "offline", qos=1, retain=True).wait_for_publish(timeout=3)
        client.disconnect()
        client.loop_stop()


if __name__ == "__main__":
    main()
