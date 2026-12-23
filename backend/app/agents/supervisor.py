"""Supervisor agent: plans the run, dispatches specialists and re-plans after reflection."""
from __future__ import annotations

import json

from app.agents.state import ContractState, trace
from app.llm.provider import get_llm

# agent -> agents that must be complete first
DEPENDENCIES: dict[str, list[str]] = {
    "document_parser": [],
    "metadata_extractor": ["document_parser"],
    "clause_extractor": ["document_parser"],
    "clause_classifier": ["clause_extractor"],
    "obligation_extractor": ["document_parser"],
    "risk_assessor": ["clause_classifier", "metadata_extractor"],
    "compliance_checker": ["clause_classifier", "metadata_extractor"],
    "precedent_retriever": ["clause_classifier"],
    "clause_comparator": ["precedent_retriever"],
    "negotiation_advisor": ["risk_assessor", "clause_comparator"],
    "reflection_critic": ["risk_assessor", "compliance_checker", "negotiation_advisor", "obligation_extractor"],
    "summarizer": ["reflection_critic"],
    "graph_builder": ["summarizer"],
}
DEFAULT_PLAN = list(DEPENDENCIES)
FINISH = "FINISH"


def _dependants(agent: str) -> set[str]:
    out, frontier = set(), {agent}
    while frontier:
        nxt = {a for a, deps in DEPENDENCIES.items() if set(deps) & frontier} - out
        out |= nxt
        frontier = nxt
    return out


def eligible(completed: list[str]) -> list[str]:
    done = set(completed)
    return [a for a in DEFAULT_PLAN if a not in done and all(d in done for d in DEPENDENCIES[a])]


def supervisor(state: ContractState) -> dict:
    completed = list(state.get("completed", []))
    traces = []
    update: dict = {}

    if not state.get("plan"):
        update["plan"] = DEFAULT_PLAN
        traces.append(trace("supervisor", "Planned run: " + " -> ".join(DEFAULT_PLAN), kind="plan"))

    # Re-plan after reflection: invalidate requested agents and everything downstream of them.
    requests = state.get("revision_requests") or []
    if requests:
        reset = set()
        for r in requests:
            reset |= {r["agent"]} | _dependants(r["agent"])
        completed = [c for c in completed if c not in reset]
        update["revision_requests"] = []
        update["completed"] = completed
        traces.append(trace("supervisor", f"Re-planning: re-running {sorted(reset)} after reflection.", kind="plan"))

    options = eligible(completed)
    if not options:
        nxt = FINISH
        reason = "All agents complete."
    else:
        nxt, reason = options[0], "next in dependency order"
        llm = get_llm()
        if not llm.is_mock and len(options) > 1:
            choice = llm.generate_json(
                "You supervise a team of contract-analysis agents. Choose which agent to run next to make the most "
                'progress. Reply JSON {"thought": str, "next": str}.\n'
                + json.dumps({"completed": completed, "eligible": options,
                              "clauses_found": len(state.get("clauses", [])),
                              "risks_found": len(state.get("risks", []))}),
                fallback=lambda: {"next": options[0], "thought": reason},
            )
            if isinstance(choice, dict) and choice.get("next") in options:
                nxt, reason = choice["next"], choice.get("thought", reason)
    traces.append(trace("supervisor", f"Routing to {nxt} ({reason}).", kind="route"))
    update["next_agent"] = nxt
    update["trace"] = traces
    return update
