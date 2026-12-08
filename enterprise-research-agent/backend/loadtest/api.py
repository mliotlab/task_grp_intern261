"""API read workload: locust -f loadtest/api.py --host http://localhost:8000."""

from locust import task
from locust.exception import StopUser

from loadtest.common import AuthenticatedUser


class ApiLoad(AuthenticatedUser):
    @task
    def workload(self):
        for path in ("/v1/auth/me", "/v1/collections", "/v1/research"):
            data = self.request_json("GET", path)
            valid = isinstance(data, dict) and (
                bool(data.get("id") and data.get("email"))
                if path.endswith("/me")
                else isinstance(data.get("items"), list) and isinstance(data.get("total"), int)
            )
            if not valid:
                self.record("CHECK", "API response contract", 0, ValueError("Invalid payload"))
                raise StopUser()
