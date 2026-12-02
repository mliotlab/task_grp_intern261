"""Failure classification never turns unrelated programming bugs into config errors."""

from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest
from google.genai.errors import APIError
from rq.timeouts import JobTimeoutException
from sqlalchemy.exc import OperationalError

from app.core.logging import job_id_var, request_id_var
from workers.llm.errors import LLMOutputValidationError, LLMRateLimitError, LLMTimeoutError
from workers.research import tasks
from workers.research.citations import ReportContractError
from workers.research.tasks import _classify_step_failure


@pytest.mark.parametrize(
    "error,step,retryable",
    [
        (
            LLMRateLimitError("Per-minute limit", retryable=True, retry_after_seconds=20),
            "write",
            True,
        ),
        (LLMRateLimitError("Daily quota", retryable=False), "write", False),
        (LLMOutputValidationError("Generated research plan failed validation."), "plan", False),
        (LLMTimeoutError("Planning timed out.", retryable=True), "plan", True),
        (ReportContractError("bad marker"), "verify_citations", False),
        (PermissionError("private collection"), "retrieve", False),
        (httpx.ReadTimeout("secret"), "write", True),
        (httpx.ConnectError("secret"), "retrieve", True),
        (JobTimeoutException("timeout"), "write", True),
        (OperationalError("secret SQL", {}, Exception("secret")), "retrieve", True),
        (APIError(503, {}), "retrieve", True),
        (APIError(429, {}), "retrieve", True),
        (APIError(429, {"error": {"quotaId": "RequestsPerDay"}}), "retrieve", False),
        (APIError(403, {}), "retrieve", False),
        (ValueError("GEMINI_API_KEY is not configured."), "retrieve", False),
        (RuntimeError("Expected 384 dimensions, got 768."), "retrieve", False),
        (ValueError("secret unrelated bug"), "retrieve", False),
        (TypeError("secret unrelated bug"), "write", False),
    ],
)
def test_step_aware_safe_classification(error, step, retryable):
    failure = _classify_step_failure(error, step)
    assert failure.retryable == retryable
    assert "secret" not in failure.safe_message
    if isinstance(error, LLMRateLimitError):
        assert failure.retry_after_seconds == error.retry_after_seconds
    if "unrelated" in str(error):
        assert failure.safe_message == "Internal error while executing research job."


@pytest.mark.parametrize(
    "error",
    [
        RuntimeError("Chunk and embedding counts do not match: 2 inputs, 1 embeddings."),
        ValueError("Requested batch exceeds the local embedding quota."),
        RuntimeError("Unexpected embedding dimension: expected 384, got 768."),
    ],
)
def test_real_embedding_validation_prefixes_are_recognized_only_in_retrieval(error):
    failure = _classify_step_failure(error, "retrieve")
    assert not failure.retryable
    assert failure.safe_message == "Retrieval configuration or embedding validation failed."
    assert _classify_step_failure(error, "write").safe_message == (
        "Internal error while executing research job."
    )


def test_httpx2_transport_errors_are_retryable():
    httpx2 = pytest.importorskip("httpx2")
    for error in (httpx2.ReadTimeout("secret"), httpx2.ConnectError("secret")):
        failure = _classify_step_failure(error, "retrieve")
        assert failure.retryable and "secret" not in failure.safe_message


@pytest.mark.parametrize("invalid_id", ["invalid", "", None, 123, [], {}])
@pytest.mark.parametrize("in_rq", [False, True])
def test_invalid_job_id_skips_database_and_restores_context(monkeypatch, caplog, invalid_id, in_rq):
    rq_job = SimpleNamespace(should_retry=True, meta={"request_id": "rq-request"})
    monkeypatch.setattr(tasks, "get_current_job", lambda: rq_job if in_rq else None)
    claim = Mock(side_effect=AssertionError("Invalid IDs must never claim a DB job"))
    monkeypatch.setattr(tasks, "_claim_queued_job", claim)
    monkeypatch.setattr(tasks, "get_settings", lambda: pytest.fail("No settings needed"))
    job_token = job_id_var.set("caller-job")
    request_token = request_id_var.set("caller-request")
    try:
        assert tasks.run_research(invalid_id) is None
        claim.assert_not_called()
        assert "Research job skipped: invalid UUID." in caplog.text
        assert job_id_var.get() == "caller-job"
        assert request_id_var.get() == "caller-request"
    finally:
        request_id_var.reset(request_token)
        job_id_var.reset(job_token)
