"""
Import the Cisco IE telemetry dataset into NetMind.

Source: https://github.com/cisco-ie/telemetry, Community Data License Agreement 1.0.
Real telemetry from a Cisco test network: spine and leaf switches.

Datasets in the repo:
    baseline  0/baseline_no_anomaly.csv.gz       1 hour, no faults
    bgp       2/bgpclear.csv.zip                 BGP clear events, with ground truth times
    portflap  4/portflaptypes.csv.gz             port flaps, transceiver pulls, admin shut

Each CSV row is one sensor sample. The importer turns it into one reading:
    {"device_id": "spine2", "timestamp": ..., "metric_name": "input-errors", "metric_value": 0}

Usage:
    python scripts/import_cisco_ie.py --dataset portflap --limit 5000 --to none
    python scripts/import_cisco_ie.py --dataset portflap --limit 5000
    python scripts/import_cisco_ie.py --csv /path/to/portflaptypes.csv.gz --to db --limit 5000
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from netmind.ml.cisco import DATASETS, download, readings


async def send_to_kafka(items: list[dict]) -> int:
    from aiokafka import AIOKafkaProducer

    bootstrap = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9093")
    producer = AIOKafkaProducer(
        bootstrap_servers=bootstrap,
        value_serializer=lambda v: json.dumps(v).encode("utf-8"),
    )
    await producer.start()
    try:
        for item in items:
            await producer.send_and_wait("netmind.telemetry", item)
    finally:
        await producer.stop()
    return len(items)


async def write_to_db(items: list[dict]) -> int:
    from datetime import datetime

    from netmind.db.session import get_session_factory, init_db
    from netmind.models.telemetry import TelemetrySample

    await init_db()
    async with get_session_factory()() as session:
        for item in items:
            session.add(
                TelemetrySample(
                    timestamp=datetime.fromisoformat(item["timestamp"]),
                    device_id=item["device_id"],
                    metric_name=item["metric_name"],
                    metric_value=item["metric_value"],
                )
            )
        await session.commit()
    return len(items)


async def main() -> int:
    parser = argparse.ArgumentParser(description="Import Cisco IE telemetry into NetMind.")
    parser.add_argument("--dataset", choices=sorted(DATASETS), default="portflap")
    parser.add_argument("--csv", type=Path, help="local CSV, .gz or .zip instead of a download")
    parser.add_argument("--limit", type=int, default=5000, help="readings to import")
    parser.add_argument("--devices", nargs="*", help="only these Producer names")
    parser.add_argument("--to", choices=["kafka", "db", "none"], default="kafka")
    args = parser.parse_args()

    path = args.csv or download(args.dataset)
    wanted = set(args.devices) if args.devices else None

    items = []
    for item in readings(path):
        if wanted and item["device_id"] not in wanted:
            continue
        items.append(item)
        if len(items) >= args.limit:
            break

    if not items:
        print("No readings found. Check the file and --devices.")
        return 1

    devices_seen = sorted({i["device_id"] for i in items})
    metrics_seen = sorted({i["metric_name"] for i in items})
    print(f"Readings: {len(items)}")
    print(f"Devices:  {', '.join(devices_seen)}")
    print(f"Metrics:  {len(metrics_seen)} ({', '.join(metrics_seen[:8])}...)")

    if args.to == "none":
        print("No destination selected (--to none). Nothing was written.")
        return 0

    if args.to == "kafka":
        sent = await send_to_kafka(items)
        print(f"Sent {sent} readings to Kafka topic netmind.telemetry")
    else:
        written = await write_to_db(items)
        print(f"Wrote {written} samples to telemetry_samples")

    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
