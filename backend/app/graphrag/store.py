"""Knowledge-graph store for GraphRAG.

Graph schema (Neo4j):
  (:Contract {id, title, contract_type, risk_level})
  (:Contract)-[:HAS_CLAUSE]->(:Clause {id, contract_id, clause_type, heading, text, embedding})
  (:Clause)-[:OF_TYPE]->(:ClauseType {name})
  (:Contract)-[:WITH_PARTY]->(:Party {name})
  (:Contract)-[:GOVERNED_BY]->(:Jurisdiction {name})
  (:Clause)-[:HAS_RISK]->(:Risk {title, severity})
  (:Clause)-[:SIMILAR_TO {score}]->(:Clause)      # cross-contract precedent links
A native Neo4j vector index (`clause_embedding`) powers semantic search.

If Neo4j is unreachable an in-memory implementation with the same interface is
used so the API still works (useful for tests and local dev without Docker).
"""
from __future__ import annotations

import logging
import threading
from typing import Any, Protocol

from app.config import get_settings
from app.llm.provider import cosine

log = logging.getLogger(__name__)


class GraphStore(Protocol):
    backend: str

    def upsert_contract(self, contract: dict, clauses: list[dict], parties: list[str],
                        jurisdiction: str | None, risks: list[dict]) -> None: ...
    def delete_contract(self, contract_id: int) -> None: ...
    def vector_search(self, embedding: list[float], k: int, clause_type: str | None = None,
                      exclude_contract: int | None = None) -> list[dict]: ...
    def clause_context(self, clause_id: int) -> dict: ...
    def link_similar(self, contract_id: int, threshold: float = 0.55, per_clause: int = 3) -> int: ...
    def stats(self) -> dict: ...
    def graph_for_contract(self, contract_id: int) -> dict: ...


# ====================================================================== Neo4j
class Neo4jGraphStore:
    backend = "neo4j"

    def __init__(self, uri: str, user: str, password: str, dim: int) -> None:
        from neo4j import GraphDatabase

        self.driver = GraphDatabase.driver(uri, auth=(user, password))
        self.driver.verify_connectivity()
        self.dim = dim
        self._init_schema()

    def _run(self, query: str, **params) -> list[dict]:
        with self.driver.session() as s:
            return [r.data() for r in s.run(query, **params)]

    def _init_schema(self) -> None:
        self._run("CREATE CONSTRAINT contract_id IF NOT EXISTS FOR (c:Contract) REQUIRE c.id IS UNIQUE")
        self._run("CREATE CONSTRAINT clause_id IF NOT EXISTS FOR (c:Clause) REQUIRE c.id IS UNIQUE")
        self._run("CREATE CONSTRAINT party_name IF NOT EXISTS FOR (p:Party) REQUIRE p.name IS UNIQUE")
        self._run("CREATE CONSTRAINT ctype_name IF NOT EXISTS FOR (t:ClauseType) REQUIRE t.name IS UNIQUE")
        self._run(
            "CREATE VECTOR INDEX clause_embedding IF NOT EXISTS FOR (c:Clause) ON c.embedding "
            "OPTIONS {indexConfig: {`vector.dimensions`: $dim, `vector.similarity_function`: 'cosine'}}",
            dim=self.dim,
        )

    def upsert_contract(self, contract, clauses, parties, jurisdiction, risks):
        cid = contract["id"]
        self.delete_contract(cid)
        self._run(
            "MERGE (c:Contract {id:$id}) SET c.title=$title, c.contract_type=$contract_type, "
            "c.risk_level=$risk_level, c.risk_score=$risk_score",
            id=cid, title=contract["title"], contract_type=contract.get("contract_type", "unknown"),
            risk_level=contract.get("risk_level"), risk_score=contract.get("risk_score"),
        )
        self._run(
            """
            UNWIND $clauses AS cl
            MATCH (c:Contract {id:$cid})
            MERGE (n:Clause {id: cl.id})
            SET n.contract_id=$cid, n.clause_type=cl.clause_type, n.heading=cl.heading, n.text=cl.text
            WITH c, n, cl
            CALL db.create.setNodeVectorProperty(n, 'embedding', cl.embedding)
            MERGE (c)-[:HAS_CLAUSE]->(n)
            MERGE (t:ClauseType {name: cl.clause_type})
            MERGE (n)-[:OF_TYPE]->(t)
            """,
            cid=cid, clauses=clauses,
        )
        for p in parties:
            self._run("MATCH (c:Contract {id:$cid}) MERGE (p:Party {name:$name}) MERGE (c)-[:WITH_PARTY]->(p)",
                      cid=cid, name=p)
        if jurisdiction:
            self._run("MATCH (c:Contract {id:$cid}) MERGE (j:Jurisdiction {name:$name}) MERGE (c)-[:GOVERNED_BY]->(j)",
                      cid=cid, name=jurisdiction)
        for r in risks:
            self._run(
                """
                MATCH (c:Contract {id:$cid})-[:HAS_CLAUSE]->(n:Clause {clause_type:$ctype})
                WITH n LIMIT 1
                CREATE (r:Risk {contract_id:$cid, title:$title, severity:$severity})
                MERGE (n)-[:HAS_RISK]->(r)
                """,
                cid=cid, ctype=r["clause_type"], title=r["title"], severity=r["severity"],
            )

    def delete_contract(self, contract_id):
        self._run("MATCH (r:Risk {contract_id:$id}) DETACH DELETE r", id=contract_id)
        self._run("MATCH (n:Clause {contract_id:$id}) DETACH DELETE n", id=contract_id)
        self._run("MATCH (c:Contract {id:$id}) DETACH DELETE c", id=contract_id)

    def vector_search(self, embedding, k, clause_type=None, exclude_contract=None):
        rows = self._run(
            """
            CALL db.index.vector.queryNodes('clause_embedding', $fetch, $vec) YIELD node, score
            WHERE ($ctype IS NULL OR node.clause_type = $ctype)
              AND ($excl IS NULL OR node.contract_id <> $excl)
            MATCH (c:Contract)-[:HAS_CLAUSE]->(node)
            RETURN node.id AS clause_id, node.contract_id AS contract_id, c.title AS contract_title,
                   node.clause_type AS clause_type, node.heading AS heading, node.text AS text, score
            ORDER BY score DESC LIMIT $k
            """,
            fetch=max(k * 5, 25), vec=embedding, ctype=clause_type, excl=exclude_contract, k=k,
        )
        return rows

    def clause_context(self, clause_id):
        rows = self._run(
            """
            MATCH (c:Contract)-[:HAS_CLAUSE]->(n:Clause {id:$id})
            OPTIONAL MATCH (c)-[:WITH_PARTY]->(p:Party)
            OPTIONAL MATCH (c)-[:GOVERNED_BY]->(j:Jurisdiction)
            OPTIONAL MATCH (n)-[:HAS_RISK]->(r:Risk)
            OPTIONAL MATCH (n)-[s:SIMILAR_TO]-(m:Clause)<-[:HAS_CLAUSE]-(mc:Contract)
            RETURN c.title AS contract_title, c.risk_level AS contract_risk,
                   collect(DISTINCT p.name) AS parties, collect(DISTINCT j.name) AS jurisdictions,
                   collect(DISTINCT {title:r.title, severity:r.severity}) AS risks,
                   collect(DISTINCT {clause_id:m.id, contract_id:mc.id, contract_title:mc.title, score:s.score}) AS similar
            """,
            id=clause_id,
        )
        if not rows:
            return {}
        row = rows[0]
        row["risks"] = [r for r in row["risks"] if r.get("title")]
        row["similar"] = [s for s in row["similar"] if s.get("clause_id") is not None]
        return row

    def link_similar(self, contract_id, threshold=0.55, per_clause=3):
        rows = self._run(
            """
            MATCH (n:Clause {contract_id:$cid})
            CALL db.index.vector.queryNodes('clause_embedding', $fetch, n.embedding) YIELD node, score
            WITH n, node, score
            WHERE node.contract_id <> $cid AND node.clause_type = n.clause_type AND score >= $th
            WITH n, node, score ORDER BY score DESC
            WITH n, collect({node:node, score:score})[0..$per] AS top
            UNWIND top AS t
            WITH n, t.node AS m, t.score AS score
            MERGE (n)-[s:SIMILAR_TO]->(m) SET s.score = score
            RETURN count(*) AS links
            """,
            cid=contract_id, fetch=30, th=threshold, per=per_clause,
        )
        return rows[0]["links"] if rows else 0

    def stats(self):
        rows = self._run(
            """
            CALL { MATCH (c:Contract) RETURN count(c) AS contracts }
            CALL { MATCH (c:Clause) RETURN count(c) AS clauses }
            CALL { MATCH (p:Party) RETURN count(p) AS parties }
            CALL { MATCH ()-[s:SIMILAR_TO]->() RETURN count(s) AS similar_links }
            RETURN contracts, clauses, parties, similar_links
            """
        )
        return {"backend": self.backend, **(rows[0] if rows else {})}

    def graph_for_contract(self, contract_id):
        rows = self._run(
            """
            MATCH (c:Contract {id:$id})
            OPTIONAL MATCH (c)-[:HAS_CLAUSE]->(n:Clause)
            OPTIONAL MATCH (c)-[:WITH_PARTY]->(p:Party)
            OPTIONAL MATCH (c)-[:GOVERNED_BY]->(j:Jurisdiction)
            OPTIONAL MATCH (n)-[s:SIMILAR_TO]-(m:Clause)<-[:HAS_CLAUSE]-(mc:Contract)
            RETURN c.title AS title,
                   collect(DISTINCT {id:n.id, type:n.clause_type}) AS clauses,
                   collect(DISTINCT p.name) AS parties, collect(DISTINCT j.name) AS jurisdictions,
                   collect(DISTINCT {from:n.id, to:m.id, contract_id:mc.id, contract_title:mc.title, score:s.score}) AS similar
            """,
            id=contract_id,
        )
        if not rows:
            return {}
        r = rows[0]
        r["similar"] = [s for s in r["similar"] if s.get("to") is not None]
        r["clauses"] = [c for c in r["clauses"] if c.get("id") is not None]
        return r


# ================================================================== In-memory
class InMemoryGraphStore:
    backend = "in-memory"

    def __init__(self) -> None:
        self.contracts: dict[int, dict] = {}
        self.clauses: dict[int, dict] = {}
        self.similar: dict[int, list[tuple[int, float]]] = {}
        self.lock = threading.Lock()

    def upsert_contract(self, contract, clauses, parties, jurisdiction, risks):
        with self.lock:
            self._delete(contract["id"])
            self.contracts[contract["id"]] = {**contract, "parties": parties, "jurisdiction": jurisdiction}
            for cl in clauses:
                cl_risks = [r for r in risks if r["clause_type"] == cl["clause_type"]]
                self.clauses[cl["id"]] = {**cl, "contract_id": contract["id"], "risks": cl_risks}

    def _delete(self, contract_id):
        self.contracts.pop(contract_id, None)
        for cid in [k for k, v in self.clauses.items() if v["contract_id"] == contract_id]:
            self.clauses.pop(cid)
            self.similar.pop(cid, None)
        for k in self.similar:
            self.similar[k] = [(o, s) for o, s in self.similar[k] if o in self.clauses]

    def delete_contract(self, contract_id):
        with self.lock:
            self._delete(contract_id)

    def vector_search(self, embedding, k, clause_type=None, exclude_contract=None):
        scored = []
        for cl in self.clauses.values():
            if clause_type and cl["clause_type"] != clause_type:
                continue
            if exclude_contract is not None and cl["contract_id"] == exclude_contract:
                continue
            scored.append((cosine(embedding, cl["embedding"]), cl))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [
            {
                "clause_id": cl["id"], "contract_id": cl["contract_id"],
                "contract_title": self.contracts.get(cl["contract_id"], {}).get("title", ""),
                "clause_type": cl["clause_type"], "heading": cl["heading"], "text": cl["text"], "score": s,
            }
            for s, cl in scored[:k]
        ]

    def clause_context(self, clause_id):
        cl = self.clauses.get(clause_id)
        if not cl:
            return {}
        c = self.contracts.get(cl["contract_id"], {})
        sims = []
        for other, score in self.similar.get(clause_id, []):
            o = self.clauses.get(other)
            if o:
                sims.append({"clause_id": other, "contract_id": o["contract_id"],
                             "contract_title": self.contracts.get(o["contract_id"], {}).get("title"),
                             "score": score})
        return {
            "contract_title": c.get("title"), "contract_risk": c.get("risk_level"),
            "parties": c.get("parties", []),
            "jurisdictions": [c["jurisdiction"]] if c.get("jurisdiction") else [],
            "risks": [{"title": r["title"], "severity": r["severity"]} for r in cl.get("risks", [])],
            "similar": sims,
        }

    def link_similar(self, contract_id, threshold=0.55, per_clause=3):
        links = 0
        for cl in [c for c in self.clauses.values() if c["contract_id"] == contract_id]:
            hits = self.vector_search(cl["embedding"], per_clause, cl["clause_type"], contract_id)
            for h in hits:
                if h["score"] >= threshold:
                    self.similar.setdefault(cl["id"], []).append((h["clause_id"], h["score"]))
                    self.similar.setdefault(h["clause_id"], []).append((cl["id"], h["score"]))
                    links += 1
        return links

    def stats(self):
        parties = {p for c in self.contracts.values() for p in c.get("parties", [])}
        return {"backend": self.backend, "contracts": len(self.contracts), "clauses": len(self.clauses),
                "parties": len(parties), "similar_links": sum(len(v) for v in self.similar.values()) // 2}

    def graph_for_contract(self, contract_id):
        c = self.contracts.get(contract_id)
        if not c:
            return {}
        cls = [v for v in self.clauses.values() if v["contract_id"] == contract_id]
        sims = []
        for cl in cls:
            for other, score in self.similar.get(cl["id"], []):
                o = self.clauses.get(other)
                if o:
                    sims.append({"from": cl["id"], "to": other, "contract_id": o["contract_id"],
                                 "contract_title": self.contracts.get(o["contract_id"], {}).get("title"),
                                 "score": score})
        return {"title": c["title"], "clauses": [{"id": x["id"], "type": x["clause_type"]} for x in cls],
                "parties": c.get("parties", []),
                "jurisdictions": [c["jurisdiction"]] if c.get("jurisdiction") else [], "similar": sims}


_store: GraphStore | None = None
_lock = threading.Lock()


def get_graph_store() -> GraphStore:
    global _store
    with _lock:
        if _store is None:
            s = get_settings()
            if s.neo4j_enabled:
                try:
                    _store = Neo4jGraphStore(s.neo4j_uri, s.neo4j_user, s.neo4j_password, s.embedding_dim)
                    log.info("GraphRAG: connected to Neo4j at %s", s.neo4j_uri)
                except Exception as exc:
                    log.warning("GraphRAG: Neo4j unavailable (%s); using in-memory graph store", exc)
            if _store is None:
                _store = InMemoryGraphStore()
        return _store
