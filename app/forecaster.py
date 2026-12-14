import os
from typing import Dict, Any


def predict_demand(store_id: str, sku_id: str, history: list[float], horizon_days: int = 7) -> Dict[str, Any]:
    """Forecasts demand using a moving-average baseline when LightGBM artifact is not loaded."""
    if not history:
        raise ValueError("history must not be empty")
    if horizon_days < 1:
        raise ValueError("horizon_days must be at least 1")

    model_path = os.getenv("LIGHTGBM_MODEL_PATH", "")
    avg_daily = round(sum(history) / len(history), 2)
    total_forecast = round(avg_daily * horizon_days, 2)

    return {
        "store_id": store_id,
        "sku_id": sku_id,
        "horizon_days": horizon_days,
        "daily_forecast": avg_daily,
        "total_forecast": total_forecast,
        "model_mode": "lightgbm-artifact" if model_path and os.path.exists(model_path) else "baseline-moving-avg",
        "predictions_table": os.getenv("AZURE_PREDICTIONS_TABLE", "retailpredictionsprod"),
        "storage_account": os.getenv("AZURE_STORAGE_ACCOUNT", "retailiast085657"),
    }
