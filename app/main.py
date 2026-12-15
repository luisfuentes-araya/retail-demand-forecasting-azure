from __future__ import annotations

import json
import os
from typing import Any

import time
from fastapi import FastAPI, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.data_45_stores import (
    PRODUCT_CATALOG,
    get_45_supermarkets,
    get_bulk_inventory_records,
    get_product_by_sku,
)
from app.azure_tables_store import list_persisted_forecasts, persist_forecast_record
from app.forecaster import MODEL_METRICS, compute_forecast


HTTP_REQUESTS_TOTAL = Counter(
    "retailia_http_requests_total",
    "Total HTTP requests received by retailia-api",
    ["method", "path", "status"],
)
HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "retailia_http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["method", "path"],
)
FORECAST_PREDICTIONS_TOTAL = Counter(
    "retailia_forecast_predictions_total",
    "Total forecast predictions generated",
    ["model_mode", "status_label"],
)

app = FastAPI(title="Retail Demand Forecasting API (Azure)")

RABBITMQ_HOST = os.getenv("RABBITMQ_HOST", "127.0.0.1")
RABBITMQ_PORT = int(os.getenv("RABBITMQ_PORT", "5672"))
RABBITMQ_USER = os.getenv("RABBITMQ_USER", "guest")
RABBITMQ_PASS = os.getenv("RABBITMQ_PASS", "guest")
RABBITMQ_QUEUE = os.getenv("RABBITMQ_QUEUE", "demand_forecasts")
PREDICTIONS_TABLE = os.getenv("AZURE_PREDICTIONS_TABLE", "retailpredictionsprod")
STORAGE_ACCOUNT = os.getenv("AZURE_STORAGE_ACCOUNT", "retailiast085657")


class PredictRequest(BaseModel):
    store_id: str = Field(default="STORE-001")
    sku_id: str = Field(default="SKU-100")
    product_name: str | None = Field(default=None)
    current_stock: float | None = Field(default=None, ge=0)
    history: list[float] = Field(default_factory=lambda: [12.0, 15.0, 11.0, 14.0, 16.0])
    horizon_days: int = Field(default=7, ge=1, le=90)
    use_lightgbm: bool = Field(default=True)


class BatchEstimateRequest(BaseModel):
    max_stores: int = Field(default=45, ge=1, le=45)
    products_per_store: int = Field(default=8, ge=1, le=8)
    horizon_days: int = Field(default=7, ge=1, le=90)
    use_lightgbm: bool = Field(default=True)
    publish_to_queue: bool = Field(default=False)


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



@app.middleware("http")
async def metrics_middleware(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    elapsed = time.perf_counter() - start
    path = request.url.path
    if path != "/metrics":
        HTTP_REQUESTS_TOTAL.labels(request.method, path, str(response.status_code)).inc()
        HTTP_REQUEST_DURATION_SECONDS.labels(request.method, path).observe(elapsed)
    return response


@app.get("/metrics")
def metrics():
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "rabbitmq_host": RABBITMQ_HOST,
        "predictions_table": PREDICTIONS_TABLE,
        "model_metrics": MODEL_METRICS,
    }


@app.get("/products")
def list_products() -> dict[str, Any]:
    return {"count": len(PRODUCT_CATALOG), "products": PRODUCT_CATALOG}


@app.get("/storage/predictions")
def storage_predictions(limit: int = 20):
    rows = list_persisted_forecasts(limit=limit)
    return {"table": "retailpredictionsprod", "account": "retailiast085657", "count": len(rows), "items": rows}


@app.get("/stores")
def list_stores() -> dict[str, Any]:
    items = []
    for s in get_45_supermarkets():
        res = compute_forecast(
            s["history"],
            s["horizon_days"],
            use_lightgbm=True,
            current_stock=s["current_stock"],
        )
        items.append(
            {
                **s,
                "daily_forecast": res["daily_forecast"],
                "total_forecast": res["total_forecast"],
                "model_mode": res["model_mode"],
                "xai": res["xai"],
                "stock_analysis": res["stock_analysis"],
            }
        )
    return {
        "count": len(items),
        "metrics": MODEL_METRICS,
        "stores": items,
    }


@app.post("/predict")
def predict(req: PredictRequest) -> dict[str, Any]:
    prod_info = get_product_by_sku(req.sku_id)
    product_name = req.product_name or prod_info["product_name"]
    res = compute_forecast(
        req.history,
        req.horizon_days,
        use_lightgbm=req.use_lightgbm,
        current_stock=req.current_stock,
    )
    message = {
        "store_id": req.store_id,
        "sku_id": req.sku_id,
        "product_name": product_name,
        "history": req.history,
        "horizon_days": req.horizon_days,
        "forecast": {
            "store_id": req.store_id,
            "sku_id": req.sku_id,
            "product_name": product_name,
            "horizon_days": req.horizon_days,
            "daily_forecast": res["daily_forecast"],
            "total_forecast": res["total_forecast"],
            "model_mode": res["model_mode"],
            "predictions_table": PREDICTIONS_TABLE,
            "storage_account": STORAGE_ACCOUNT,
        },
        "stock_analysis": res["stock_analysis"],
        "xai": res["xai"],
        "metrics": res["metrics"],
    }
    queued = _publish_to_rabbitmq(message)
    return {
        "queued_in_rabbitmq": queued,
        "forecast": message["forecast"],
        "stock_analysis": res["stock_analysis"],
        "xai": res["xai"],
        "metrics": res["metrics"],
    }


@app.post("/batch/estimate")
def batch_estimate(req: BatchEstimateRequest) -> dict[str, Any]:
    records = get_bulk_inventory_records(
        max_stores=req.max_stores,
        products_per_store=req.products_per_store,
    )
    results = []
    urgent_count = 0
    queued_count = 0

    for rec in records:
        fc = compute_forecast(
            rec["history"],
            horizon_days=req.horizon_days,
            use_lightgbm=req.use_lightgbm,
            current_stock=rec["current_stock"],
        )
        stock_info = fc["stock_analysis"] or {}
        if stock_info.get("urgent_restock"):
            urgent_count += 1
        row = {
            "store_id": rec["store_id"],
            "store_name": rec["store_name"],
            "region": rec["region"],
            "sku_id": rec["sku_id"],
            "product_name": rec["product_name"],
            "daily_forecast": fc["daily_forecast"],
            "total_forecast": fc["total_forecast"],
            "current_stock": rec["current_stock"],
            "status_label": stock_info.get("status_label", "STOCK OK"),
            "recommended_restock_qty": stock_info.get("recommended_restock_qty", 0.0),
            "model_mode": fc["model_mode"],
        }
        results.append(row)
        if req.publish_to_queue and _publish_to_rabbitmq(row):
            queued_count += 1

    return {
        "total_items_estimated": len(results),
        "urgent_restock_count": urgent_count,
        "ok_stock_count": len(results) - urgent_count,
        "queued_in_rabbitmq": queued_count,
        "predictions_table": PREDICTIONS_TABLE,
        "metrics": MODEL_METRICS,
        "sample_items": results[:60],
    }


@app.get("/dashboard", response_class=HTMLResponse)
def dashboard() -> str:
    stores_data = get_45_supermarkets()
    store_options = "\n".join(
        f'<option value="{s["store_id"]}" data-stock="{s["current_stock"]}" data-history="{",".join(str(x) for x in s["history"])}">{s["store_id"]} — {s["store_name"]} ({s["region"]})</option>'
        for s in stores_data
    )
    product_options = "\n".join(
        f'<option value="{p["sku_id"]}" data-name="{p["product_name"]}" data-stock="{p["base_stock"]}">{p["product_name"]} ({p["sku_id"]})</option>'
        for p in PRODUCT_CATALOG
    )

    rows_html = []
    for s in stores_data:
        res = compute_forecast(
            s["history"],
            s["horizon_days"],
            use_lightgbm=True,
            current_stock=s["current_stock"],
        )
        xai = res["xai"]
        st = res["stock_analysis"] or {}
        badge_color = "#ef4444" if st.get("urgent_restock") else "#16a34a"
        rows_html.append(
            f"<tr>"
            f"<td>{s['store_id']}</td>"
            f"<td>{s['store_name']}</td>"
            f"<td>{s['product_name']} ({s['sku_id']})</td>"
            f"<td>{st.get('current_stock')}</td>"
            f"<td>{res['daily_forecast']}</td>"
            f"<td>{res['total_forecast']}</td>"
            f"<td><span style='background:{badge_color};color:#fff;padding:2px 8px;border-radius:4px;font-weight:bold'>{st.get('status_label')}</span></td>"
            f"<td>{res['model_mode']}</td>"
            f"<td>Hist: {xai['historical_mean_weight']} | Tend: {xai['recent_trend_weight']} ({xai['recent_trend_direction']})</td>"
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
    .cards {{ display: flex; gap: 14px; flex-wrap: wrap; margin-bottom: 20px; }}
    .card {{ background: #1e293b; padding: 14px 18px; border-radius: 8px; min-width: 170px; }}
    .val {{ font-size: 20px; font-weight: bold; color: #38bdf8; }}
    .panel {{ background: #1e293b; padding: 18px; border-radius: 8px; margin-bottom: 22px; }}
    .controls {{ display: flex; gap: 12px; flex-wrap: wrap; align-items: end; margin-top: 10px; }}
    label {{ display: block; font-size: 12px; color: #94a3b8; margin-bottom: 4px; }}
    select, input {{ padding: 8px; border-radius: 6px; border: 1px solid #475569; background: #0f172a; color: #f8fafc; }}
    button {{ padding: 9px 14px; border-radius: 6px; border: none; cursor: pointer; font-weight: bold; }}
    .btn-primary {{ background: #0284c7; color: #fff; }}
    .btn-warn {{ background: #dc2626; color: #fff; }}
    .btn-batch {{ background: #0d9488; color: #fff; }}
    #resultBox {{ margin-top: 14px; padding: 12px; border-radius: 6px; background: #0f172a; border: 1px solid #334155; }}
    table {{ width: 100%; border-collapse: collapse; background: #1e293b; font-size: 13px; }}
    th, td {{ border: 1px solid #334155; padding: 8px; text-align: left; }}
    th {{ background: #0284c7; color: #fff; }}
  </style>
</head>
<body>
  <h1>Predicción de Demanda y Reposición Retail — Azure</h1>
  <div class="cards">
    <div class="card"><div>Modelo</div><div class="val">{MODEL_METRICS['model_name']}</div></div>
    <div class="card"><div>R² Referencia</div><div class="val">{MODEL_METRICS['r2']}</div></div>
    <div class="card"><div>WAPE Referencia</div><div class="val">{MODEL_METRICS['wape']}%</div></div>
    <div class="card"><div>Supermercados</div><div class="val">45</div></div>
    <div class="card"><div>Productos Catálogo</div><div class="val">{len(PRODUCT_CATALOG)}</div></div>
  </div>

  <div class="panel">
    <h3>Simulador de Stock e Inferencia en Vivo (LightGBM + XAI)</h3>
    <div class="controls">
      <div>
        <label>Supermercado</label>
        <select id="storeSelect">{store_options}</select>
      </div>
      <div>
        <label>Producto</label>
        <select id="productSelect">{product_options}</select>
      </div>
      <div>
        <label>Stock Actual (unidades)</label>
        <input type="number" id="stockInput" value="15" min="0" step="1" style="width:110px" />
      </div>
      <div>
        <label>Horizonte (días)</label>
        <input type="number" id="horizonInput" value="7" min="1" max="90" style="width:90px" />
      </div>
      <button class="btn-warn" onclick="lowStockPredict()">Poco Stock y Predecir</button>
      <button class="btn-primary" onclick="runPredict()">Lanzar Inferencia</button>
      <button class="btn-batch" onclick="runBatch()">Estimación Batch (Catálogo)</button>
    </div>
    <div id="resultBox">Selecciona un supermercado y un producto, o pulsa <b>Poco Stock y Predecir</b> para evaluar si requiere <b>REPONER URGENTE</b>.</div>
  </div>

  <table>
    <thead>
      <tr>
        <th>Store ID</th><th>Supermercado</th><th>Producto</th><th>Stock</th>
        <th>Pronóstico/día</th><th>Total (7d)</th><th>Estado Stock</th><th>Modo Modelo</th><th>Explicabilidad (XAI)</th>
      </tr>
    </thead>
    <tbody>
      {table_rows}
    </tbody>
  </table>

  <script>
    function getHistoryFromStore() {{
      const sel = document.getElementById("storeSelect");
      const raw = sel.options[sel.selectedIndex].dataset.history || "15,18,16,20,19";
      return raw.split(",").map(Number);
    }}

    async function runPredict() {{
      const storeSel = document.getElementById("storeSelect");
      const prodSel = document.getElementById("productSelect");
      const stock = Number(document.getElementById("stockInput").value);
      const horizon = Number(document.getElementById("horizonInput").value || 7);
      const body = {{
        store_id: storeSel.value,
        sku_id: prodSel.value,
        product_name: prodSel.options[prodSel.selectedIndex].dataset.name,
        current_stock: stock,
        history: getHistoryFromStore(),
        horizon_days: horizon,
        use_lightgbm: true
      }};
      const r = await fetch("/predict", {{
        method: "POST",
        headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify(body)
      }});
      const d = await r.json();
      const st = d.stock_analysis || {{}};
      const color = st.urgent_restock ? "#f87171" : "#4ade80";
      document.getElementById("resultBox").innerHTML =
        `<div><b>Producto:</b> ${{d.forecast.product_name}} (${{d.forecast.sku_id}}) en <b>${{d.forecast.store_id}}</b></div>` +
        `<div><b>Pronóstico diario:</b> ${{d.forecast.daily_forecast}} | <b>Demanda horizonte (${{d.forecast.horizon_days}}d):</b> ${{d.forecast.total_forecast}} | <b>Modo:</b> ${{d.forecast.model_mode}}</div>` +
        `<div><b>Estado:</b> <span style="color:${{color}};font-weight:bold">${{st.status_label || "N/A"}}</span> (Stock: ${{st.current_stock}}, Sugerido reponer: ${{st.recommended_restock_qty}})</div>` +
        `<div><b>XAI:</b> Promedio histórico=${{d.xai.historical_mean_weight}}, Tendencia=${{d.xai.recent_trend_weight}} (${{d.xai.recent_trend_direction}}), Horizonte=${{d.xai.horizon_factor_weight}}</div>`;
    }}

    async function lowStockPredict() {{
      document.getElementById("stockInput").value = 5;
      await runPredict();
    }}

    async function runBatch() {{
      const horizon = Number(document.getElementById("horizonInput").value || 7);
      const r = await fetch("/batch/estimate", {{
        method: "POST",
        headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify({{ max_stores: 45, products_per_store: 8, horizon_days: horizon, use_lightgbm: true }})
      }});
      const d = await r.json();
      document.getElementById("resultBox").innerHTML =
        `<div><b>Batch completado:</b> ${{d.total_items_estimated}} estimaciones (${{d.urgent_restock_count}} <b>REPONER URGENTE</b>, ${{d.ok_stock_count}} <b>STOCK OK</b>) en tabla <code>${{d.predictions_table}}</code>.</div>`;
    }}
  </script>
</body>
</html>"""
