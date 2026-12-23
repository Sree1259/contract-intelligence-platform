import io

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.graphrag.store import get_graph_store
from app.models import AnalysisRun, AuditLog, Contract, User
from app.schemas import ContractCreate, ContractDetail, ContractSummary, RunOut
from app.security import require_permission
from app.services.analysis import execute_run, start_run

router = APIRouter(prefix="/api/contracts", tags=["contracts"])


def _get(db: Session, cid: int) -> Contract:
    c = db.get(Contract, cid)
    if not c:
        raise HTTPException(404, "Contract not found")
    return c


@router.get("", response_model=list[ContractSummary])
def list_contracts(db: Session = Depends(get_db), _: User = Depends(require_permission("contracts:read"))):
    return db.scalars(select(Contract).order_by(Contract.created_at.desc())).all()


@router.post("", response_model=ContractSummary, status_code=201)
def create_contract(body: ContractCreate, background: BackgroundTasks, analyze: bool = True,
                    db: Session = Depends(get_db), user: User = Depends(require_permission("contracts:write"))):
    c = Contract(title=body.title, text=body.text, contract_type=body.contract_type,
                 counterparty=body.counterparty, owner_id=user.id)
    db.add(c)
    db.add(AuditLog(user_id=user.id, action="create_contract", resource=body.title[:120]))
    db.commit()
    db.refresh(c)
    if analyze:
        run = start_run(db, c, user.id)
        background.add_task(execute_run, run.id)
    return c


@router.post("/upload", response_model=ContractSummary, status_code=201)
async def upload_contract(background: BackgroundTasks, file: UploadFile = File(...), title: str = Form(""),
                          db: Session = Depends(get_db), user: User = Depends(require_permission("contracts:write"))):
    raw = await file.read()
    name = (file.filename or "contract").lower()
    if name.endswith(".pdf"):
        from pypdf import PdfReader

        text = "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(raw)).pages)
    else:
        text = raw.decode("utf-8", errors="ignore")
    if len(text.strip()) < 50:
        raise HTTPException(400, "Could not extract enough text from the file")
    body = ContractCreate(title=title or file.filename or "Uploaded contract", text=text)
    return create_contract(body, background, True, db, user)


@router.get("/{cid}", response_model=ContractDetail)
def get_contract(cid: int, db: Session = Depends(get_db), _: User = Depends(require_permission("contracts:read"))):
    c = _get(db, cid)
    c.clauses.sort(key=lambda x: x.position)
    return c


@router.delete("/{cid}", status_code=204)
def delete_contract(cid: int, db: Session = Depends(get_db),
                    user: User = Depends(require_permission("contracts:delete"))):
    c = _get(db, cid)
    get_graph_store().delete_contract(cid)
    db.add(AuditLog(user_id=user.id, action="delete_contract", resource=f"contract:{cid}"))
    db.delete(c)
    db.commit()


@router.post("/{cid}/analyze", response_model=RunOut, status_code=202)
def analyze(cid: int, background: BackgroundTasks, db: Session = Depends(get_db),
            user: User = Depends(require_permission("analysis:run"))):
    c = _get(db, cid)
    run = start_run(db, c, user.id)
    background.add_task(execute_run, run.id)
    return run


@router.get("/{cid}/runs", response_model=list[RunOut])
def runs(cid: int, db: Session = Depends(get_db), _: User = Depends(require_permission("contracts:read"))):
    return db.scalars(select(AnalysisRun).where(AnalysisRun.contract_id == cid)
                      .order_by(AnalysisRun.id.desc())).all()


@router.get("/{cid}/graph")
def contract_graph(cid: int, _: User = Depends(require_permission("contracts:read"))):
    return get_graph_store().graph_for_contract(cid)
