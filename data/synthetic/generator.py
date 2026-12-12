import asyncio
import json
import random
import time
from datetime import datetime, timezone
from aiokafka import AIOKafkaProducer

# Kafka settings
KAFKA_BOOTSTRAP_SERVERS = "localhost:9093"
TOPIC_TELEMETRY = "netmind.telemetry"

# List of mock network devices
DEVICES = [
    {"id": "router-core-01", "type": "router", "site": "NYC"},
    {"id": "router-core-02", "type": "router", "site": "LDN"},
    {"id": "switch-access-01", "type": "switch", "site": "NYC"},
    {"id": "fw-edge-01", "type": "firewall", "site": "LDN"},
]

def generate_telemetry(device):
    """Generate fake telemetry data for a device."""
    # Base normal metrics
    cpu = random.uniform(10.0, 45.0)
    memory = random.uniform(30.0, 70.0)
    temperature = random.uniform(35.0, 50.0)
    
    latency = random.uniform(8.0, 12.0)
    packet_loss = random.uniform(0.0, 0.02)

    # 5% chance to inject one fault family. The detector model was trained on these
    # three shapes, so the producer must be able to emit all of them.
    if random.random() < 0.05:
        fault = random.choice(["cpu", "latency", "loss"])
        if fault == "cpu":
            cpu = random.uniform(85.0, 99.0)
        elif fault == "latency":
            latency = random.uniform(100.0, 115.0)
        else:
            packet_loss = random.uniform(4.0, 6.0)
        print(f"Anomaly injected for {device['id']}: {fault}")

    return {
        "device_id": device["id"],
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "metrics": {
            "cpu_usage_percent": round(cpu, 2),
            "memory_usage_percent": round(memory, 2),
            "temperature_celsius": round(temperature, 2),
            "latency_ms": round(latency, 2),
            "packet_loss_percent": round(packet_loss, 3),
            "active_connections": random.randint(100, 5000)
        }
    }

async def produce_telemetry():
    """Continuously stream telemetry data to Kafka."""
    producer = AIOKafkaProducer(
        bootstrap_servers=KAFKA_BOOTSTRAP_SERVERS,
        value_serializer=lambda v: json.dumps(v).encode('utf-8')
    )
    
    await producer.start()
    print(f"Connected to Kafka at {KAFKA_BOOTSTRAP_SERVERS}")
    print(f"Starting synthetic telemetry stream to topic '{TOPIC_TELEMETRY}'...\n")
    
    try:
        while True:
            for device in DEVICES:
                payload = generate_telemetry(device)
                await producer.send_and_wait(TOPIC_TELEMETRY, payload)
                print(f"Sent: {payload['device_id']} | CPU: {payload['metrics']['cpu_usage_percent']}%")
            
            # Wait 2 seconds before the next batch
            await asyncio.sleep(2)
    except KeyboardInterrupt:
        print("\nStopping telemetry generator...")
    finally:
        await producer.stop()

if __name__ == "__main__":
    asyncio.run(produce_telemetry())
