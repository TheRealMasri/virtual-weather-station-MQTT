"""Illustrative Bosch BME280-inspired environmental sensor emulator.

Hardware reference: BME280 measures temperature, relative humidity and
barometric pressure via I2C or SPI. The HTTP gateway is a separate simulated
host/controller; BME280 does not have native networking.

Values and dynamics are simulated, never reported as real weather observations.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import math
import random
from threading import Lock


SCENARIOS = {
    "normal": {"label": "Normal", "temperature": 21.6, "humidity": 54.0, "pressure": 1013.2},
    "heatwave": {"label": "Heatwave", "temperature": 33.0, "humidity": 32.0, "pressure": 1009.3},
    "cold_front": {"label": "Cold front", "temperature": 11.5, "humidity": 76.0, "pressure": 1003.0},
    "storm": {"label": "Low-pressure storm", "temperature": 17.4, "humidity": 88.0, "pressure": 986.5},
}


@dataclass
class BME280Simulator:
    device_id: str = "bme280-virtual-01"
    seed: int = 23
    scenario: str = "normal"
    _rng: random.Random = field(init=False, repr=False)
    _lock: Lock = field(init=False, repr=False)
    _sequence: int = field(init=False, default=0)
    _temp: float = field(init=False, default=21.6)
    _humidity: float = field(init=False, default=54.0)
    _pressure: float = field(init=False, default=1013.2)

    def __post_init__(self) -> None:
        self._rng = random.Random(self.seed)
        self._lock = Lock()
        if self.scenario not in SCENARIOS:
            raise ValueError(f"Unknown scenario: {self.scenario}")

    def set_scenario(self, value: str) -> None:
        if value not in SCENARIOS:
            raise ValueError(f"Unknown scenario: {value}")
        with self._lock:
            self.scenario = value

    def read(self, when: datetime | None = None) -> dict:
        """Generate a reading; normal operation changes slowly from sample to sample.

        This model is for dashboard/software testing, not physical calibration.
        """
        with self._lock:
            self._sequence += 1
            s = SCENARIOS[self.scenario]
            phase = self._sequence / 32.0
            temp_target = s["temperature"] + 0.9 * math.sin(phase)
            humidity_target = s["humidity"] - 1.8 * (temp_target - s["temperature"])
            pressure_target = s["pressure"] + 0.7 * math.sin(phase / 2)

            self._temp += 0.085 * (temp_target - self._temp) + self._rng.gauss(0, 0.065)
            self._humidity += 0.095 * (humidity_target - self._humidity) + self._rng.gauss(0, 0.19)
            self._pressure += 0.075 * (pressure_target - self._pressure) + self._rng.gauss(0, 0.045)

            now = when or datetime.now(timezone.utc)
            if now.tzinfo is None or now.utcoffset() is None:
                raise ValueError("Timestamp must be timezone-aware")
            return {
                "device_id": self.device_id,
                "sequence": self._sequence,
                "recorded_at": now.astimezone(timezone.utc).isoformat(timespec="milliseconds"),
                "temperature_c": round(max(-40.0, min(85.0, self._temp)), 2),
                "humidity_pct": round(max(0.0, min(100.0, self._humidity)), 2),
                "pressure_hpa": round(max(300.0, min(1100.0, self._pressure)), 2),
                "scenario": self.scenario,
                "source": "simulation",
            }
