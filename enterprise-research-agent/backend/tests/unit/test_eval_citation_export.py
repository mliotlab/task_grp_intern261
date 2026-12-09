import csv
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
from eval.api_client import ResearchAPI
from eval.export import citation_occurrences, export_csv, main
from eval.run_eval import main as run_eval
from eval.schemas import Citation, HarnessError, Question, Result, Snapshot


def test_occurrences_keep_claims_and_ignore_markdown_links_and_code():
    report = (
        "Ý thứ nhất [1]. Ý thứ hai [1, 2].\n\n"
        "`code [1]` và [link [2]](https://example.test).\n\n"
        "```text\n[1]\n```\n\n"
        r"Chuỗi đã escape \[1]. Marker lạ [3]."
    )
    assert list(citation_occurrences(report, {"[1]", "[2]"})) == [
        ("[1]", "Ý thứ nhất [1].", ""),
        ("[1]", "Ý thứ hai [1, 2].", ""),
        ("[2]", "Ý thứ hai [1, 2].", ""),
    ]


def test_normalized_backend_reference_escape_is_flagged_for_review():
    report = "Ý [1], \\[2]. Link [2].\n\n[2]: https://example.test"
    assert list(citation_occurrences(report, {"[1]", "[2]"})) == [
        ("[1]", r"Ý [1], \[2].", ""),
        ("[2]", r"Ý [1], \[2].", "escaped_reference_candidate"),
    ]


def test_export_fetches_once_per_chunk_and_keeps_unavailable_sources(tmp_path):
    question = Question(
        id="q01", question="PEP có vai trò gì?", key_points=["PEP"], source_documents=["nist.pdf"]
    )
    first, second = [
        Citation(marker=f"[{index}]", document_id=uuid4(), chunk_id=uuid4(), filename="nist.pdf")
        for index in (1, 2)
    ]
    job_id = uuid4()
    result = Result(
        question=question,
        job_id=job_id,
        research_status="succeeded",
        snapshot=Snapshot(
            job_id=job_id,
            question=question.question,
            status="succeeded",
            report_markdown="Ý thứ nhất [1]. Ý thứ hai [1, 2].",
            citations=[first, second],
        ),
    )
    paths = []

    def handle(request):
        paths.append(request.url.path)
        if request.url.path == "/v1/auth/login":
            return httpx.Response(200, json={"access_token": "stub", "expires_in": 100})
        assert request.headers["Authorization"] == "Bearer stub"
        if request.url.path == f"/v1/chunks/{first.chunk_id}":
            return httpx.Response(
                200,
                json={
                    "id": str(first.chunk_id),
                    "document_id": str(first.document_id),
                    "text": "=Nội dung tiếng Việt",
                },
            )
        assert request.url.path == f"/v1/chunks/{second.chunk_id}"
        return httpx.Response(404)

    output = tmp_path / "citations.csv"
    with httpx.Client(base_url="http://test", transport=httpx.MockTransport(handle)) as client:
        assert export_csv(output, [result], ResearchAPI(client, "eval@test", "stub").get_chunk) == 3
    assert paths == [
        "/v1/auth/login",
        f"/v1/chunks/{first.chunk_id}",
        f"/v1/chunks/{second.chunk_id}",
    ]
    assert output.read_bytes().startswith(b"\xef\xbb\xbf")
    with output.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert [row["occurrence_index"] for row in rows] == ["1", "2", "3"]
    assert [row["chunk_text"] for row in rows] == ["'=Nội dung tiếng Việt"] * 2 + [""]
    assert rows[2]["source_fetch_error"] == "http_404"
    assert rows[1]["reviewer_notes"] == rows[1]["supported_manual"] == ""
    with pytest.raises(HarnessError, match="already exists"):
        export_csv(output, [result])


def test_cli_exports_mock_checkpoint_offline(tmp_path, monkeypatch):
    monkeypatch.setattr(
        httpx, "Client", Mock(side_effect=AssertionError("Expected offline export"))
    )
    run = tmp_path / "run"
    assert run_eval(["--mode", "mock", "--limit", "1", "--skip-judge", "--out", str(run)]) == 0
    summary = (run / "summary.json").read_bytes()
    assert main(["--out", str(run)]) == 0
    with (run / "citations.csv").open(encoding="utf-8-sig", newline="") as stream:
        assert [row["marker"] for row in csv.DictReader(stream)] == ["[1]", "[1]"]
    assert (run / "summary.json").read_bytes() == summary
