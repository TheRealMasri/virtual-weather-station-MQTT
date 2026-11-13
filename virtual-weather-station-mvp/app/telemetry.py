"""Shared validation for HTTP-ingested and MQTT-ingested BME280 samples."""
from datetime import datetime, timezone
from pydantic import BaseModel, Field, field_validator


class ReadingIn(BaseModel):
    device_id: str = Field(min_length=3, max_length=80, pattern=r"^[a-zA-Z0-9_-]+$")
    sequence: int = Field(ge=1)
    recorded_at: datetime
    temperature_c: float = Field(ge=-40, le=85)
    humidity_pct: float = Field(ge=0, le=100)
    pressure_hpa: float = Field(ge=300, le=1100)

    @field_validator("recorded_at")
    @classmethod
    def timezone_required(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Timestamp must include a timezone")
        return value.astimezone(timezone.utc)


def validated_reading(payload: dict, *, source: str, scenario: str) -> dict:
    """Return a normalized DB-ready sample; never trust metadata from the publisher."""
    data = ReadingIn.model_validate(payload)
    now = datetime.now(timezone.utc)
    if abs((now - data.recorded_at).total_seconds()) > 86400:
        raise ValueError("Telemetry timestamp is more than one day from server time")
    reading = data.model_dump(mode="json")
    reading["recorded_at"] = data.recorded_at.isoformat(timespec="milliseconds")
    reading["scenario"] = scenario
    reading["source"] = source
    return reading
