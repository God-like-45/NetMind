"""
Manual smoke test for incident idempotency and the inference endpoints.

Changes: the base URL pointed at port 8000 while the backend publishes 8001, and the
inference endpoints now require authentication, so this script logs in first.
"""

import asyncio
import logging
import os

import httpx

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

API_URL = os.environ.get("NETMIND_API_BASE_URL", "http://localhost:8001").rstrip("/") + "/api/v1"
EMAIL = os.environ.get("SEED_ADMIN_EMAIL", "admin@netmind.local")
PASSWORD = os.environ.get("SEED_ADMIN_PASSWORD", "admin123")


async def get_headers(client: httpx.AsyncClient) -> dict:
    res = await client.post(
        f"{API_URL}/auth/login", data={"username": EMAIL, "password": PASSWORD}, timeout=15.0
    )
    res.raise_for_status()
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


async def test_duplicate_events():
    logger.info("Testing duplicate events & idempotency...")
    payload = {
        "title": "High CPU Anomaly on Router B",
        "severity": "HIGH",
        "entity_id": "router-b-id",
        "entity_type": "device",
        "correlation_id": "corr-cpu-router-b-2026",
    }

    async with httpx.AsyncClient() as client:
        res1 = await client.post(f"{API_URL}/incidents", json=payload)
        logger.info("Req 1 status: %s", res1.status_code)

        res2 = await client.post(f"{API_URL}/incidents", json=payload)
        logger.info("Req 2 status: %s (expect 200 or 409, duplicate blocked)", res2.status_code)

        same_id = res1.status_code == 201 and res1.json().get("id") == res2.json().get("id")
        if same_id or res2.status_code == 409:
            logger.info("Duplicate events test passed.")
        else:
            logger.error("Duplicate events test failed.")


async def test_concurrent_creation():
    logger.info("Testing concurrent incident creation...")
    payload = {
        "title": "Link Down Anomaly",
        "severity": "CRITICAL",
        "entity_id": "link-123",
        "entity_type": "link",
        "correlation_id": "corr-link-down-123",
    }

    async with httpx.AsyncClient() as client:
        tasks = [client.post(f"{API_URL}/incidents", json=payload) for _ in range(5)]
        responses = await asyncio.gather(*tasks, return_exceptions=True)

        ok = sum(
            1 for r in responses if isinstance(r, httpx.Response) and r.status_code in (200, 201)
        )
        conflicts = sum(
            1 for r in responses if isinstance(r, httpx.Response) and r.status_code == 409
        )
        logger.info("Successful: %s, conflicts: %s", ok, conflicts)
        if ok + conflicts == 5:
            logger.info("Concurrent test handled the uniqueness constraint correctly.")
        else:
            logger.error("Unexpected responses in concurrent test.")


async def test_inference_endpoints():
    logger.info("Testing inference endpoints (authenticated)...")
    async with httpx.AsyncClient() as client:
        try:
            headers = await get_headers(client)
        except Exception as exc:
            logger.error("Login failed (%s). Run scripts/seed_users.py first.", exc)
            return

        res1 = await client.post(
            f"{API_URL}/predictions/anomaly",
            json={
                "entity_id": "device-1",
                "entity_type": "device",
                "features": {"rolling_mean_latency": 160.0},
            },
            headers=headers,
        )
        logger.info("Anomaly (%s): %s", res1.status_code, res1.json())

        res2 = await client.post(
            f"{API_URL}/predictions/failure-risk",
            json={
                "entity_id": "device-1",
                "entity_type": "device",
                "features": {"rolling_z_score_cpu": 5.0},
            },
            headers=headers,
        )
        logger.info("Failure risk (%s): %s", res2.status_code, res2.json())


async def main():
    await test_inference_endpoints()
    await test_duplicate_events()
    await test_concurrent_creation()
    logger.info("All tests executed.")


if __name__ == "__main__":
    asyncio.run(main())
