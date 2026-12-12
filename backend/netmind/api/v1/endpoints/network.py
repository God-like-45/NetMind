"""
Network inventory and telemetry reads.

Metrics come from the persisted `telemetry_samples` table (written by the telemetry
worker), not from the latest incident and not from random numbers. Every endpoint here
requires an authenticated principal.
"""

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from netmind.api.dependencies import Principal, get_principal
from netmind.db.session import get_db_session
from netmind.models.incident import Incident
from netmind.models.telemetry import TelemetrySample
from netmind.models.topology import Device

router = APIRouter()

# How many recent samples to scan when building a "latest value per metric" view.
_LATEST_SCAN_LIMIT = 500


async def _latest_metrics(
    db: AsyncSession, device_id: str
) -> tuple[dict[str, float], datetime | None]:
    """Return the most recent value per metric for a device."""
    result = await db.execute(
        select(TelemetrySample.metric_name, TelemetrySample.metric_value, TelemetrySample.timestamp)
        .where(TelemetrySample.device_id == device_id)
        .order_by(TelemetrySample.timestamp.desc())
        .limit(_LATEST_SCAN_LIMIT)
    )

    latest: dict[str, float] = {}
    newest: datetime | None = None
    for metric_name, metric_value, observed_at in result.all():
        if metric_name not in latest:
            latest[metric_name] = float(metric_value)
        if newest is None or observed_at > newest:
            newest = observed_at
    return latest, newest


@router.get("/topology")
async def get_topology(
    db: AsyncSession = Depends(get_db_session),
    principal: Principal = Depends(get_principal),
):
    """Get the network topology (devices and their interfaces)."""
    result = await db.execute(
        select(Device).options(selectinload(Device.interfaces), selectinload(Device.region))
    )
    devices = result.scalars().all()

    topology = []
    for d in devices:
        topology.append(
            {
                "id": d.id,
                "name": d.name,
                "type": d.device_type,
                "ip_address": d.ip_address,
                "status": d.status,
                "region": d.region.name if d.region else "Unknown",
                "interfaces": [
                    {
                        "id": i.id,
                        "name": i.name,
                        "capacity_mbps": i.capacity_mbps,
                        "status": i.status,
                    }
                    for i in d.interfaces
                ],
            }
        )

    return {"devices": topology}


@router.get("/devices")
async def get_devices(
    db: AsyncSession = Depends(get_db_session),
    principal: Principal = Depends(get_principal),
):
    """Get all network devices."""
    result = await db.execute(select(Device).options(selectinload(Device.region)))
    devices = result.scalars().all()

    return [
        {
            "id": d.id,
            "hostname": d.name,
            "type": d.device_type,
            "ip_address": d.ip_address,
            "status": d.status,
            "location": d.region.name if d.region else "Unknown",
        }
        for d in devices
    ]


@router.get("/devices/{device_id}")
async def get_device(
    device_id: str,
    db: AsyncSession = Depends(get_db_session),
    principal: Principal = Depends(get_principal),
):
    """
    Device detail with the latest recorded metric values.

    `metrics.data_available` is false when no telemetry has been persisted for the device.
    """
    result = await db.execute(
        select(Device)
        .options(selectinload(Device.region), selectinload(Device.interfaces))
        .where((Device.id == device_id) | (Device.name == device_id))
    )
    device = result.scalars().first()

    if not device:
        raise HTTPException(status_code=404, detail="Device not found")

    incident_result = await db.execute(
        select(Incident)
        .where(Incident.entity_id == device.name)
        .order_by(Incident.created_at.desc())
        .limit(5)
    )
    incidents = incident_result.scalars().all()

    metrics, newest = await _latest_metrics(db, device.id)

    recent_incidents = [
        {
            "id": inc.id,
            "title": inc.title,
            "status": inc.status,
            "severity": inc.severity,
            "created_at": inc.created_at.isoformat(),
        }
        for inc in incidents
    ]

    return {
        "identity": {
            "id": device.id,
            "hostname": device.name,
            "type": device.device_type,
            "ip_address": device.ip_address,
            "location": device.region.name if device.region else "Unknown",
            "status": device.status,
        },
        "metrics": {
            **metrics,
            "timestamp": newest.isoformat() if newest else None,
            "data_available": bool(metrics),
            "source": "telemetry_samples" if metrics else "none",
        },
        "interfaces": [
            {
                "id": i.id,
                "name": i.name,
                "capacity_mbps": i.capacity_mbps,
                "status": i.status,
            }
            for i in device.interfaces
        ],
        "incidents": recent_incidents,
        "recent_config_changes": [],
        "config_changes_available": False,
        "generated_at": datetime.now(UTC).isoformat(),
    }


@router.get("/devices/{device_id}/metrics")
async def get_device_metric_series(
    device_id: str,
    metric: str = Query(..., description="Metric name, e.g. cpu_usage_percent"),
    minutes: int = Query(default=60, ge=1, le=1440),
    limit: int = Query(default=200, ge=1, le=2000),
    db: AsyncSession = Depends(get_db_session),
    principal: Principal = Depends(get_principal),
):
    """
    Time series for one metric, oldest first, for charting.

    Returns an empty series (not an error) when the device has no samples in the window,
    so the UI can distinguish "no data" from "request failed".
    """
    device = (
        (
            await db.execute(
                select(Device).where((Device.id == device_id) | (Device.name == device_id))
            )
        )
        .scalars()
        .first()
    )
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")

    since = datetime.now(UTC) - timedelta(minutes=minutes)
    result = await db.execute(
        select(TelemetrySample.timestamp, TelemetrySample.metric_value)
        .where(
            TelemetrySample.device_id == device.id,
            TelemetrySample.metric_name == metric,
            TelemetrySample.timestamp >= since,
        )
        .order_by(TelemetrySample.timestamp.desc())
        .limit(limit)
    )

    points = [
        {"timestamp": timestamp.isoformat(), "value": float(value)}
        for timestamp, value in result.all()
    ]
    points.reverse()  # oldest first for charting

    return {
        "device_id": device.id,
        "metric": metric,
        "window_minutes": minutes,
        "count": len(points),
        "data_available": bool(points),
        "series": points,
    }
