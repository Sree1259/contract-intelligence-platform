from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.agents.graph import graph_mermaid
from app.agents.supervisor import DEPENDENCIES
from app.database import get_db
from app.graphrag import retriever
from app.graphrag.store import get_graph_store
from app.llm.provider import get_llm
from app.models import User
from app.schemas import CompareRequest, CompareResponse, PrecedentRequest, SearchRequest, SearchResponse
from app.security import require_permission
from app.services.persistence import reindex_all

router = APIRouter(prefix="/api", tags=["graphrag"])


@router.post("/search", response_model=SearchResponse)
def search(body: SearchRequest, _: User = Depends(require_permission("search:use"))):
    return retriever.semantic_search(body.query, body.top_k, body.clause_type)


@router.post("/precedents", response_model=SearchResponse)
def precedents(body: PrecedentRequest, db: Session = Depends(get_db),
               _: User = Depends(require_permission("search:use"))):
    if not body.clause_id and not body.text:
        raise HTTPException(400, "Provide clause_id or text")
    try:
        return retriever.precedent_search(db, body.clause_id, body.text, body.top_k)
    except ValueError as e:
        raise HTTPException(404, str(e))


@router.post("/compare", response_model=CompareResponse)
def compare(body: CompareRequest, db: Session = Depends(get_db),
            _: User = Depends(require_permission("search:use"))):
    try:
        return retriever.compare_contracts(db, body.contract_a, body.contract_b, body.clause_types)
    except ValueError as e:
        raise HTTPException(404, str(e))


@router.get("/graph/stats")
def graph_stats(_: User = Depends(require_permission("search:use"))):
    return get_graph_store().stats()


@router.post("/graph/reindex")
def graph_reindex(_: User = Depends(require_permission("users:manage"))):
    return reindex_all()


@router.get("/agents")
def agents(_: User = Depends(require_permission("contracts:read"))):
    return {"llm_provider": get_llm().name, "agents": [{"name": n, "depends_on": d} for n, d in DEPENDENCIES.items()],
            "supervisor": "supervisor", "mermaid": graph_mermaid()}
