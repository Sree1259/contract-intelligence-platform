import os
import time

os.environ.setdefault("DATABASE_URL", "sqlite:////tmp/cip_test.db")
os.environ.setdefault("NEO4J_ENABLED", "false")
os.environ.setdefault("SEED_ON_STARTUP", "false")
os.environ.setdefault("LLM_PROVIDER", "mock")

if os.path.exists("/tmp/cip_test.db"):
    os.remove("/tmp/cip_test.db")

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.seed import seed  # noqa: E402


def login(c, email, pw):
    r = c.post("/api/auth/login", data={"username": email, "password": pw})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_end_to_end():
    with TestClient(app) as c:
        seed()
        admin = login(c, "admin@cip.local", "Admin@12345")
        viewer = login(c, "viewer@cip.local", "Viewer@12345")

        assert c.get("/api/health").json()["status"] == "ok"
        assert c.get("/api/contracts").status_code == 401
        me = c.get("/api/auth/me", headers=viewer).json()
        assert "analysis:run" not in me["permissions"]

        contracts = c.get("/api/contracts", headers=viewer).json()
        assert len(contracts) == 5 and all(x["status"] == "analyzed" for x in contracts)

        detail = c.get(f"/api/contracts/{contracts[-1]['id']}", headers=viewer).json()
        assert detail["clauses"]

        # RBAC: viewer cannot run analysis or create contracts
        assert c.post(f"/api/contracts/{detail['id']}/analyze", headers=viewer).status_code == 403
        assert c.get("/api/users", headers=viewer).status_code == 403

        text = open("seed_data/02_cloudnine_saas.txt").read()
        r = c.post("/api/contracts", json={"title": "Test SaaS", "text": text}, headers=admin)
        assert r.status_code == 201
        cid = r.json()["id"]
        for _ in range(50):
            if c.get(f"/api/contracts/{cid}", headers=admin).json()["status"] == "analyzed":
                break
            time.sleep(0.2)
        d = c.get(f"/api/contracts/{cid}", headers=admin).json()
        assert d["status"] == "analyzed" and d["risk_level"] in ("high", "critical")
        runs = c.get(f"/api/contracts/{cid}/runs", headers=admin).json()
        agents = {t["agent"] for t in runs[0]["trace"]}
        assert len(agents) >= 12

        s = c.post("/api/search", json={"query": "limitation of liability cap", "top_k": 5}, headers=viewer).json()
        assert s["hits"] and s["answer"]
        p = c.post("/api/precedents", json={"clause_id": d["clauses"][0]["id"]}, headers=viewer)
        assert p.status_code == 200
        cmp = c.post("/api/compare", json={"contract_a": contracts[0]["id"], "contract_b": cid}, headers=viewer)
        assert cmp.status_code == 200 and cmp.json()["rows"]
        assert c.get("/api/agents", headers=viewer).json()["agents"]
