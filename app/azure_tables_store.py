import hashlib
import json
import os
import subprocess
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from azure.data.tables import TableClient, UpdateMode


def _get_connection_string() -> Optional[str]:
    conn = os.getenv("AZURE_STORAGE_CONNECTION_STRING")
    if conn:
        return conn

    account = os.getenv("AZURE_STORAGE_ACCOUNT", "retailiast085657")
    rg = os.getenv("AZURE_RESOURCE_GROUP", "retailia-rg")

    try:
        out = subprocess.check_output(
            [
                "az",
                "storage",
                "account",
                "show-connection-string",
                "--name",
                account,
                "--resource-group",
                rg,
                "--query",
                "connectionString",
                "-o",
                "tsv",
            ],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=8,
        ).strip()
        if out:
            os.environ["AZURE_STORAGE_CONNECTION_STRING"] = out
            return out
    except Exception:
        return None
    return None


def get_table_client() -> Optional[TableClient]:
    table_name = os.getenv("AZURE_PREDICTIONS_TABLE", "retailpredictionsprod")
    conn = _get_connection_string()
    if not conn:
        return None
    try:
        client = TableClient.from_connection_string(conn_str=conn, table_name=table_name)
        client.create_table()
        return client
    except Exception:
        try:
            return TableClient.from_connection_string(conn_str=conn, table_name=table_name)
        except Exception:
            return None


def persist_forecast_record(record: Dict[str, Any]) -> Dict[str, Any]:
    client = get_table_client()
    store_id = str(record.get("store_id", "STORE-000"))
    sku_id = str(record.get("sku_id", "SKU-000"))
    row_key = hashlib.md5(f"{store_id}:{sku_id}".encode("utf-8")).hexdigest()

    if client is None:
        return {"persisted": False, "backend": "memory-fallback", "row_key": row_key}

    entity = {
        "PartitionKey": store_id,
        "RowKey": row_key,
        "store_id": store_id,
        "store_name": str(record.get("store_name", store_id)),
        "region": str(record.get("region", "")),
        "sku_id": sku_id,
        "product_name": str(record.get("product_name", sku_id)),
        "model_mode": str(record.get("model_mode", "")),
        "daily_forecast": float(record.get("daily_forecast", 0.0)),
        "total_forecast": float(record.get("total_forecast", 0.0)),
        "current_stock": float(record.get("stock_analysis", {}).get("current_stock", 0.0)),
        "status_label": str(record.get("stock_analysis", {}).get("status_label", "")),
        "recommended_restock_qty": float(
            record.get("stock_analysis", {}).get("recommended_restock_qty", 0.0)
        ),
        "xai_json": json.dumps(record.get("xai_contributions", {})),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }

    try:
        client.upsert_entity(entity=entity, mode=UpdateMode.MERGE)
        return {
            "persisted": True,
            "backend": f"azure-table:{os.getenv('AZURE_PREDICTIONS_TABLE', 'retailpredictionsprod')}",
            "row_key": row_key,
        }
    except Exception as exc:
        return {
            "persisted": False,
            "backend": "memory-fallback",
            "row_key": row_key,
            "error": str(exc),
        }


def list_persisted_forecasts(limit: int = 100) -> List[Dict[str, Any]]:
    client = get_table_client()
    if client is None:
        return []
    try:
        rows = list(client.list_entities())
        return rows[:limit]
    except Exception:
        return []
