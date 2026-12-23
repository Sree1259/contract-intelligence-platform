from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8)
    full_name: str = ""


class UserOut(ORM):
    id: int
    email: str
    full_name: str
    role: str
    is_active: bool
    created_at: datetime


class MeOut(UserOut):
    permissions: list[str]


class RoleUpdate(BaseModel):
    role: str
    is_active: bool | None = None


class ContractCreate(BaseModel):
    title: str
    text: str = Field(min_length=50)
    contract_type: str = "unknown"
    counterparty: str = ""


class ClauseOut(ORM):
    id: int
    clause_type: str
    heading: str
    text: str
    position: int
    confidence: float
    attributes: dict[str, Any]


class RiskOut(ORM):
    id: int
    clause_type: str
    severity: str
    title: str
    description: str
    recommendation: str
    evidence: str
    source_agent: str


class ContractSummary(ORM):
    id: int
    title: str
    contract_type: str
    counterparty: str
    status: str
    risk_score: float | None
    risk_level: str | None
    created_at: datetime


class ContractDetail(ContractSummary):
    text: str
    summary: str | None
    metadata_json: dict[str, Any]
    clauses: list[ClauseOut]
    risks: list[RiskOut]


class RunOut(ORM):
    id: int
    contract_id: int
    status: str
    llm_provider: str
    trace: list[Any]
    result: dict[str, Any]
    error: str | None
    started_at: datetime
    finished_at: datetime | None


class SearchRequest(BaseModel):
    query: str = Field(min_length=2)
    top_k: int = 8
    clause_type: str | None = None


class SearchHit(BaseModel):
    clause_id: int
    contract_id: int
    contract_title: str
    clause_type: str
    heading: str
    text: str
    score: float
    related: list[dict[str, Any]] = []


class SearchResponse(BaseModel):
    query: str
    hits: list[SearchHit]
    answer: str | None = None
    backend: str


class PrecedentRequest(BaseModel):
    clause_id: int | None = None
    text: str | None = None
    top_k: int = 5


class CompareRequest(BaseModel):
    contract_a: int
    contract_b: int
    clause_types: list[str] | None = None


class CompareRow(BaseModel):
    clause_type: str
    a_text: str | None
    b_text: str | None
    similarity: float | None
    differences: list[str]
    favourable: str | None


class CompareResponse(BaseModel):
    contract_a: ContractSummary
    contract_b: ContractSummary
    rows: list[CompareRow]
    narrative: str
