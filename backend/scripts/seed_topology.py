"""
Seed a small, deterministic topology.

The dashboard, the device pages and the topology view all read from these tables. Without
this seed a fresh install shows empty screens. Device ids match the ids that
`data/synthetic/generator.py` sends, so telemetry lands on real devices.

Idempotent: run it as often as you like.
"""

import asyncio

from netmind.db.session import get_session_factory, init_db
from netmind.models.topology import Device, DeviceType, Interface, Link, Region
from sqlalchemy import select

REGIONS = [
    ("NYC", "New York"),
    ("LDN", "London"),
]

DEVICES = [
    ("router-core-01", DeviceType.ROUTER, "10.0.0.1", "NYC"),
    ("router-core-02", DeviceType.ROUTER, "10.0.0.2", "LDN"),
    ("switch-access-01", DeviceType.SWITCH, "10.0.1.1", "NYC"),
    ("fw-edge-01", DeviceType.FIREWALL, "10.0.2.1", "LDN"),
]

INTERFACES = [
    ("router-core-01", "eth0"),
    ("router-core-01", "eth1"),
    ("router-core-02", "eth0"),
    ("router-core-02", "eth1"),
    ("switch-access-01", "eth0"),
    ("fw-edge-01", "eth0"),
]

# (source device, source interface, target device, target interface, capacity, latency)
LINKS = [
    ("router-core-01", "eth0", "router-core-02", "eth0", 10000.0, 8.0),
    ("router-core-01", "eth1", "switch-access-01", "eth0", 1000.0, 2.0),
    ("router-core-02", "eth1", "fw-edge-01", "eth0", 1000.0, 3.0),
]


async def seed_topology() -> None:
    await init_db()
    factory = get_session_factory()

    async with factory() as session:
        regions: dict[str, Region] = {}
        for name, description in REGIONS:
            existing = (
                await session.execute(select(Region).where(Region.name == name))
            ).scalars().first()
            if existing is None:
                existing = Region(name=name, description=description)
                session.add(existing)
            regions[name] = existing
        await session.flush()

        devices: dict[str, Device] = {}
        for name, device_type, ip_address, region in DEVICES:
            existing = (
                await session.execute(select(Device).where(Device.name == name))
            ).scalars().first()
            if existing is None:
                existing = Device(
                    id=name,
                    name=name,
                    device_type=device_type,
                    ip_address=ip_address,
                    region_id=regions[region].id,
                    status="active",
                )
                session.add(existing)
            devices[name] = existing
        await session.flush()

        interfaces: dict[tuple[str, str], Interface] = {}
        for device_name, interface_name in INTERFACES:
            existing = (
                await session.execute(
                    select(Interface).where(
                        Interface.device_id == devices[device_name].id,
                        Interface.name == interface_name,
                    )
                )
            ).scalars().first()
            if existing is None:
                existing = Interface(
                    name=interface_name,
                    device_id=devices[device_name].id,
                    capacity_mbps=1000.0,
                    status="up",
                )
                session.add(existing)
            interfaces[(device_name, interface_name)] = existing
        await session.flush()

        for source, source_if, target, target_if, capacity, latency in LINKS:
            source_id = interfaces[(source, source_if)].id
            target_id = interfaces[(target, target_if)].id
            existing = (
                await session.execute(
                    select(Link).where(
                        Link.source_interface_id == source_id,
                        Link.target_interface_id == target_id,
                    )
                )
            ).scalars().first()
            if existing is None:
                session.add(
                    Link(
                        source_interface_id=source_id,
                        target_interface_id=target_id,
                        capacity_mbps=capacity,
                        latency_ms=latency,
                        status="up",
                    )
                )

        await session.commit()

    print(  # noqa: T201 - CLI output
        f"Topology ready: {len(REGIONS)} regions, {len(DEVICES)} devices, "
        f"{len(INTERFACES)} interfaces, {len(LINKS)} links."
    )


if __name__ == "__main__":
    asyncio.run(seed_topology())
