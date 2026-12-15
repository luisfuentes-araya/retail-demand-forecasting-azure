from fastapi.testclient import TestClient

from app.forecaster import MODEL_METRICS, compute_forecast
from app.main import app

client = TestClient(app)


def test_health_and_products():
    r_health = client.get("/health")
    assert r_health.status_code == 200
    assert r_health.json()["model_metrics"]["r2"] == 0.9564

    r_prod = client.get("/products")
    assert r_prod.status_code == 200
    assert r_prod.json()["count"] >= 5


def test_stores_45_and_dashboard():
    r_stores = client.get("/stores")
    assert r_stores.status_code == 200
    data = r_stores.json()
    assert data["count"] == 45
    assert "product_name" in data["stores"][0]
    assert "stock_analysis" in data["stores"][0]

    r_dash = client.get("/dashboard")
    assert r_dash.status_code == 200
    assert "REPONER URGENTE" in r_dash.text or "STOCK OK" in r_dash.text


def test_predict_urgent_restock_and_batch():
    r_pred = client.post(
        "/predict",
        json={
            "store_id": "STORE-001",
            "sku_id": "SKU-100",
            "current_stock": 2.0,
            "history": [40.0, 45.0, 42.0, 48.0, 50.0],
            "horizon_days": 7,
            "use_lightgbm": True,
        },
    )
    assert r_pred.status_code == 200
    p_data = r_pred.json()
    assert p_data["stock_analysis"]["urgent_restock"] is True
    assert p_data["stock_analysis"]["status_label"] == "REPONER URGENTE"
    assert MODEL_METRICS["wape"] == 6.43

    r_batch = client.post(
        "/batch/estimate",
        json={"max_stores": 5, "products_per_store": 3, "horizon_days": 7, "use_lightgbm": True},
    )
    assert r_batch.status_code == 200
    assert r_batch.json()["total_items_estimated"] == 15


def test_compute_forecast_fallback():
    res = compute_forecast([10.0, 20.0], horizon_days=3, use_lightgbm=False)
    assert res["model_mode"] == "baseline-moving-avg"
    assert res["total_forecast"] == 45.0
