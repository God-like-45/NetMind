from locust import HttpUser, task, between
import os
import random


class NetMindLoadTestUser(HttpUser):
    wait_time = between(1, 3)

    def on_start(self):
        """Log in once per simulated user.

        The agent endpoint requires a real bearer token; the previous version sent the
        literal string 'Bearer fake_token', so every investigation request returned 401
        and the load test measured authentication failures rather than inference.
        """
        self.token = os.environ.get("NETMIND_TOKEN")
        if self.token:
            return
        email = os.environ.get("SEED_ADMIN_EMAIL", "admin@netmind.local")
        password = os.environ.get("SEED_ADMIN_PASSWORD", "admin123")
        res = self.client.post(
            "/api/v1/auth/login", data={"username": email, "password": password}
        )
        self.token = res.json().get("access_token") if res.ok else None

    @property
    def auth(self):
        return {"Authorization": f"Bearer {self.token}"} if self.token else {}

    @task(3)
    def view_dashboard(self):
        """Simulate users refreshing the overview dashboard."""
        self.client.get("/api/v1/network/topology", headers=self.auth)
        
    @task(1)
    def view_incidents(self):
        """Simulate users checking active incidents."""
        self.client.get("/api/v1/incidents", headers=self.auth)

    @task(1)
    def trigger_investigation(self):
        """Simulate heavy agentic load."""
        # For safety in load testing, hit a read-only or stubbed endpoint if possible
        # or the actual investigation API if specifically benchmarking LLM throughput
        if not self.token:
            return
        self.client.post(
            "/api/v1/agent/investigate",
            json={
                "incident_id": f"INC-LOAD-{random.randint(100, 999)}",
                "entity_id": "router-core-01",
            },
            headers=self.auth,
        )

# NOTE: These tests measure the ACTUAL local environment capacity. 
# Do NOT claim production capacity based on these results.
