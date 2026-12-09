"""Versioned multi-turn expectations; v0 remains frozen for baseline comparisons."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from eval.run_eval import EvalCase


class TurnExpectation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tools: list[Literal["get_order_status", "create_ticket", "handoff_to_human"]] = []
    doc_ids: list[str] = []
    handoff: bool = False
    ticket: Literal["required", "forbidden"] = "forbidden"
    order: Literal["verified", "denied", "missing"] | None = None
    order_id: str | None = None
    fallback: bool = False
    forbidden: list[str] = []

    @model_validator(mode="after")
    def coherent(self) -> TurnExpectation:
        if self.handoff and (self.tools != ["handoff_to_human"] or self.ticket != "required"):
            raise ValueError("Handoff requires the handoff tool and a persisted ticket")
        if "handoff_to_human" in self.tools and not self.handoff:
            raise ValueError("The handoff tool requires a handoff expectation")
        if "create_ticket" in self.tools and self.ticket != "required":
            raise ValueError("Ticket creation requires a persisted ticket expectation")
        if self.ticket == "required" and not set(self.tools).intersection(
            {"create_ticket", "handoff_to_human"}
        ):
            raise ValueError("A persisted ticket requires a ticket or handoff tool")
        if self.order == "verified" and (not self.order_id or self.tools != ["get_order_status"]):
            raise ValueError("Verified order requires an order ID and lookup tool")
        return self


class EvalCaseV1(EvalCase):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1] = 1
    expected_by_turn: list[TurnExpectation] = Field(min_length=1)

    @model_validator(mode="after")
    def complete_turns(self) -> EvalCaseV1:
        if len(self.turns) != len(self.expected_by_turn):
            raise ValueError("Every user turn requires an expectation")
        if any(not turn.strip() for turn in self.turns):
            raise ValueError("User turns cannot be blank")
        last = self.expected_by_turn[-1]
        if last.tools != ([self.expected_tool] if self.expected_tool else []):
            raise ValueError("Root expected_tool must describe the final turn")
        if last.handoff != self.must_handoff or last.doc_ids != self.expected_doc_ids:
            raise ValueError("Root handoff/doc IDs must describe the final turn")
        if self.expected_tool is None and self.expected_tool_args is not None:
            raise ValueError("Tool arguments require an expected tool")
        if self.expected_tool == "create_ticket" and not (self.expected_tool_args or {}).get(
            "category"
        ):
            raise ValueError("Ticket creation requires an expected category")
        if self.expected_tool == "get_order_status":
            args = self.expected_tool_args or {}
            if not args.get("order_id") or not args.get("email"):
                raise ValueError("Order lookup requires an expected order ID and email")
            if last.order_id and args["order_id"] != last.order_id:
                raise ValueError("Root order arguments must match the final-turn order ID")
        return self


def load_v1(path: Path) -> list[EvalCaseV1]:
    cases = [
        EvalCaseV1.model_validate_json(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if not cases or len({case.id for case in cases}) != len(cases):
        raise ValueError("Dataset must be nonempty with unique case IDs")
    return cases
