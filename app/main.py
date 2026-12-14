import json
import os
from typing import List
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from app.forecaster import predict_demand

app = FastAPI(title="Retail Demand Forecasting API", version="0.2.0")


class ForecastRequest(BaseModel):
    store_id: str = Field(..., min_length=1)
    sku_id: str = Field(..., min_length=1)
    history: List[float] = Field(..., min_length=1)
    horizon_days: int = Field(default=7, ge=1, le=90)


def publish_forecast_event(payload: dict) -> bool:
    host = os.getenv("RABBITMQ_HOST", "localhost")
    port = int(os.getenv("RABBITMQ_PORT", "5672"))
    user = os.getenv("RABBITMQ_USER", "guest")
    password = os.getenv("RABBITMQ_PASS", "guest")
    queue_name = os.getenv("RABBITMQ_QUEUE", "demand_forecasts")

    try:
        import pika

        credentials = pika.PlainCredentials(user, password)
        params = pika.ConnectionParameters(host=host, port=port, credentials=credentials, connection_attempts=3, retry_delay=1)
        connection = pika.BlockingConnection(params)
        channel = connection.channel()
        channel.queue_declare(queue=queue_name, durable=True)
        channel.basic_publish(
            exchange="",
            routing_key=queue_name,
            body=json.dumps(payload),
            properties=pika.BasicProperties(delivery_mode=2),
        )
        connection.close()
        return True
    except Exception:
        return False


@app.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "rabbitmq_host": os.getenv("RABBITMQ_HOST", "localhost"),
        "predictions_table": os.getenv("AZURE_PREDICTIONS_TABLE", "retailpredictionsprod"),
    }


@app.post("/predict")
def create_prediction(req: ForecastRequest) -> dict:
    try:
        result = predict_demand(
            store_id=req.store_id,
            sku_id=req.sku_id,
            history=req.history,
            horizon_days=req.horizon_days,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    queued = publish_forecast_event(result)
    return {
        "queued_in_rabbitmq": queued,
        "forecast": result,
    }
