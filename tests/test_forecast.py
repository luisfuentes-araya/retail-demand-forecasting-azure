import json
import os
import pika
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_endpoint():
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"


def test_predict_and_publish_to_rabbitmq():
    host = os.getenv("RABBITMQ_HOST", "localhost")
    port = int(os.getenv("RABBITMQ_PORT", "5672"))
    user = os.getenv("RABBITMQ_USER", "guest")
    password = os.getenv("RABBITMQ_PASS", "guest")
    queue_name = os.getenv("RABBITMQ_QUEUE", "demand_forecasts")

    creds = pika.PlainCredentials(user, password)
    conn = pika.BlockingConnection(pika.ConnectionParameters(host=host, port=port, credentials=creds))
    ch = conn.channel()
    ch.queue_declare(queue=queue_name, durable=True)
    ch.queue_purge(queue=queue_name)
    conn.close()

    response = client.post(
        "/predict",
        json={
            "store_id": "CL-001",
            "sku_id": "SKU-100",
            "history": [10.0, 12.0, 14.0, 16.0],
            "horizon_days": 5,
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["queued_in_rabbitmq"] is True
    assert data["forecast"]["daily_forecast"] == 14.3
    assert data["forecast"]["total_forecast"] == 71.5

    conn = pika.BlockingConnection(pika.ConnectionParameters(host=host, port=port, credentials=creds))
    ch = conn.channel()
    method_frame, _, body = ch.basic_get(queue=queue_name, auto_ack=True)
    conn.close()

    assert method_frame is not None
    msg = json.loads(body.decode("utf-8"))
    assert msg["store_id"] == "CL-001"
    assert msg["forecast"]["total_forecast"] == 71.5
