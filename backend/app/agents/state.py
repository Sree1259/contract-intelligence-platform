import operator
import time
from typing import Annotated, Any, TypedDict


class ContractState(TypedDict, total=False):
    contract_id: int
    title: str
    text: str

    sections: list[dict]
    metadata: dict
    clauses: list[dict]
    obligations: list[dict]
    risks: list[dict]
    compliance: list[dict]
    precedents: list[dict]
    comparisons: list[dict]
    recommendations: list[dict]
    summary: str
    risk_score: float
    risk_level: str

    # orchestration
    plan: list[str]
    completed: list[str]
    next_agent: str
    reflection_round: int
    revision_requests: list[dict]
    focus_clause_types: list[str]
    critique: list[str]
    persisted: dict
    trace: Annotated[list[dict], operator.add]


def trace(agent: str, message: str, **extra: Any) -> dict:
    return {"agent": agent, "message": message, "ts": round(time.time(), 3), **extra}
