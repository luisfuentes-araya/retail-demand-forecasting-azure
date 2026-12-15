import json
import os
import pika

from app.forecaster import compute_forecast


def process_batch_records(records: list[dict]) -> list[dict]:
    """Processes a batch of store/SKU demand records."""
    outputs = []
    for item in records:
        forecast = compute_forecast(
            history=item.get("history", []),
            horizon_days=int(item.get("horizon_days", 7)),
            use_lightgbm=bool(item.get("use_lightgbm", True)),
            current_stock=item.get("current_stock"),
        )
        forecast["store_id"] = item.get("store_id")
        forecast["sku_id"] = item.get("sku_id")
        outputs.append(forecast)
    return outputs


def consume_once(max_messages: int = 10) -> int:
    host = os.getenv("RABBITMQ_HOST", "localhost")
    port = int(os.getenv("RABBITMQ_PORT", "5672"))
    user = os.getenv("RABBITMQ_USER", "guest")
    password = os.getenv("RABBITMQ_PASS", "guest")
    queue_name = os.getenv("RABBITMQ_QUEUE", "demand_forecasts")

    creds = pika.PlainCredentials(user, password)
    params = pika.ConnectionParameters(host=host, port=port, credentials=creds)
    conn = pika.BlockingConnection(params)
    ch = conn.channel()
    ch.queue_declare(queue=queue_name, durable=True)

    processed = 0
    while processed < max_messages:
        method_frame, _, body = ch.basic_get(queue=queue_name, auto_ack=False)
        if method_frame is None:
            break
        payload = json.loads(body.decode("utf-8"))
        _ = compute_forecast(
            history=payload.get("history", [payload.get("daily_forecast", 10.0)]),
            horizon_days=int(payload.get("horizon_days", 7)),
            use_lightgbm=bool(payload.get("use_lightgbm", True)),
            current_stock=payload.get("current_stock"),
        )
        ch.basic_ack(delivery_tag=method_frame.delivery_tag)
        processed += 1

    conn.close()
    return processed
