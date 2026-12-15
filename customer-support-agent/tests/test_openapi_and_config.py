"""Verify OpenAPI documentation, .env.example completeness, and dependency pinning."""

from __future__ import annotations

import tomllib
from pathlib import Path

from fastapi.testclient import TestClient

from services.chat_api.main import create_app
from services.order_api.main import app as order_app

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_chat_api_openapi_paths_examples_and_errors() -> None:
    client = TestClient(create_app())
    resp = client.get("/openapi.json")
    assert resp.status_code == 200
    paths = resp.json()["paths"]

    for required_path in (
        "/health",
        "/v1/chat",
        "/v1/tickets",
        "/v1/tickets/{ticket_id}",
    ):
        assert required_path in paths

    chat_post = paths["/v1/chat"]["post"]
    chat_examples = chat_post["requestBody"]["content"]["application/json"]["examples"]
    assert {"policy_question", "order_lookup"}.issubset(chat_examples)
    assert {"200", "422", "500", "503"}.issubset(chat_post["responses"])

    ticket_post = paths["/v1/tickets"]["post"]
    ticket_examples = ticket_post["requestBody"]["content"]["application/json"]["examples"]
    assert {"standard_ticket", "human_handoff"}.issubset(ticket_examples)
    assert {"201", "422"}.issubset(ticket_post["responses"])

    ticket_get = paths["/v1/tickets/{ticket_id}"]["get"]
    assert {"200", "404"}.issubset(ticket_get["responses"])

    ticket_patch = paths["/v1/tickets/{ticket_id}"]["patch"]
    patch_examples = ticket_patch["requestBody"]["content"]["application/json"]["examples"]
    assert {"in_progress", "resolved"}.issubset(patch_examples)
    assert {"200", "404", "409", "422"}.issubset(ticket_patch["responses"])


def test_order_api_openapi_paths_examples_and_errors() -> None:
    client = TestClient(order_app)
    resp = client.get("/openapi.json")
    assert resp.status_code == 200
    paths = resp.json()["paths"]

    assert "/health" in paths
    assert "/v1/orders/{order_id}" in paths

    order_get = paths["/v1/orders/{order_id}"]["get"]
    assert {"200", "404", "422", "503"}.issubset(order_get["responses"])
    params = {p["name"]: p for p in order_get["parameters"]}
    assert params["order_id"]["schema"].get("examples") == ["SX-000001"]
    assert params["email"]["schema"].get("examples") == ["customer001@example.com"]


def test_env_example_has_required_keys_and_no_secrets() -> None:
    env_example = PROJECT_ROOT / ".env.example"
    entries: dict[str, str] = {}
    for raw_line in env_example.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        entries[key.strip()] = value.strip()

    required_keys = {
        "LLM_PROVIDER",
        "LLM_MODEL",
        "LLM_TIMEOUT_SECONDS",
        "PROMPT_VERSION",
        "AGENT_CONFIG",
        "KB_DIR",
        "VECTOR_STORE_DIR",
        "EMBEDDING_MODEL",
        "CHAT_API_URL",
        "ORDER_API_URL",
        "ORDERS_FILE",
        "TICKETS_DB_PATH",
        "SESSIONS_DB_PATH",
    }
    assert required_keys.issubset(entries)
    assert entries.get("LLM_API_KEY", "") == ""


def test_pyproject_dependencies_are_pinned_or_bounded() -> None:
    data = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = data["project"]
    all_specs: list[str] = list(project["dependencies"])
    for group in project.get("optional-dependencies", {}).values():
        all_specs.extend(group)

    for spec in all_specs:
        assert "==" in spec or "<" in spec, f"Unbounded dependency: {spec}"
