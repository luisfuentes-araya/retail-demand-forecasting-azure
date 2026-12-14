from locust import HttpUser, task, between


class ForecastingUser(HttpUser):
    wait_time = between(1, 2)

    @task(1)
    def health_check(self):
        self.client.get("/health")

    @task(3)
    def predict_demand(self):
        self.client.post(
            "/predict",
            json={
                "store_id": "CL-001",
                "sku_id": "SKU-100",
                "history": [12.0, 15.0, 11.0, 14.0],
                "horizon_days": 7,
            },
        )
