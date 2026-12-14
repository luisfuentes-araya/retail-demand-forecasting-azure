import json
import os
import pika

from app.forecaster import predict_demand


def process_batch_records(records: list[dict]) -> list[dict]:
    """Processes a batch of store/SKU demand records."""
    outputs = []
    for item in records:
        forecast = predict_demand(
            store_id=item["store_id"],
            sku_id=item["sku_id"],
            history=item["history"],
            horizon_days=int(item.get("horizon_days", 7)),
        )
        outputs.append(forecast)
    return outputs


def consume_once(max_messages: int = 10) -> int:
    """Consumes up to max_messages from RabbitMQ queue and logs processed forecasts."""
    host = os.getenv("RABBITMQ_HOST", "localhost")
    port = int(os.getenv("RABBITMQ_PORT", "5672"))
    user = os.getenv("RABBITMQ_USER", "guest")
    password = os.getenv("RABBITMQ_PASS", "guest")
    queue_name = os.getenv("RABBITMQ_QUEUE", "demand_forecasts")

    creds = pika.PlainCredentials(user, password)
    conn = pika.BlockingConnection(pika.ConnectionParameters(host=host, port=port, credentials=creds))
    ch = conn.channel()
    ch.queue_declare(queue=queue_name, durable=True)

    processed = 0
    while processed < max_messages:
        method_frame, _, body = ch.basic_get(queue=queue_name, auto_ack=False)
        if method_frame is None:
            break
        payload = json.loads(body.decode("utf-8"))
        _ = predict_demand(
            store_id=payload["store_id"],
            sku_id=payload["sku_id"],
            history=payload.get("history", [payload.get("daily_forecast", 10.0)]),
            horizon_days=int(payload.get("horizon_days", 7)),
        )
        ch.basic_ack(delivery_tag=method_frame.delivery_tag)
        processed += 1

    conn.close()
    return processed


if __name__ == "__main__":
    sample_batch = [
        {"store_id": "CL-001", "sku_id": "SKU-100", "history": [12.0, 14.0, 13.0], "horizon_days": 7},
        {"store_id": "CL-002", "sku_id": "SKU-200", "history": [20.0, 22.0, 19.0], "horizon_days": 7},
    ]
    print("Batch generado:", json.dumps(process_batch_records(sample_batch), indent=2))
