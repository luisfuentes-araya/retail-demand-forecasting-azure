from __future__ import annotations

import hashlib
from typing import Any

PRODUCT_CATALOG: list[dict[str, Any]] = [
    {"sku_id": "SKU-100", "product_name": "Leche Entera 1L", "category": "Lácteos", "base_stock": 45},
    {"sku_id": "SKU-205", "product_name": "Arroz Grado 1 1kg", "category": "Abarrotes", "base_stock": 80},
    {"sku_id": "SKU-310", "product_name": "Aceite Vegetal 900ml", "category": "Abarrotes", "base_stock": 55},
    {"sku_id": "SKU-420", "product_name": "Pan Molde Blanco 600g", "category": "Panadería", "base_stock": 35},
    {"sku_id": "SKU-550", "product_name": "Detergente Líquido 1.8L", "category": "Hogar", "base_stock": 40},
    {"sku_id": "SKU-610", "product_name": "Yogurt Natural Pack 4", "category": "Lácteos", "base_stock": 50},
    {"sku_id": "SKU-720", "product_name": "Fideos Espagueti 400g", "category": "Abarrotes", "base_stock": 90},
    {"sku_id": "SKU-830", "product_name": "Café Molido 250g", "category": "Despensa", "base_stock": 30},
]


def get_product_by_sku(sku_id: str) -> dict[str, Any]:
    for item in PRODUCT_CATALOG:
        if item["sku_id"] == sku_id:
            return item
    return {"sku_id": sku_id, "product_name": f"Producto {sku_id}", "category": "General", "base_stock": 40}


def get_45_supermarkets() -> list[dict[str, Any]]:
    stores: list[dict[str, Any]] = []
    regions = ["RM Norte", "RM Centro", "RM Sur", "Valparaíso", "Biobío"]

    for i in range(1, 46):
        store_id = f"STORE-{i:03d}"
        prod = PRODUCT_CATALOG[(i - 1) % len(PRODUCT_CATALOG)]
        region = regions[(i - 1) % len(regions)]
        digest = hashlib.md5(f"{store_id}:{prod['sku_id']}".encode("utf-8")).digest()
        base = 25.0 + (digest[0] % 65) + (i * 0.6)
        history = [
            round(base * (0.90 + ((digest[(d + 1) % len(digest)] % 21) / 100.0)), 2)
            for d in range(7)
        ]
        current_stock = max(5, int(prod["base_stock"] + ((digest[3] % 25) - 10)))
        stores.append(
            {
                "store_id": store_id,
                "store_name": f"Supermercado Retail #{i:02d}",
                "region": region,
                "sku_id": prod["sku_id"],
                "product_name": prod["product_name"],
                "category": prod["category"],
                "current_stock": current_stock,
                "history": history,
                "horizon_days": 7,
            }
        )
    return stores


def get_bulk_inventory_records(max_stores: int = 45, products_per_store: int = 8) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    regions = ["RM Norte", "RM Centro", "RM Sur", "Valparaíso", "Biobío"]
    selected_stores = range(1, min(45, max(1, max_stores)) + 1)
    selected_products = PRODUCT_CATALOG[: min(len(PRODUCT_CATALOG), max(1, products_per_store))]

    for i in selected_stores:
        store_id = f"STORE-{i:03d}"
        store_name = f"Supermercado Retail #{i:02d}"
        region = regions[(i - 1) % len(regions)]
        for p_idx, prod in enumerate(selected_products):
            digest = hashlib.md5(f"{store_id}:{prod['sku_id']}:{p_idx}".encode("utf-8")).digest()
            base = 18.0 + (digest[0] % 55) + (i * 0.4)
            history = [
                round(base * (0.88 + ((digest[(d + 1) % len(digest)] % 24) / 100.0)), 2)
                for d in range(7)
            ]
            # Forzamos algunos casos con bajo stock para probar alertas de reposición urgente
            if (i + p_idx) % 4 == 0:
                current_stock = max(2, int(round(sum(history) / len(history) * 1.2)))
            else:
                current_stock = int(round(sum(history) / len(history) * 9.5))
            records.append(
                {
                    "store_id": store_id,
                    "store_name": store_name,
                    "region": region,
                    "sku_id": prod["sku_id"],
                    "product_name": prod["product_name"],
                    "category": prod["category"],
                    "current_stock": current_stock,
                    "history": history,
                    "horizon_days": 7,
                }
            )
    return records
