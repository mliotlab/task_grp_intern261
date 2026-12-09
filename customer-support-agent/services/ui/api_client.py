"""HTTP client for Chat API and Ticket Service endpoints (FR-08)."""

from __future__ import annotations

import os
from typing import Any

import httpx

DEFAULT_CHAT_API_URL = "http://localhost:8000"


class ApiClientError(RuntimeError):
    """Raised when the backend API cannot be reached or returns an error status."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def resolve_chat_api_url() -> str:
    raw = os.getenv("CHAT_API_URL", DEFAULT_CHAT_API_URL).strip()
    return (raw or DEFAULT_CHAT_API_URL).rstrip("/")


class SupportApiClient:
    """Thin httpx wrapper shared by Chat UI and Admin Ticket UI."""

    def __init__(
        self,
        base_url: str | None = None,
        *,
        timeout: float = 120.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = (base_url or resolve_chat_api_url()).rstrip("/")
        self.timeout = timeout
        self._transport = transport

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            with httpx.Client(
                base_url=self.base_url,
                timeout=self.timeout,
                transport=self._transport,
            ) as client:
                response = client.request(method, path, **kwargs)
                response.raise_for_status()
                return response.json()
        except httpx.HTTPStatusError as exc:
            detail = exc.response.text
            try:
                body = exc.response.json()
                if isinstance(body, dict) and "detail" in body:
                    detail = str(body["detail"])
            except ValueError:
                pass
            raise ApiClientError(
                f"HTTP {exc.response.status_code}: {detail}",
                status_code=exc.response.status_code,
            ) from None
        except httpx.HTTPError as exc:
            raise ApiClientError(f"Cannot reach Chat API ({self.base_url}): {exc}") from None

    def send_chat(self, session_id: str, message: str) -> dict[str, Any]:
        return dict(
            self._request("POST", "/v1/chat", json={"session_id": session_id, "message": message})
        )

    def list_tickets(
        self,
        *,
        status: str | None = None,
        priority: str | None = None,
        is_handoff: bool | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, str] = {}
        if status and status != "all":
            params["status"] = status
        if priority and priority != "all":
            params["priority"] = priority
        if is_handoff is not None:
            params["is_handoff"] = "true" if is_handoff else "false"
        return list(self._request("GET", "/v1/tickets", params=params))

    def update_ticket_status(self, ticket_id: str, status: str) -> dict[str, Any]:
        return dict(self._request("PATCH", f"/v1/tickets/{ticket_id}", json={"status": status}))
