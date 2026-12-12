"""
Incident consumer: runs the LangGraph investigation and records its outcome.

Status mapping (fix)
--------------------
The worker used to set every investigated incident to CONFIRMED, even when the graph
escalated or the recommendation had zero confidence - so a failed investigation looked
identical to a confident one. Now:

  escalated / zero-confidence recommendation -> status stays INVESTIGATING,
      human_approval_state = "ESCALATED", and the description says so.
  confident recommendation -> status CONFIRMED, human_approval_state = "PENDING"
      (a human still has to approve before anything happens).

Either way the AI only ever writes text. No remediation is executed.
"""

import asyncio
import json
import logging
import os

from aiokafka import AIOKafkaConsumer
from dotenv import load_dotenv
from sqlalchemy import select

os.environ["POSTGRES_HOST"] = "localhost"
os.environ.setdefault("OLLAMA_HOST", "http://localhost:11434")

load_dotenv(os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../.env")))

from netmind.agent.state import AgentStateEnum  # noqa: E402
from netmind.agent.workflow import build_investigation_graph  # noqa: E402
from netmind.core.config import get_kafka_settings  # noqa: E402
from netmind.db.session import get_session_factory, init_db  # noqa: E402
from netmind.models.incident import Incident, IncidentStatus  # noqa: E402

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Confidence below which a recommendation is treated as inconclusive.
MIN_ACTIONABLE_CONFIDENCE = 0.5


async def process_incident_events():
    await init_db()
    settings = get_kafka_settings()
    bootstrap_servers = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9093")

    consumer = AIOKafkaConsumer(
        settings.topic_incident_events,
        bootstrap_servers=bootstrap_servers,
        group_id="incident-worker-group-v2",
        auto_offset_reset="earliest",
    )

    await consumer.start()
    logger.info("Incident worker listening on %s", settings.topic_incident_events)

    graph = build_investigation_graph()

    try:
        async for msg in consumer:
            try:
                event = json.loads(msg.value.decode("utf-8"))
            except json.JSONDecodeError:
                logger.error("Malformed incident event, skipping")
                continue

            incident_id = event.get("incident_id")
            if event.get("action") != "created" or not incident_id:
                continue

            logger.info("Received event: %s", event)

            async with get_session_factory()() as session:
                result = await session.execute(select(Incident).where(Incident.id == incident_id))
                incident = result.scalars().first()
                if not incident or incident.status != IncidentStatus.DETECTED:
                    continue

                incident.status = IncidentStatus.INVESTIGATING
                entity_id = incident.entity_id
                await session.commit()

                initial_state = {
                    "incident_id": incident_id,
                    "entity_id": entity_id,
                    "status": AgentStateEnum.CREATED,
                    "audit_log": [],
                    "plan": [],
                    "evidence": [],
                    "iteration_count": 0,
                    "validation_feedback": "",
                    # Worker-initiated investigation: system identity. Tools use the
                    # configured INTERNAL_API_KEY for service-to-service auth.
                    "user_roles": ["admin", "engineer"],
                    "user_token": None,
                    "evidence_availability": {},
                }

                logger.info("Starting agent investigation for %s", incident_id)
                final_state = await graph.ainvoke(initial_state)

                recommendation = final_state.get("recommendation", {}) or {}
                confidence = float(recommendation.get("confidence", 0.0) or 0.0)
                finding = recommendation.get("finding", "No finding produced")
                action = recommendation.get("recommended_action", "")
                agent_status = final_state.get("status")
                escalated = agent_status == AgentStateEnum.ESCALATED

                # Re-read: the graph awaits network calls, so the row may have changed.
                result = await session.execute(select(Incident).where(Incident.id == incident_id))
                incident = result.scalars().first()
                if not incident:
                    continue

                incident.description = f"AI Root Cause: {finding}\n\nRecommended Action: {action}"
                incident.confidence = confidence

                if escalated or confidence < MIN_ACTIONABLE_CONFIDENCE:
                    incident.status = IncidentStatus.INVESTIGATING
                    incident.human_approval_state = "ESCALATED"
                    incident.description = (
                        "Investigation inconclusive - escalated for manual review.\n\n"
                        f"{incident.description}"
                    )
                    logger.warning(
                        "Incident %s escalated (confidence=%.2f)", incident_id, confidence
                    )
                else:
                    incident.status = IncidentStatus.CONFIRMED
                    incident.human_approval_state = "PENDING"
                    logger.info("Incident %s awaiting human approval", incident_id)

                if action:
                    incident.recommended_actions = [action]

                await session.commit()

    finally:
        await consumer.stop()


if __name__ == "__main__":
    asyncio.run(process_incident_events())
