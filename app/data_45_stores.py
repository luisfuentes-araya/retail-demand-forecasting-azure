from __future__ import annotations

import hashlib
from typing import Any


def get_45_supermarkets() -> list[dict[str, Any]]:
    stores: list[dict[str, Any]] = []
    skus = ["SKU-100", "SKU-205", "SKU-310", "SKU-420", "SKU-550"]
    regions = ["RM Norte", "RM Centro", "RM Sur", "Valparaíso", "Biobío"]

    for i in range(1, 46):
        store_id = f"STORE-{i:03d}"
        sku_id = skus[(i - 1) % len(skus)]
        region = regions[(i - 1) % len(regions)]
        digest = hashlib.md5(f"{store_id}:{sku_id}".encode("utf-8")).digest()
        base = 25.0 + (digest[0] % 65) + (i * 0.6)
        history = [
            round(base * (0.90 + ((digest[(d + 1) % len(digest)] % 21) / 100.0)), 2)
            for d in range(7)
        ]
        stores.append(
            {
                "store_id": store_id,
                "store_name": f"Supermercado Retail #{i:02d}",
                "region": region,
                "sku_id": sku_id,
                "history": history,
                "horizon_days": 7,
            }
        )
    return stores
