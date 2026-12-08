"""API read workload: locust -f loadtest/api.py --host http://localhost:8000."""

import time

import gevent
from locust import task
from locust.exception import StopUser

from loadtest.common import AuthenticatedUser


class ApiLoad(AuthenticatedUser):
    def on_start(self):
        self.collections = []
        super().on_start()
        try:
            for i in range(3):
                created = self.request_json(
                    "POST",
                    "/v1/collections",
                    201,
                    "setup/collection",
                    json={"name": f"API load {i}"},
                )
                self.collections.append(created["id"])
            for i in range(50):
                self.request_json(
                    "POST",
                    "/v1/research",
                    202,
                    "setup/job",
                    json={
                        "collection_id": self.collections[i % 3],
                        "question": f"Synthetic API history question {i}",
                    },
                )
            deadline = time.monotonic() + 180
            while True:
                page = self.request_json(
                    "GET", "/v1/research?limit=100", name="setup/await history"
                )
                if (
                    page["total"] >= 50
                    and all(
                        j["status"] in {"succeeded", "failed", "cancelled"} for j in page["items"]
                    )
                    and len(page["items"]) >= 50
                ):
                    break
                if time.monotonic() >= deadline:
                    raise TimeoutError("Seed jobs did not settle before measurement")
                gevent.sleep(0.5)
            dataset = self.environment.__dict__.setdefault(
                "era_dataset",
                {
                    "accounts": 0,
                    "collections": 0,
                    "research_jobs": 0,
                    "jobs_per_account": 50,
                    "collections_per_account": 3,
                    "fixture": "Synthetic history without documents; not report-quality evidence",
                },
            )
            for key, count in (("accounts", 1), ("collections", 3), ("research_jobs", 50)):
                dataset[key] += count
        except Exception as error:
            self.record("SETUP", "seed dataset", 0, error)
            raise StopUser() from None

    @task
    def workload(self):
        for path, query, minimum in (
            ("/v1/auth/me", "", 0),
            ("/v1/collections", "?limit=2&offset=1", 3),
            ("/v1/research", "?limit=20&offset=20", 50),
        ):
            data = self.request_json("GET", path + query, name=f"GET {path}")
            valid = isinstance(data, dict) and (
                bool(data.get("id") and data.get("email"))
                if path.endswith("/me")
                else isinstance(data.get("items"), list)
                and len(data["items"]) == (2 if path.endswith("collections") else 20)
                and isinstance(data.get("total"), int)
                and data["total"] >= minimum
            )
            if not valid:
                self.record("CHECK", "API response contract", 0, ValueError("Invalid payload"))
                raise StopUser()

    def on_stop(self):
        for collection in self.collections:
            self.client.delete(f"/v1/collections/{collection}", name="cleanup/collection")
