# Contract Intelligence Platform

A contract-review platform that runs **13 specialised AI agents in LangGraph** (supervisor orchestration,
ReAct-style planning, self-reflection) for clause extraction and risk assessment, with **GraphRAG on Neo4j**
(vector embeddings + knowledge graph + Google Gemini) for semantic search, precedent search and clause comparison.
The app is **FastAPI + PostgreSQL** (REST, JWT auth, RBAC) with a **React + TypeScript + Vite** frontend.

It runs **without a Gemini key**: a deterministic mock LLM and local hashing embeddings take over, so every
feature works offline. Add `GOOGLE_API_KEY` to switch to Gemini.

---

## 1. Quick start (Docker, recommended)

Requirements: Docker Desktop (or Docker Engine + Compose v2).

```bash
cp .env.example .env          # optionally paste your GOOGLE_API_KEY
docker compose up --build
```

Then open:

| Service | URL |
|---|---|
| Web app | https://supreme-space-dollop-qgv44r99rv3xv47-3000.app.github.dev/ |
| API docs (Swagger) | http://localhost:8000/docs |
| Neo4j browser | http://localhost:7474 (user `neo4j`, password `cip-neo4j-pass`) |

On first start the backend creates the tables, seeds three demo users and five sample contracts, and runs the
full agent pipeline on each (takes a few seconds with the mock LLM, about a minute with Gemini).

| Role | Email | Password | Can |
|---|---|---|---|
| admin | admin@cip.local | Admin@12345 | everything, incl. user/role management, delete, reindex |
| analyst | analyst@cip.local | Analyst@12345 | read, upload, run agents, search |
| viewer | viewer@cip.local | Viewer@12345 | read and search |

Reset everything: `docker compose down -v`.

## 2. Run locally without Docker for the app code

You still need PostgreSQL and Neo4j. Easiest is to start only those from compose:

```bash
docker compose up -d postgres neo4j
```

Backend (Python 3.11+):

```bash
cd backend
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp ../.env.example .env                                # optional: add GOOGLE_API_KEY
uvicorn app.main:app --reload --port 8000
```

Frontend (Node 20+):

```bash
cd frontend
npm install
npm run dev            # http://localhost:5173 (proxies /api to localhost:8000)
```

No Postgres/Neo4j at all? For a quick try:
`DATABASE_URL=sqlite:///./cip.db NEO4J_ENABLED=false uvicorn app.main:app --reload`
uses SQLite and an in-memory graph store with the same interface.

Tests: `cd backend && pytest -q` (uses SQLite + in-memory graph + mock LLM).

## 3. Architecture

```
React/TS/Vite ──/api──▶ FastAPI ──▶ PostgreSQL (users, contracts, clauses, risks, runs, audit log)
                          │
                          ├─▶ LangGraph supervisor ──▶ 12 specialist agents + graph builder
                          │          │                         │
                          │          └── Gemini (or mock) ◀────┘
                          └─▶ GraphRAG ──▶ Neo4j (knowledge graph + native vector index)
```

### Agents (`backend/app/agents/`)

The **supervisor** (`supervisor.py`) builds a dependency-aware plan, routes to the next eligible agent (Gemini picks
among eligible agents when a key is configured) and **re-plans** when the reflection critic asks for revisions:
the requested agent and everything downstream of it are re-run (bounded by `MAX_REFLECTION_ROUNDS`).

| # | Agent | What it does |
|---|---|---|
| 1 | document_parser | Splits the contract into numbered sections |
| 2 | metadata_extractor | Contract type, parties, effective date, term, governing law |
| 3 | clause_extractor | **ReAct** loop (`react.py`): Thought → Action (list_sections / read_section / keyword_search / record_clause) → Observation |
| 4 | clause_classifier | Verifies types, de-duplicates, extracts attributes (caps, notice days, durations) |
| 5 | obligation_extractor | Obligations and prohibitions with obligor and deadline |
| 6 | risk_assessor | Rule-based + Gemini risk findings, then a **self-reflection** pass that drops ungrounded findings |
| 7 | compliance_checker | Company playbook: required clauses per contract type, approved governing law |
| 8 | precedent_retriever | **GraphRAG**: Neo4j vector search for similar clauses in other contracts + graph context |
| 9 | clause_comparator | Similarity/deviation against standard clause language and the closest precedent |
| 10 | negotiation_advisor | Redlines and fallback positions for material risks |
| 11 | reflection_critic | **Self-reflection** over the whole analysis; sends work back (e.g. missed clauses) |
| 12 | summarizer | Risk score (0–100), risk level and executive summary |
| 13 | graph_builder | Persists to PostgreSQL and writes the contract into the Neo4j knowledge graph |

Every agent has a Gemini path and a deterministic heuristic path; Gemini errors fall back automatically.
The full step-by-step trace of each run is stored and shown on the contract's **Agent trace** tab.
Sample contract 2 (CloudNine SaaS) deliberately triggers a reflection round.

### GraphRAG (`backend/app/graphrag/`)

Graph schema:

```
(:Contract)-[:HAS_CLAUSE]->(:Clause {embedding})-[:OF_TYPE]->(:ClauseType)
(:Contract)-[:WITH_PARTY]->(:Party)      (:Contract)-[:GOVERNED_BY]->(:Jurisdiction)
(:Clause)-[:HAS_RISK]->(:Risk)           (:Clause)-[:SIMILAR_TO {score}]-(:Clause)
```

* **Semantic search**: embed the query → `db.index.vector.queryNodes('clause_embedding', …)` → expand each hit
  with parties, jurisdiction, risks and SIMILAR_TO neighbours → Gemini writes a cited answer.
* **Precedent search**: same-type clauses from *other* contracts, with their risk context.
* **Clause comparison**: side-by-side by clause type with embedding similarity, term differences and which side is
  more favourable.

Try in the Neo4j browser: `MATCH p=(c:Contract)-[:HAS_CLAUSE]->(:Clause)-[:SIMILAR_TO]-(:Clause) RETURN p LIMIT 50`

### Auth & RBAC (`backend/app/security.py`)

JWT bearer tokens (`/api/auth/login`), bcrypt password hashing, permission-based dependencies
(`require_permission("analysis:run")`). The first self-registered user becomes admin; others start as viewer.
Admins change roles on the **Users & roles** page. Logins and changes go to an audit log.

## 4. REST API (selection)

| Method | Path | Permission |
|---|---|---|
| POST | /api/auth/register, /api/auth/login | public |
| GET | /api/auth/me | any user |
| GET/POST | /api/contracts | contracts:read / contracts:write |
| POST | /api/contracts/upload (.txt/.pdf) | contracts:write |
| GET/DELETE | /api/contracts/{id} | contracts:read / contracts:delete |
| POST | /api/contracts/{id}/analyze | analysis:run |
| GET | /api/contracts/{id}/runs, /graph | contracts:read |
| POST | /api/search, /api/precedents, /api/compare | search:use |
| GET | /api/graph/stats, /api/agents | search:use / contracts:read |
| POST | /api/graph/reindex | users:manage |
| GET/PATCH | /api/users, /api/users/{id} | users:read / users:manage |

## 5. Configuration (`.env`)

| Variable | Default | Notes |
|---|---|---|
| GOOGLE_API_KEY | empty | Empty = mock LLM. Get one at https://aistudio.google.com/apikey |
| GEMINI_MODEL | gemini-2.5-flash | Any Gemini text model |
| GEMINI_EMBEDDING_MODEL | gemini-embedding-001 | Output is truncated to 768 dims |
| LLM_PROVIDER | auto | auto / gemini / mock |
| JWT_SECRET | dev value | **Change in production** |
| SEED_ON_STARTUP | true | Seeds users + sample contracts if the DB is empty |

If you switch between mock and Gemini after seeding, embeddings in Neo4j were made by the other model:
run `docker compose down -v && docker compose up --build` (or call `POST /api/graph/reindex` as admin and re-run
analysis) so vectors are comparable.

## 6. Project layout

```
backend/
  app/main.py              FastAPI app, startup seeding
  app/security.py          JWT + RBAC
  app/models.py            SQLAlchemy models
  app/routers/             auth, users, contracts, search (GraphRAG)
  app/agents/              state, taxonomy/playbook, ReAct executor, specialists, supervisor, LangGraph wiring
  app/graphrag/            Neo4j + in-memory stores, retriever (search/precedents/compare)
  app/llm/provider.py      Gemini client + mock LLM/embeddings
  app/services/            run execution, persistence
  seed_data/               5 sample contracts (MSA, SaaS, NDA, employment, supply)
  tests/test_api.py        end-to-end API test
frontend/
  src/pages/               Login, Dashboard, ContractDetail, Search, Compare, Agents, Admin
  src/api/client.ts        typed API client
docker-compose.yml         postgres, neo4j, backend, frontend (nginx)
```
