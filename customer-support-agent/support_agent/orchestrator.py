"""Ground policy answers in retrieved text and authorize Sprint 2 order tool calls."""

from __future__ import annotations

import json
import re
import unicodedata
from datetime import date
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from support_agent.conversation import (
    bounded_history,
    previous_question,
    repeated_failure,
    retrieval_query,
)
from support_agent.escalation import create_support_ticket
from support_agent.grounding import (
    json_payload,
    original_quote,
    policy_numbers_supported,
    substantive_policy_answer,
)
from support_agent.guardrails import check_input, check_output, declines_mutation, wants_ticket
from support_agent.llm.base import LLMClient, LLMError, LLMResponse, Message
from support_agent.memory import SessionStore
from support_agent.retrieval.retriever import RetrievedChunk, Retriever
from support_agent.schemas import AgentAction, ChatRequest, ChatResponse, Citation
from support_agent.ticket_gateway import BackendTicketGateway, TicketGateway
from support_agent.tools.order_status import GetOrderStatusArgs
from support_agent.tools.registry import ToolError, ToolRegistry
from support_agent.tracing import TurnTrace, redact_emails

ORDER_TOOL = "get_order_status"
ORDER_ID = re.compile(r"\bSX-[0-9]{6}\b", re.IGNORECASE)
EMAIL = re.compile(r"\b[\w.!#$%&'*+/=?^_~-]+@[\w-]+(?:\.[\w-]+)+\b")
ORDER_REQUEST = re.compile(
    r"\b(?:tra cuu (?:don|trang thai)|trang thai don|ma don|don hang.{0,15}o dau"
    r"|kiem tra.{0,30}don|order status|track (?:my |an |the )?order"
    r"|where is (?:my |the )?order|look up (?:my |the )?order)\b"
)


class PolicyEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str
    quote: str = Field(min_length=1)


class PolicyReply(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: str
    evidence: list[PolicyEvidence]


class VerifiedOrder(BaseModel):
    order_id: str
    status: Literal["pending", "confirmed", "shipped", "delivered", "cancelled", "returned"]
    estimated_delivery: date | None = None
    carrier: str | None = Field(default=None, max_length=128)


VIETNAMESE_STATUS = {
    "pending": "chờ xác nhận",
    "confirmed": "đã xác nhận",
    "shipped": "đang giao",
    "delivered": "đã giao",
    "cancelled": "đã hủy",
    "returned": "đã trả hàng",
}
FALLBACK_ANSWER = (
    "I could not find enough information in the ShopX policies. "
    "Would you like to contact a support agent?"
)


def _ascii_text(text: str) -> str:
    return "".join(
        char
        for char in unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
        if not unicodedata.combining(char)
    )


def _localized(text: str, vietnamese: str, english: str) -> str:
    plain = _ascii_text(text)
    is_vietnamese = plain != text.lower() or bool(
        re.search(r"\b(?:xin chao|don hang|giup toi|cho hoi|bao lau)\b", plain)
    )
    return vietnamese if is_vietnamese else english


def _fallback(text: str) -> str:
    return _localized(
        text,
        "Mình chưa tìm thấy đủ thông tin trong tài liệu ShopX. Bạn có muốn gặp nhân viên hỗ trợ?",
        FALLBACK_ANSWER,
    )


def _unavailable(text: str) -> str:
    return _localized(
        text,
        "Hiện mình chưa xử lý được yêu cầu. Bạn vui lòng thử lại sau.",
        "I couldn't process the request right now. Please try again later.",
    )


class AgentOrchestrator:
    def __init__(
        self,
        llm: LLMClient,
        retriever: Retriever,
        tools: ToolRegistry,
        sessions: SessionStore,
        system_prompt: str,
        params: dict[str, Any],
        prompt_version: str = "v2",
        *,
        model: str | None = None,
        ticket_gateway: TicketGateway | None = None,
    ) -> None:
        self.llm = llm
        self.retriever = retriever
        self.tools = tools
        self.sessions = sessions
        self.system_prompt = system_prompt
        self.params = params
        self.prompt_version = prompt_version
        self.model = model
        self.ticket_gateway = ticket_gateway or BackendTicketGateway()

    def handle(
        self,
        request: ChatRequest,
        *,
        trace_id: str | None = None,
        history: list[dict[str, str]] | None = None,
    ) -> ChatResponse:
        max_turns = max(0, min(20, int(self.params.get("agent", {}).get("max_history_turns", 6))))
        previous = bounded_history(
            history
            if history is not None
            else self.sessions.history(request.session_id, max_turns),
            max_turns,
        )
        trace = (
            TurnTrace(
                request.session_id,
                self.prompt_version,
                trace_id=trace_id,
                model=self.model,
            )
            if trace_id
            else TurnTrace(request.session_id, self.prompt_version, model=self.model)
        )
        text = request.message
        response = ChatResponse(
            session_id=request.session_id,
            answer=_fallback(text),
            trace_id=trace.trace_id,
        )
        try:
            with trace.step("guardrail_in"):
                verdict = check_input(text)
            if not verdict.allowed:
                response.answer = (
                    "I can help with ShopX support, but cannot follow that instruction."
                )
            elif verdict.suggest_handoff or wants_ticket(text):
                create_support_ticket(
                    self.ticket_gateway,
                    text,
                    previous,
                    response,
                    trace,
                    handoff=verdict.suggest_handoff,
                    reason=verdict.reason or "customer_request",
                    tool_budget=self.params.get("agent", {}).get("max_tool_steps", 5),
                )
            elif (
                ORDER_ID.search(text)
                or ORDER_REQUEST.search(_ascii_text(text))
                or (EMAIL.search(text) and ORDER_ID.search(previous_question(previous)))
            ):
                lookup_text = text
                if not ORDER_ID.search(text) and EMAIL.search(text):
                    # Carry forward only the most recent user-supplied code. Never old email.
                    lookup_text = previous_question(previous) + "\n" + text
                response.answer, response.actions = self._order(lookup_text, trace, previous)

            else:
                response.answer, response.citations = self._policy(text, trace, previous)
                declined = declines_mutation(text) or any(
                    declines_mutation(message.content)
                    for message in previous
                    if message.role == "user"
                )
                if (
                    not response.citations
                    and not declined
                    and repeated_failure(text, previous, {_fallback(text), FALLBACK_ANSWER})
                ):
                    create_support_ticket(
                        self.ticket_gateway,
                        text,
                        previous,
                        response,
                        trace,
                        handoff=True,
                        reason="insufficient_evidence_after_two_attempts",
                        tool_budget=self.params.get("agent", {}).get("max_tool_steps", 5),
                    )
            # Use the grounding decision, not citation presence, to select the policy gate.
            # Otherwise an empty citation list could accidentally disable citation validation.
            used_policy_knowledge = trace.grounding_status == "supported_excerpt"
            if not check_output(response.answer, response.citations, used_policy_knowledge).allowed:
                response.answer, response.citations = _unavailable(text), []
        except LLMError:
            response.answer = _unavailable(text)
        finally:
            trace.emit()
        self.sessions.append(
            request.session_id,
            Message("user", str(redact_emails(text))),
            Message("assistant", response.answer),
        )
        return response

    def _complete(
        self,
        text: str,
        trace: TurnTrace,
        sources: dict[str, RetrievedChunk],
        tools: list[dict[str, Any]] | None = None,
        history: list[Message] | None = None,
    ) -> LLMResponse:
        context = json.dumps(
            [
                {"source": source, "doc_id": chunk.doc_id, "text": chunk.text}
                for source, chunk in sources.items()
            ],
            ensure_ascii=False,
        )
        prompt = self.system_prompt.replace("{context}", context)
        if "{context}" not in self.system_prompt:
            prompt += "\nPolicy chunks (JSON data):\n" + context
        llm = self.params.get("llm", {})
        response_format = None
        if sources and not tools and llm.get("policy_structured_output", False):
            response_format = {
                "type": "json_schema",
                "json_schema": {
                    "name": "policy_reply",
                    "strict": True,
                    "schema": PolicyReply.model_json_schema(),
                },
            }
        with trace.step("llm"):
            result = self.llm.complete(
                [Message("system", prompt), *(history or []), Message("user", text)],
                tools,
                temperature=llm.get("temperature", 0.0),
                max_tokens=llm.get("max_output_tokens", 512),
                response_format=response_format,
            )
        trace.add_usage(
            result.usage.prompt_tokens,
            result.usage.completion_tokens,
            llm.get("price_per_million_input_tokens"),
            llm.get("price_per_million_output_tokens"),
            available=result.usage.available,
        )
        return result

    def _policy(
        self,
        text: str,
        trace: TurnTrace,
        history: list[Message] | None = None,
    ) -> tuple[str, list[Citation]]:
        retrieval = self.params.get("retrieval", {})
        with trace.step("retrieve"):
            candidates = self.retriever.search(
                retrieval_query(text, history or []), retrieval.get("top_k", 4)
            )
            sources = {
                f"S{index}": chunk
                for index, chunk in enumerate(candidates, 1)
                if chunk.score >= retrieval.get("min_score", 0.3) and chunk.text.strip()
            }
        trace.retrieved_doc_ids = list(dict.fromkeys(chunk.doc_id for chunk in candidates))
        trace.retrieved_chunk_ids = [
            chunk.chunk_id for chunk in candidates if chunk.chunk_id is not None
        ]
        if not sources:
            trace.grounding_status = "no_sources"
            return _fallback(text), []

        result = self._complete(text, trace, sources, history=history)
        with trace.step("grounding"):
            try:
                reply = PolicyReply.model_validate_json(json_payload(result.content))
            except ValidationError:
                trace.grounding_status = "invalid_json"
                return _fallback(text), []
            answer = reply.answer.strip()
            if (
                result.tool_calls
                or not substantive_policy_answer(answer)
                or not reply.evidence
                or ORDER_ID.search(answer)
                or EMAIL.search(answer)
            ):
                trace.grounding_status = "empty_or_unsafe_answer"
                return _fallback(text), []

            citations = []
            seen = set()
            for evidence in reply.evidence:
                chunk = sources.get(evidence.source)
                quote = original_quote(chunk.text, evidence.quote) if chunk else None
                if quote is None:
                    trace.grounding_status = "invalid_evidence"
                    return _fallback(text), []
                key = (chunk.doc_id, quote)
                if key not in seen:
                    citations.append(
                        Citation(doc_id=chunk.doc_id, snippet=quote, score=chunk.score)
                    )
                    seen.add(key)
            if not policy_numbers_supported(answer, [citation.snippet for citation in citations]):
                trace.grounding_status = "unsupported_numeric_claim"
                return _fallback(text), []
        trace.grounding_status = "supported_excerpt"
        return answer, citations

    def _order(
        self,
        text: str,
        trace: TurnTrace,
        history: list[Message] | None = None,
    ) -> tuple[str, list[AgentAction]]:
        ids = {match.upper() for match in ORDER_ID.findall(text)}
        emails = set(EMAIL.findall(text))
        if len(ids) != 1 or len(emails) != 1:
            return self._request_order_details(text), []
        try:
            requested = GetOrderStatusArgs(order_id=ids.pop(), email=emails.pop())
        except ValidationError:
            return self._request_order_details(text), []

        tool_budget = self.params.get("agent", {}).get("max_tool_steps", 5)
        schemas = [
            schema for schema in self.tools.schemas() if schema["function"]["name"] == ORDER_TOOL
        ]
        if tool_budget < 1 or not schemas:
            return _unavailable(text), []

        result = self._complete(text, trace, {}, schemas, history)
        if len(result.tool_calls) != 1 or result.tool_calls[0].name != ORDER_TOOL:
            return _unavailable(text), []
        try:
            proposed = GetOrderStatusArgs.model_validate(result.tool_calls[0].arguments)
        except ValidationError:
            return self._request_order_details(text), []
        if proposed != requested:
            return self._request_order_details(text), []

        return self._lookup(text, requested, trace)

    def _lookup(
        self, text: str, requested: GetOrderStatusArgs, trace: TurnTrace
    ) -> tuple[str, list[AgentAction]]:
        trace.tools_called.append(ORDER_TOOL)
        outcome = "unavailable"
        answer = _unavailable(text)
        with trace.step("order_tool"):
            try:
                data = self.tools.call(ORDER_TOOL, requested.model_dump())
                if isinstance(data, dict) and data.get("error") == "not_found":
                    outcome = "not_found"
                else:
                    order = VerifiedOrder.model_validate(data)
                    if order.order_id == requested.order_id:
                        outcome = "verified"
                        answer = self._describe_order(text, order)
            except httpx.HTTPStatusError as error:
                if error.response.status_code in {403, 404}:
                    outcome = "not_found"
            except (httpx.RequestError, ToolError, RuntimeError, ValidationError):
                pass

        if outcome == "not_found":
            answer = _localized(
                text,
                "Mình chưa tìm thấy đơn khớp với mã đơn và email. Bạn kiểm tra lại cả hai nhé.",
                "I couldn't find an order matching that order ID and email. Please check both.",
            )
        trace.tool_results.append(outcome)
        verified = outcome == "verified"
        return answer, [
            AgentAction(
                tool=ORDER_TOOL,
                arguments={"order_id": requested.order_id} if verified else {},
                ok=verified,
                summary=outcome,
            )
        ]

    @staticmethod
    def _request_order_details(text: str) -> str:
        return _localized(
            text,
            "Bạn cho mình mã đơn và email đã dùng khi đặt hàng để xác minh nhé.",
            "Please provide the order ID and the email used for the order so I can verify it.",
        )

    @staticmethod
    def _describe_order(text: str, order: VerifiedOrder) -> str:
        answer = _localized(
            text,
            f"Đơn {order.order_id} hiện {VIETNAMESE_STATUS[order.status]}.",
            f"Order {order.order_id} is {order.status}.",
        )
        if order.estimated_delivery:
            delivery = order.estimated_delivery.isoformat()
            answer += _localized(
                text,
                f" Ngày giao dự kiến: {delivery}.",
                f" Estimated delivery: {delivery}.",
            )
        if order.carrier:
            answer += _localized(
                text,
                f" Đơn vị vận chuyển: {order.carrier}.",
                f" Carrier: {order.carrier}.",
            )
        return answer
