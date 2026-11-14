"""MQTT subscriber for real-time weather telemetry and scenario control.

This gateway runs in the FastAPI process (one worker only). MQTT clients are
reconnected by Paho's network loop, which also invokes the subscriber callbacks.
"""
import json
import logging
import os
import ssl
import uuid
from datetime import datetime, timezone
from typing import Callable

from .sensor import SCENARIOS
from .telemetry import validated_reading

logger = logging.getLogger(__name__)


def topic_root() -> str:
    return os.getenv("MQTT_TOPIC_ROOT", "aeris/stations").strip("/")


def telemetry_topic(device_id: str) -> str:
    return f"{topic_root()}/{device_id}/telemetry"


def command_topic(device_id: str) -> str:
    return f"{topic_root()}/{device_id}/command"


def parse_telemetry(topic: str, raw: bytes, *, root: str | None = None) -> dict:
    """Strict topic/payload matching prevents accidental cross-device inserts.

    This does not authenticate the publisher; use broker credentials and ACLs.
    """
    prefix = (root or topic_root()) + "/"
    if not topic.startswith(prefix) or not topic.endswith("/telemetry"):
        raise ValueError("Unexpected MQTT topic")
    device_id = topic[len(prefix):-len("/telemetry")]
    if not device_id or "/" in device_id:
        raise ValueError("Unexpected MQTT device ID in topic")
    if len(raw) > 4096:
        raise ValueError("Telemetry payload too large")
    payload = json.loads(raw)
    if not isinstance(payload, dict) or payload.get("device_id") != device_id:
        raise ValueError("MQTT topic device ID does not match payload")
    scenario = payload.get("scenario", "normal")
    if scenario not in SCENARIOS:
        raise ValueError("Unknown weather scenario")
    return validated_reading(payload, source="mqtt", scenario=scenario)


class MqttBridge:
    def __init__(self, on_reading: Callable[[dict], None], *, host: str | None = None,
                 port: int | None = None, root: str | None = None):
        # Imported lazily: the legacy HTTP mode can work without MQTT installed.
        import paho.mqtt.client as mqtt
        self._mqtt = mqtt
        self.host = host or os.getenv("MQTT_HOST", "127.0.0.1")
        self.port = int(port or os.getenv("MQTT_PORT", "1883"))
        self.root = (root or topic_root()).strip("/")
        self.on_reading = on_reading
        self.connected = False
        self.messages_received = 0
        self.messages_rejected = 0
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                                  client_id=f"aeris-backend-{uuid.uuid4().hex[:10]}")
        username = os.getenv("MQTT_USERNAME", "")
        password = os.getenv("MQTT_PASSWORD", "")
        if username:
            self.client.username_pw_set(username, password or None)
        if os.getenv("MQTT_TLS", "false").lower() == "true":
            self.client.tls_set(cert_reqs=ssl.CERT_REQUIRED)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message

    def start(self):
        self.client.connect_async(self.host, self.port, 60)
        self.client.loop_start()
        logger.info("MQTT subscriber connecting to %s:%s", self.host, self.port)

    def stop(self):
        self.client.disconnect()
        self.client.loop_stop()
        self.connected = False

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        self.connected = not reason_code.is_failure
        if self.connected:
            client.subscribe(f"{self.root}/+/telemetry", qos=1)
            logger.info("MQTT subscribed to %s/+/telemetry", self.root)
        else:
            logger.warning("MQTT broker rejected connection: %s", reason_code)

    def _on_disconnect(self, client, userdata, disconnect_flags, reason_code, properties):
        self.connected = False
        logger.warning("MQTT subscriber disconnected: %s", reason_code)

    def _on_message(self, client, userdata, msg):
        try:
            reading = parse_telemetry(msg.topic, msg.payload, root=self.root)
            self.on_reading(reading)
            self.messages_received += 1
        except (ValueError, TypeError, KeyError, UnicodeDecodeError) as exc:
            self.messages_rejected += 1
            logger.warning("Rejected invalid MQTT telemetry: %s", exc)
        except Exception:
            self.messages_rejected += 1
            logger.exception("Error processing MQTT telemetry")

    def publish_scenario(self, device_id: str, scenario: str):
        if scenario not in SCENARIOS:
            raise ValueError("Unknown scenario")
        if not self.connected:
            raise RuntimeError("MQTT broker is not connected")
        info = self.client.publish(
            f"{self.root}/{device_id}/command",
            json.dumps({"scenario": scenario}), qos=1, retain=False
        )
        if info.rc != self._mqtt.MQTT_ERR_SUCCESS:
            raise RuntimeError("MQTT publish was not queued")
        # An accepted publish is not proof the virtual station applied the change.
        return info
