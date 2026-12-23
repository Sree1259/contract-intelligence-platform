"""GraphRAG retrieval: vector search over clauses + graph expansion + Gemini synthesis."""
from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.agents.specialists import _diff_points
from app.graphrag.store import get_graph_store
from app.llm.provider import cosine, get_llm
from app.models import Clause, Contract


def semantic_search(query: str, top_k: int = 8, clause_type: str | None = None, synthesize: bool = True) -> dict:
    store, llm = get_graph_store(), get_llm()
    vec = llm.embed([query])[0]
    hits = store.vector_search(vec, top_k, clause_type=clause_type)
    for h in hits:
        ctx = store.clause_context(h["clause_id"])
        h["related"] = [
            {"kind": "contract", "title": ctx.get("contract_title"), "risk_level": ctx.get("contract_risk")},
            *[{"kind": "party", "name": p} for p in ctx.get("parties", [])],
            *[{"kind": "jurisdiction", "name": j} for j in ctx.get("jurisdictions", [])],
            *[{"kind": "risk", **r} for r in ctx.get("risks", [])],
            *[{"kind": "similar_clause", **s} for s in ctx.get("similar", [])[:3]],
        ]
    answer = None
    if synthesize and hits:
        def fallback():
            best = hits[0]
            return (f"The most relevant clause is the {best['clause_type'].replace('_', ' ')} clause in "
                    f"'{best['contract_title']}' (similarity {best['score']:.2f}). "
                    f"{len(hits)} related clauses were found across "
                    f"{len({h['contract_id'] for h in hits})} contracts.")
        context = "\n\n".join(
            f"[{i + 1}] {h['contract_title']} / {h['clause_type']}: {h['text'][:700]}\nGraph: "
            + json.dumps(h["related"])[:400] for i, h in enumerate(hits)
        )
        answer = llm.generate_text(
            f"Answer the question using only the contract clauses below. Cite sources as [n].\n\n"
            f"QUESTION: {query}\n\nCLAUSES:\n{context}",
            fallback=fallback,
        )
    return {"query": query, "hits": hits, "answer": answer, "backend": store.backend}


def precedent_search(db: Session, clause_id: int | None, text: str | None, top_k: int = 5) -> dict:
    store, llm = get_graph_store(), get_llm()
    ctype, exclude = None, None
    if clause_id:
        clause = db.get(Clause, clause_id)
        if not clause:
            raise ValueError("clause not found")
        text, ctype, exclude = clause.text, clause.clause_type, clause.contract_id
    vec = llm.embed([text or ""])[0]
    hits = store.vector_search(vec, top_k, clause_type=ctype, exclude_contract=exclude)
    for h in hits:
        ctx = store.clause_context(h["clause_id"])
        h["related"] = [{"kind": "risk", **r} for r in ctx.get("risks", [])] + [
            {"kind": "contract", "title": ctx.get("contract_title"), "risk_level": ctx.get("contract_risk")}]
    return {"query": (text or "")[:200], "hits": hits, "answer": None, "backend": store.backend}


def compare_contracts(db: Session, a_id: int, b_id: int, clause_types: list[str] | None = None) -> dict:
    a, b = db.get(Contract, a_id), db.get(Contract, b_id)
    if not a or not b:
        raise ValueError("contract not found")
    llm = get_llm()
    ca = {c.clause_type: c for c in sorted(a.clauses, key=lambda c: -c.confidence)}
    cb = {c.clause_type: c for c in sorted(b.clauses, key=lambda c: -c.confidence)}
    types = clause_types or sorted(set(ca) | set(cb))
    pairs = [t for t in types if t in ca and t in cb]
    vecs = llm.embed([ca[t].text for t in pairs] + [cb[t].text for t in pairs]) if pairs else []
    ra = {r.clause_type: r for r in a.risks}
    rb = {r.clause_type: r for r in b.risks}
    rows = []
    for t in types:
        row = {"clause_type": t, "a_text": ca[t].text if t in ca else None, "b_text": cb[t].text if t in cb else None,
               "similarity": None, "differences": [], "favourable": None}
        if t in pairs:
            i = pairs.index(t)
            row["similarity"] = round(cosine(vecs[i], vecs[len(pairs) + i]), 3)
            row["differences"] = _diff_points(ca[t].text, cb[t].text)
        elif t in ca:
            row["differences"] = [f"Only present in '{a.title}'."]
        else:
            row["differences"] = [f"Only present in '{b.title}'."]
        sev = {"low": 1, "medium": 2, "high": 3, "critical": 4}
        sa, sb = sev.get(getattr(ra.get(t), "severity", ""), 0), sev.get(getattr(rb.get(t), "severity", ""), 0)
        if sa != sb:
            row["favourable"] = "a" if sa < sb else "b"
        rows.append(row)

    def fallback():
        better_a = sum(1 for r in rows if r["favourable"] == "a")
        better_b = sum(1 for r in rows if r["favourable"] == "b")
        return (f"Compared {len(rows)} clause types. '{a.title}' is more favourable on {better_a}, "
                f"'{b.title}' on {better_b}. {len(pairs)} clause types appear in both contracts.")

    narrative = llm.generate_text(
        "Compare these two contracts clause by clause for a lawyer in under 150 words.\n"
        + json.dumps([{k: (v[:400] if isinstance(v, str) else v) for k, v in r.items()} for r in rows])[:12000],
        fallback=fallback,
    )
    return {"contract_a": a, "contract_b": b, "rows": rows, "narrative": narrative}
