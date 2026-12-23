"""LangGraph wiring: supervisor hub with specialist spokes."""
from __future__ import annotations

from functools import lru_cache

from langgraph.graph import END, START, StateGraph

from app.agents.specialists import AGENTS
from app.agents.state import ContractState
from app.agents.supervisor import FINISH, supervisor


@lru_cache
def build_graph():
    g = StateGraph(ContractState)
    g.add_node("supervisor", supervisor)
    for name, fn in AGENTS.items():
        g.add_node(name, fn)
        g.add_edge(name, "supervisor")
    g.add_edge(START, "supervisor")
    g.add_conditional_edges(
        "supervisor",
        lambda s: s["next_agent"],
        {**{n: n for n in AGENTS}, FINISH: END},
    )
    return g.compile()


def run_contract_analysis(contract_id: int, title: str, text: str) -> dict:
    graph = build_graph()
    init: ContractState = {"contract_id": contract_id, "title": title, "text": text, "completed": [],
                           "reflection_round": 0, "trace": [], "clauses": []}
    return graph.invoke(init, config={"recursion_limit": 120})


def graph_mermaid() -> str:
    try:
        return build_graph().get_graph().draw_mermaid()
    except Exception:
        return ""
