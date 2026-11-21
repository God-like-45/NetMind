import asyncio
import json
import os

import httpx

API_BASE = os.environ.get("NETMIND_API_BASE_URL", "http://localhost:8001").rstrip("/")
EMAIL = os.environ.get("SEED_ADMIN_EMAIL", "admin@netmind.local")
PASSWORD = os.environ.get("SEED_ADMIN_PASSWORD", "admin123")


async def test_query():
    query = "What should I do if a router experiences BGP flapping?"
    print(f"Query: {query}")

    async with httpx.AsyncClient() as client:
        try:
            # RAG requires an authenticated caller; document roles come from the token.
            login = await client.post(
                f"{API_BASE}/api/v1/auth/login",
                data={"username": EMAIL, "password": PASSWORD},
                timeout=15.0,
            )
            login.raise_for_status()
            token = login.json()["access_token"]

            res = await client.post(
                f"{API_BASE}/api/v1/rag/query",
                json={"query": query, "top_k": 3},
                headers={"Authorization": f"Bearer {token}"},
                timeout=120.0,
            )
            print(f"Status: {res.status_code}")
            print(json.dumps(res.json(), indent=2))
        except Exception as e:
            print(f"Failed to query: {e}")


if __name__ == "__main__":
    asyncio.run(test_query())
