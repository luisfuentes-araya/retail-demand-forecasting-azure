from app.worker import process_batch_records


def test_process_batch_records():
    batch = [
        {"store_id": "CL-001", "sku_id": "SKU-100", "history": [10.0, 20.0], "horizon_days": 7},
        {"store_id": "CL-002", "sku_id": "SKU-201", "history": [5.0, 5.0, 5.0], "horizon_days": 3},
    ]
    results = process_batch_records(batch)
    assert len(results) == 2
    assert results[0]["daily_forecast"] == 15.0
    assert results[0]["total_forecast"] == 105.0
    assert results[1]["total_forecast"] == 15.0
