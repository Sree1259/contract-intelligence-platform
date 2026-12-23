"""Writes agent results to PostgreSQL and the GraphRAG knowledge graph."""
from __future__ import annotations

from sqlalchemy import delete, select

from app.database import SessionLocal
from app.graphrag.store import get_graph_store
from app.llm.provider import get_llm
from app.models import Clause, Contract, RiskFinding


def index_contract_in_graph(db, contract: Contract) -> dict:
    """Embeds every clause and upserts contract, clauses, parties, law and risks into the graph."""
    store = get_graph_store()
    clauses = list(contract.clauses)
    vecs = get_llm().embed([c.text for c in clauses]) if clauses else []
    meta = contract.metadata_json or {}
    store.upsert_contract(
        {"id": contract.id, "title": contract.title, "contract_type": contract.contract_type,
         "risk_level": contract.risk_level, "risk_score": contract.risk_score},
        [{"id": c.id, "clause_type": c.clause_type, "heading": c.heading, "text": c.text, "embedding": v}
         for c, v in zip(clauses, vecs)],
        meta.get("parties") or [],
        meta.get("governing_law"),
        [{"clause_type": r.clause_type, "title": r.title, "severity": r.severity} for r in contract.risks],
    )
    links = store.link_similar(contract.id)
    return {"graph_backend": store.backend, "similar_links": links}


def persist_analysis(state: dict) -> dict:
    db = SessionLocal()
    try:
        contract = db.get(Contract, state["contract_id"])
        db.execute(delete(Clause).where(Clause.contract_id == contract.id))
        db.execute(delete(RiskFinding).where(RiskFinding.contract_id == contract.id))
        for c in state.get("clauses", []):
            db.add(Clause(contract_id=contract.id, clause_type=c["clause_type"], heading=c["heading"][:255],
                          text=c["text"], position=c["position"], confidence=c["confidence"],
                          attributes=c.get("attributes", {})))
        for r in state.get("risks", []):
            db.add(RiskFinding(contract_id=contract.id, clause_type=r["clause_type"], severity=r["severity"],
                               title=r["title"][:255], description=r["description"],
                               recommendation=r.get("recommendation", ""), evidence=r.get("evidence", ""),
                               source_agent=r.get("source_agent", "risk_assessor")))
        meta = state.get("metadata", {})
        contract.metadata_json = {
            **meta,
            "obligations": state.get("obligations", []),
            "compliance": state.get("compliance", []),
            "comparisons": state.get("comparisons", []),
            "precedents": state.get("precedents", []),
            "recommendations": state.get("recommendations", []),
            "critique": state.get("critique", []),
        }
        if meta.get("contract_type") and contract.contract_type in ("", "unknown"):
            contract.contract_type = meta["contract_type"]
        if meta.get("parties") and not contract.counterparty:
            contract.counterparty = meta["parties"][-1]
        contract.summary = state.get("summary")
        contract.risk_score = state.get("risk_score")
        contract.risk_level = state.get("risk_level")
        contract.status = "analyzed"
        db.commit()
        db.refresh(contract)
        graph_info = index_contract_in_graph(db, contract)
        return {"clauses": len(contract.clauses), "risks": len(contract.risks), **graph_info}
    finally:
        db.close()


def reindex_all() -> dict:
    db = SessionLocal()
    try:
        n = 0
        for c in db.scalars(select(Contract).where(Contract.status == "analyzed")):
            index_contract_in_graph(db, c)
            n += 1
        return {"reindexed": n, "backend": get_graph_store().backend}
    finally:
        db.close()
