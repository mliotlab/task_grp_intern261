"""Chat API (FR-01): receive a message, run the orchestrator, return answer + citations + actions.

Run locally:  uvicorn services.chat_api.main:app --reload --port 8000
OpenAPI docs: http://localhost:8000/docs
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable
from functools import lru_cache

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from services.chat_api.routers.tickets import router as tickets_router
from support_agent import __version__
from support_agent.config import get_settings
from support_agent.llm import create_llm
from support_agent.logging_config import configure_logging
from support_agent.memory import SQLiteSessionStore
from support_agent.orchestrator import AgentOrchestrator
from support_agent.prompts import load_system_prompt
from support_agent.retrieval.index import INDEX_FILENAME
from support_agent.retrieval.retriever import NullRetriever, VectorRetriever
from support_agent.schemas import ChatRequest, ChatResponse
from support_agent.tools.defaults import default_registry

logger = logging.getLogger(__name__)


@lru_cache
def get_orchestrator() -> AgentOrchestrator:
    settings = get_settings()
    retriever = NullRetriever()
    has_index = (settings.vector_store_dir / INDEX_FILENAME).is_file()
    if not has_index and settings.llm_provider != "mock":
        raise HTTPException(status_code=503, detail="Policy index is not ready.")
    try:
        if has_index:
            retriever = VectorRetriever(
                settings.vector_store_dir,
                settings.embedding_model,
                embedding_revision=settings.embedding_revision or None,
            )
        llm = create_llm(settings)
    except (OSError, ValueError, ImportError, KeyError):
        raise HTTPException(status_code=503, detail="Chat dependencies are not ready.") from None
    return AgentOrchestrator(
        llm=llm,
        retriever=retriever,
        tools=default_registry(),
        sessions=SQLiteSessionStore(settings.sessions_db_path),
        system_prompt=load_system_prompt(settings.prompt_version),
        params=settings.agent_params(),
        prompt_version=settings.prompt_version,
        model="mock" if settings.llm_provider == "mock" else settings.llm_model,
    )


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    app = FastAPI(title="ShopX Customer Support Agent – Chat API", version=__version__)

    @app.middleware("http")
    async def add_request_id(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        incoming_id = (request.headers.get("X-Request-ID") or "").strip()
        request_id = incoming_id or uuid.uuid4().hex
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        trace_id = getattr(request.state, "request_id", None) or uuid.uuid4().hex
        logger.error(
            "unhandled_exception",
            extra={"trace_id": trace_id, "error_type": type(exc).__name__},
        )
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error", "trace_id": trace_id},
            headers={"X-Request-ID": trace_id},
        )

    @app.get("/health", tags=["ops"])
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.post("/v1/chat", response_model=ChatResponse, tags=["chat"])
    def chat(
        request: Request,
        body: ChatRequest,
        orchestrator: AgentOrchestrator = Depends(get_orchestrator),
    ) -> ChatResponse:
        trace_id = getattr(request.state, "request_id", None)
        return orchestrator.handle(body, trace_id=trace_id)

    app.include_router(tickets_router)
    return app


app = create_app()
