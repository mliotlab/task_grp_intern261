"""Research REST client and offline fake (no backend worker or AI SDK imports)."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any, Protocol
from uuid import NAMESPACE_URL, UUID, uuid5

import httpx
from pydantic import BaseModel, Field, ValidationError

from eval.schemas import HarnessError, Question, Snapshot, Text, fingerprint


class APIError(HarnessError):
    def __init__(self, status: int | None = None):
        self.status = status
        msg = (
            f"Research API request failed (HTTP {status})."
            if status
            else "Research API request interrupted."
        )
        super().__init__(msg)


class SubmissionUnknownError(HarnessError):
    """Raised when POST /v1/research may have committed on the server without returning a job ID."""


class ResearchClient(Protocol):
    def preflight(self, collection_id: str, questions: list[Question]) -> list[dict[str, Any]]: ...
    def submit(self, question: Question, collection_id: str) -> UUID: ...
    def poll(self, job_id: UUID, timeout: float) -> Snapshot: ...


class _Token(BaseModel):
    access_token: Text
    expires_in: int = Field(gt=0)


class _Document(BaseModel):
    id: UUID
    filename: Text
    status: Text


class _Page(BaseModel):
    items: list[_Document]
    total: int = Field(ge=0)


class _Accepted(BaseModel):
    job_id: UUID


class ChunkSource(BaseModel):
    id: UUID
    document_id: UUID
    text: str


class ResearchAPI:
    def __init__(
        self,
        client: httpx.Client,
        email: str,
        password: str,
        clock: Callable[[], float] = time.monotonic,
        request_timeout: float = 15.0,
    ):
        self.client, self.email, self.password = client, email, password
        self.clock, self.request_timeout = clock, request_timeout
        self._token, self._expires_at = "", 0.0

    def _send(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        kwargs.setdefault("timeout", self.request_timeout)
        try:
            return self.client.request(method, path, **kwargs)
        except httpx.HTTPError:
            raise APIError() from None

    @staticmethod
    def _parse(model: type[BaseModel], response: httpx.Response) -> Any:
        try:
            return model.model_validate(response.json())
        except (ValueError, ValidationError):
            raise HarnessError("Research API returned an invalid response schema.") from None

    def _login(self) -> None:
        resp = self._send(
            "POST", "/v1/auth/login", json={"email": self.email, "password": self.password}
        )
        if resp.status_code != 200:
            raise APIError(resp.status_code)
        token = self._parse(_Token, resp)
        self._token = token.access_token
        self._expires_at = self.clock() + token.expires_in - min(30, token.expires_in / 10)

    def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        for attempt in range(2):
            if not self._token or self.clock() >= self._expires_at:
                self._login()
            resp = self._send(
                method, path, headers={"Authorization": f"Bearer {self._token}"}, **kwargs
            )
            # Retry at most once on 401 (auth dependency rejects before handler runs).
            if resp.status_code == 401 and attempt == 0:
                self._token, self._expires_at = "", 0.0
                continue
            if not 200 <= resp.status_code < 300:
                raise APIError(resp.status_code)
            return resp
        raise APIError(401)

    def preflight(self, collection_id: str, questions: list[Question]) -> list[dict[str, Any]]:
        inventory, seen, offset = [], set(), 0
        while True:
            resp = self._request(
                "GET",
                f"/v1/collections/{collection_id}/documents",
                params={"limit": 100, "offset": offset},
            )
            page = self._parse(_Page, resp)
            if not page.items and offset < page.total:
                raise HarnessError("Pagination returned an empty page before reaching total.")
            for doc in page.items:
                if doc.id in seen:
                    raise HarnessError("Duplicate document ID during preflight pagination.")
                seen.add(doc.id)
                inventory.append(doc.model_dump(mode="json"))
            offset += len(page.items)
            if offset >= page.total:
                break
        for filename in sorted({name for q in questions for name in q.source_documents}):
            matches = [doc for doc in inventory if doc["filename"] == filename]
            if len(matches) != 1 or matches[0]["status"] != "ready":
                statuses = sorted(doc["status"] for doc in matches)
                raise HarnessError(
                    f"Required source {filename!r} must have 1 ready document "
                    f"(found {len(matches)}, statuses={statuses})."
                )
        return sorted(inventory, key=lambda doc: doc["id"])

    def submit(self, question: Question, collection_id: str) -> UUID:
        try:
            resp = self._request(
                "POST",
                "/v1/research",
                json={
                    "question": question.question,
                    "collection_id": collection_id,
                    "web_search": False,
                },
            )
        except APIError as exc:
            if exc.status is None or exc.status == 408 or exc.status >= 500:
                raise SubmissionUnknownError(
                    "Submission outcome unknown; do not automatically resubmit."
                ) from None
            raise
        try:
            if resp.status_code != 202:
                raise HarnessError("Unexpected submission response.")
            return self._parse(_Accepted, resp).job_id
        except HarnessError:
            raise SubmissionUnknownError("Submission accepted without a valid job ID.") from None

    def poll(self, job_id: UUID, timeout: float) -> Snapshot:
        resp = self._request(
            "GET", f"/v1/research/{job_id}", timeout=min(timeout, self.request_timeout)
        )
        return self._parse(Snapshot, resp)

    def get_chunk(self, chunk_id: UUID) -> ChunkSource:
        resp = self._request("GET", f"/v1/chunks/{chunk_id}")
        return self._parse(ChunkSource, resp)


class FakeResearchAPI:
    """Offline mock client: no HTTP client, DB, queue or model calls."""

    def preflight(self, collection_id: str, questions: list[Question]) -> list[dict[str, Any]]:
        self._questions = {uuid5(NAMESPACE_URL, fingerprint(q.model_dump())): q for q in questions}
        return [
            {"filename": name, "status": "ready"}
            for name in sorted({name for q in questions for name in q.source_documents})
        ]

    def submit(self, question: Question, collection_id: str) -> UUID:
        return uuid5(NAMESPACE_URL, fingerprint(question.model_dump()))

    def poll(self, job_id: UUID, timeout: float) -> Snapshot:
        question = self._questions[job_id]
        return Snapshot(
            job_id=job_id,
            question=question.question,
            status="succeeded",
            report_markdown=(
                "## Tóm tắt\n\nPhản hồi MOCK [1].\n\n"
                "## Các phát hiện\n\nDữ liệu giả lập [1].\n\n"
                "## Kết luận\n\nKhông đo chất lượng thật."
            ),
            citations=[
                {
                    "marker": "[1]",
                    "chunk_id": uuid5(job_id, "chunk"),
                    "document_id": uuid5(job_id, "document"),
                    "filename": question.source_documents[0],
                    "page": 1,
                }
            ],
            steps=[{"name": "mock", "status": "done", "duration_ms": 0}],
        )
