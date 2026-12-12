from datetime import UTC, datetime

import pytest
from netmind.schemas.events import AlarmEvent, TelemetryEvent
from pydantic import ValidationError


def test_telemetry_event_valid():
    event = TelemetryEvent(
        timestamp=datetime.now(UTC), device_id="dev1", metric_name="latency", metric_value=12.5
    )
    assert event.device_id == "dev1"
    assert event.metric_value == 12.5


def test_telemetry_event_missing_fields():
    with pytest.raises(ValidationError):
        TelemetryEvent(device_id="dev1", metric_name="latency")


def test_alarm_event_valid_severity():
    event = AlarmEvent(
        timestamp=datetime.now(UTC),
        alarm_id="al1",
        device_id="dev1",
        severity="CRITICAL",
        description="High latency",
    )
    assert event.severity == "CRITICAL"


def test_alarm_event_invalid_severity():
    with pytest.raises(ValidationError):
        AlarmEvent(
            timestamp=datetime.now(UTC),
            alarm_id="al1",
            device_id="dev1",
            severity="BROKEN",  # Invalid Literal
            description="Bad severity",
        )
