"""
Delete telemetry samples older than the retention window.

`telemetry_samples` grows by one row per metric per device per tick, so without a prune it
grows without limit. Run this from cron (or a Kubernetes CronJob) once a day:

    python scripts/prune_telemetry.py --days 7

On PostgreSQL the long-term fix is a TimescaleDB hypertable with a retention policy; this
script is the portable version that works on plain Postgres.
"""

import argparse
import asyncio
from datetime import UTC, datetime, timedelta

from netmind.db.session import get_session_factory, init_db
from netmind.models.telemetry import TelemetrySample
from sqlalchemy import delete, func, select


async def prune(days: int, dry_run: bool = False) -> int:
    await init_db()
    cutoff = datetime.now(UTC) - timedelta(days=days)

    async with get_session_factory()() as session:
        count = (
            await session.execute(
                select(func.count())
                .select_from(TelemetrySample)
                .where(TelemetrySample.timestamp < cutoff)
            )
        ).scalar_one()

        if dry_run or count == 0:
            return int(count)

        await session.execute(
            delete(TelemetrySample).where(TelemetrySample.timestamp < cutoff)
        )
        await session.commit()
        return int(count)


def main() -> int:
    parser = argparse.ArgumentParser(description="Delete old telemetry samples.")
    parser.add_argument("--days", type=int, default=7, help="keep this many days")
    parser.add_argument("--dry-run", action="store_true", help="count only, delete nothing")
    args = parser.parse_args()

    if args.days < 1:
        parser.error("--days must be at least 1")

    removed = asyncio.run(prune(args.days, args.dry_run))
    verb = "would delete" if args.dry_run else "deleted"
    print(f"{verb} {removed} samples older than {args.days} days")  # noqa: T201 - CLI output
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
