from __future__ import annotations

import json
import os
from typing import Any

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.data_45_stores import get_45_supermarkets
from app.forecaster import MODEL_METRICS, compute_forecast

app = FastAPI(title="Retail Demand Forecasting API (Azure)")

RABBITMQ_HOST = os.getenv("RABBITMQ_HOST", "127.0.0.1")
RABBITMQ_PORT = int(os.getenv("RABBITMQ_PORT", "5672"))
RABBITMQ_USER = os.getenv("RABBITMQ_USER", "guest")
RABBITMQ_PASS = os.getenv("RABBITMQ_PASS", "guest")
RABBITMQ_QUEUE = os.getenv("RABBITMQ_QUEUE", "demand_forecasts")
PREDICTIONS_TABLE = os.getenv("AZURE_PREDICTIONS_TABLE", "retailpredictionsprod")
STORAGE_ACCOUNT = os.getenv("AZURE_STORAGE_ACCOUNT", "retailiast085657")


class PredictRequest(BaseModel):
    store_id: str = Field(default="CL-001")
    sku_id: str = Field(default="SKU-100")
    history: list[float] = Field(default_factory=lambda: [12.0, 15.0, 14.0, 16.0])
    horizon_days: int = Field(default=7, ge=1, le=90)
    use_lightgbm: bool = Field(default=True)


def _publish_to_rabbitmq(payload: dict[str, Any]) -> bool:
    try:
        import pika  # type: ignore

        credentials = pika.PlainCredentials(RABBITMQ_USER, RABBITMQ_PASS)
        params = pika.ConnectionParameters(
            host=RABBITMQ_HOST,
            port=RABBITMQ_PORT,
            credentials=credentials,
            connection_attempts=1,
            retry_delay=0.2,
            socket_timeout=1.5,
        )
        conn = pika.BlockingConnection(params)
        channel = conn.channel()
        channel.queue_declare(queue=RABBITMQ_QUEUE, durable=True)
        channel.basic_publish(
            exchange="",
            routing_key=RABBITMQ_QUEUE,
            body=json.dumps(payload).encode("utf-8"),
            properties=pika.BasicProperties(delivery_mode=2),
        )
        conn.close()
        return True
    except Exception:
        return False


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "rabbitmq_host": RABBITMQ_HOST,
        "predictions_table": PREDICTIONS_TABLE,
        "model_metrics": MODEL_METRICS,
    }


@app.get("/stores")
def list_stores() -> dict[str, Any]:
    items = []
    for s in get_45_supermarkets():
        res = compute_forecast(s["history"], s["horizon_days"], use_lightgbm=True)
        items.append(
            {
                **s,
                "daily_forecast": res["daily_forecast"],
                "total_forecast": res["total_forecast"],
                "model_mode": res["model_mode"],
                "xai": res["xai"],
            }
        )
    return {
        "count": len(items),
        "metrics": MODEL_METRICS,
        "stores": items,
    }


@app.post("/predict")
def predict(req: PredictRequest) -> dict[str, Any]:
    res = compute_forecast(req.history, req.horizon_days, use_lightgbm=req.use_lightgbm)
    message = {
        "store_id": req.store_id,
        "sku_id": req.sku_id,
        "history": req.history,
        "horizon_days": req.horizon_days,
        "forecast": {
            "store_id": req.store_id,
            "sku_id": req.sku_id,
            "horizon_days": req.horizon_days,
            "daily_forecast": res["daily_forecast"],
            "total_forecast": res["total_forecast"],
            "model_mode": res["model_mode"],
            "predictions_table": PREDICTIONS_TABLE,
            "storage_account": STORAGE_ACCOUNT,
        },
        "xai": res["xai"],
        "metrics": res["metrics"],
    }
    queued = _publish_to_rabbitmq(message)
    return {
        "queued_in_rabbitmq": queued,
        "forecast": message["forecast"],
        "xai": res["xai"],
        "metrics": res["metrics"],
    }


@app.get("/dashboard", response_class=HTMLResponse)
def dashboard() -> str:
    rows_html = []
    for s in get_45_supermarkets():
        res = compute_forecast(s["history"], s["horizon_days"], use_lightgbm=True)
        xai = res["xai"]
        rows_html.append(
            f"<tr>"
            f"<td>{s['store_id']}</td>"
            f"<td>{s['store_name']}</td>"
            f"<td>{s['region']}</td>"
            f"<td>{s['sku_id']}</td>"
            f"<td>{res['daily_forecast']}</td>"
            f"<td>{res['total_forecast']}</td>"
            f"<td>{res['model_mode']}</td>"
            f"<td>Hist: {xai['historical_mean_weight']} | Tend: {xai['recent_trend_weight']} | Hor: {xai['horizon_factor_weight']} ({xai['recent_trend_direction']})</td>"
            f"</tr>"
        )
    table_rows = "\n".join(rows_html)
    return f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="utf-8" />
  <title>Retail Demand Forecasting - Azure Dashboard</title>
  <style>
    body {{ font-family: Arial, sans-serif; margin: 24px; background: #0f172a; color: #e2e8f0; }}
    .cards {{ display: flex; gap: 16px; flex-wrap: wrap; margin-bottom: 20px; }}
    .card {{ background: #1e293b; padding: 14px 18px; border-radius: 8px; min-width: 180px; }}
    .val {{ font-size: 22px; font-weight: bold; color: #38bdf8; }}
    table {{ width: 100%; border-collapse: collapse; background: #1e293b; font-size: 13px; }}
    th, td {{ border: 1px solid #334155; padding: 8px; text-align: left; }}
    th {{ background: #0284c7; color: #fff; }}
  </style>
</head>
<body>
  <h1>Predicción de Demanda Retail — Azure (45 Supermercados + XAI)</h1>
  <div class="cards">
    <div class="card"><div>Modelo Referencia</div><div class="val">{MODEL_METRICS['model_name']}</div></div>
    <div class="card"><div>R² Referencia</div><div class="val">{MODEL_METRICS['r2']}</div></div>
    <div class="card"><div>WAPE Referencia</div><div class="val">{MODEL_METRICS['wape']}%</div></div>
    <div class="card"><div>Supermercados</div><div class="val">45</div></div>
  </div>
  <table>
    <thead>
      <tr>
        <th>Store ID</th><th>Supermercado</th><th>Región</th><th>SKU</th>
        <th>Pronóstico/día</th><th>Total (7d)</th><th>Modo</th><th>Explicabilidad (XAI)</th>
      </tr>
    </thead>
    <tbody>
      {table_rows}
    </tbody>
  </table>
</body>
</html>"""
