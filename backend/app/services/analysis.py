"""Runs the multi-agent workflow for a contract and records the run."""
from __future__ import annotations

import logging
import traceback
from datetime import datetime, timezone

from app.agents.graph import run_contract_analysis
from app.database import SessionLocal
from app.llm.provider import get_llm
from app.models import AnalysisRun, Contract

log = logging.getLogger(__name__)


def start_run(db, contract: Contract, user_id: int | None) -> AnalysisRun:
    run = AnalysisRun(contract_id=contract.id, status="queued", llm_provider=get_llm().name, triggered_by=user_id)
    contract.status = "analyzing"
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


def execute_run(run_id: int) -> None:
    db = SessionLocal()
    try:
        run = db.get(AnalysisRun, run_id)
        contract = db.get(Contract, run.contract_id)
        run.status = "running"
        db.commit()
        title, text, cid = contract.title, contract.text, contract.id
    finally:
        db.close()

    try:
        final = run_contract_analysis(cid, title, text)
        result = {
            "risk_score": final.get("risk_score"), "risk_level": final.get("risk_level"),
            "clauses": len(final.get("clauses", [])), "risks": len(final.get("risks", [])),
            "reflection_rounds": final.get("reflection_round", 0), "critique": final.get("critique", []),
            "persisted": final.get("persisted", {}),
        }
        status, error, trace = "completed", None, final.get("trace", [])
    except Exception as exc:
        log.exception("analysis failed")
        status, error, trace, result = "failed", f"{exc}\n{traceback.format_exc()[-2000:]}", [], {}

    db = SessionLocal()
    try:
        run = db.get(AnalysisRun, run_id)
        run.status, run.error, run.trace, run.result = status, error, trace, result
        run.finished_at = datetime.now(timezone.utc)
        if status == "failed":
            db.get(Contract, run.contract_id).status = "failed"
        db.commit()
    finally:
        db.close()
