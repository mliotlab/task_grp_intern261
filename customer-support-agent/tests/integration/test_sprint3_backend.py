"""Run against Trọng's real SQLite modules after PR #147/#149/#150 are integrated."""

import sqlite3
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from services.chat_api.main import create_app, get_orchestrator
from support_agent.llm import LLMResponse, MockLLM, ToolCall
from support_agent.orchestrator import AgentOrchestrator
from support_agent.retrieval.retriever import NullRetriever
from support_agent.schemas import ChatRequest
from support_agent.ticket_gateway import BackendTicketGateway
from support_agent.tools.order_status import GetOrderStatusArgs
from support_agent.tools.registry import Tool, ToolError, ToolRegistry

service_module = pytest.importorskip(
    "support_agent.tickets.service", reason="Backend PR #147/#149 required"
)
repository_module = pytest.importorskip("support_agent.tickets.repository")
sessions_module = pytest.importorskip(
    "support_agent.storage.sessions", reason="Backend PR #150 required"
)


@pytest.fixture
def backend(tmp_path):
    repository = repository_module.TicketRepository(tmp_path / "tickets.db")
    service = service_module.TicketService(repository)
    return repository, BackendTicketGateway(service)


def test_ticket_retry_and_session_identity_are_persisted(backend):
    repository, gateway = backend
    args = {
        "category": "shipping",
        "summary": "Package arrived with missing items",
        "priority": "medium",
    }
    first = gateway.execute("create_ticket", args, session_id="a", request_id="same")
    retried = gateway.execute("create_ticket", args, session_id="a", request_id="same")
    other = gateway.execute("create_ticket", args, session_id="b", request_id="same")
    assert first.ticket_id == retried.ticket_id != other.ticket_id
    assert len(repository.list_tickets()) == 2
    assert repository.get_by_id(first.ticket_id).category.value == "shipping"
    with pytest.raises(ToolError, match="different ticket payload"):
        gateway.execute(
            "create_ticket",
            args | {"summary": "Different shipment complaint"},
            session_id="a",
            request_id="same",
        )
    assert len(repository.list_tickets()) == 2


def test_handoff_stores_reason_summary_and_priority_without_email(backend):
    repository, gateway = backend
    receipt = gateway.execute(
        "handoff_to_human",
        {
            "reason": "customer_request",
            "conversation_summary": "Customer alice%40example.com wants a human",
        },
        session_id="a",
        request_id="human",
    )
    stored = repository.get_by_id(receipt.ticket_id)
    assert stored.is_handoff and stored.priority.value == "high"
    assert stored.summary == "customer_request" and stored.conversation_summary
    assert "alice" not in stored.model_dump_json()
    short = gateway.execute(
        "handoff_to_human",
        {"reason": "help", "conversation_summary": "Customer needs human assistance"},
        session_id="a",
        request_id="short",
    )
    assert short.is_handoff


def test_sqlite_history_survives_restart_and_hides_email(tmp_path):
    path = tmp_path / "sessions.db"
    first = sessions_module.SQLiteSessionStore(path)
    first.append_turn("a", "Track SX-000001", "Please provide email")
    first.append_turn("a", "alice@example.com", "Verified")
    first.append_turn("b", "Unrelated", "Other")
    restarted = sessions_module.SQLiteSessionStore(path)
    assert len(restarted.history("a", 1)) == 2
    assert "alice" not in str(restarted.get_recent_turns("a", 6))
    assert len(restarted.history("b", 6)) == 2


def test_agent_uses_durable_history_and_current_email(backend, tmp_path):
    _, gateway = backend
    path = tmp_path / "sessions.db"
    tools = ToolRegistry()
    lookup = Mock(return_value={"order_id": "SX-000001", "status": "shipped"})
    tools.register(Tool("get_order_status", "lookup", GetOrderStatusArgs, lookup))
    args = {"order_id": "SX-000001", "email": "customer001@example.com"}

    def make_agent(llm):
        return AgentOrchestrator(
            llm,
            NullRetriever(),
            tools,
            sessions_module.SQLiteSessionStore(path),
            "{context}",
            {},
            ticket_gateway=gateway,
        )

    first = make_agent(MockLLM())
    assert not first.handle(ChatRequest(session_id="a", message="Track SX-000001")).actions
    restarted = make_agent(
        MockLLM([LLMResponse(tool_calls=[ToolCall("c", "get_order_status", args)])])
    )
    response = restarted.handle(ChatRequest(session_id="a", message=args["email"]))
    assert response.actions[0].ok
    lookup.assert_called_once_with(**args)


def test_broken_database_never_claims_ticket_success(backend, tmp_path):
    repository, gateway = backend
    with sqlite3.connect(repository.db_path) as connection:
        connection.execute("DROP TABLE tickets")
    agent = AgentOrchestrator(
        MockLLM(),
        NullRetriever(),
        ToolRegistry(),
        sessions_module.SQLiteSessionStore(tmp_path / "history.db"),
        "{context}",
        {},
        ticket_gateway=gateway,
    )
    response = agent.handle(ChatRequest(session_id="a", message="Talk to a human"))
    assert response.ticket_id is None and not response.handoff
    assert response.actions and not response.actions[0].ok


def test_chat_route_returns_a_real_ticket_and_retry_does_not_duplicate_it(backend, tmp_path):
    repository, gateway = backend
    agent = AgentOrchestrator(
        MockLLM(),
        NullRetriever(),
        ToolRegistry(),
        sessions_module.SQLiteSessionStore(tmp_path / "history.db"),
        "{context}",
        {},
        ticket_gateway=gateway,
    )
    app = create_app()
    app.dependency_overrides[get_orchestrator] = lambda: agent
    with TestClient(app) as client:
        first = client.post(
            "/v1/chat",
            json={"session_id": "a", "message": "Talk to a human"},
            headers={"X-Request-ID": "retry-1"},
        )
        retried = client.post(
            "/v1/chat",
            json={"session_id": "a", "message": "Talk to a human"},
            headers={"X-Request-ID": "retry-1"},
        )
    assert first.status_code == retried.status_code == 200
    assert first.json()["ticket_id"] == retried.json()["ticket_id"]
    assert first.json()["trace_id"] == first.headers["X-Request-ID"] == "retry-1"
    assert first.json()["handoff"]
    assert len(repository.list_tickets()) == 1
