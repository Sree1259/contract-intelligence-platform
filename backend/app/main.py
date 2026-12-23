import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.database import Base, engine
from app.graphrag.store import get_graph_store
from app.llm.provider import get_llm
from app.routers import auth, contracts, search, users

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("neo4j.notifications").setLevel(logging.ERROR)
log = logging.getLogger("cip")
settings = get_settings()


def _bootstrap():
    from app.seed import seed
    from app.services.persistence import reindex_all

    try:
        if settings.seed_on_startup:
            seed()
        if get_graph_store().backend == "in-memory":
            log.info("Re-indexing contracts into in-memory graph: %s", reindex_all())
    except Exception:
        log.exception("Bootstrap failed")


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(engine)
    log.info("LLM provider: %s | graph store: %s", get_llm().name, get_graph_store().backend)
    threading.Thread(target=_bootstrap, daemon=True).start()
    yield


app = FastAPI(title=settings.app_name, version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
    allow_credentials=True, allow_methods=["*"], allow_headers=["*"],
)
for r in (auth.router, users.router, contracts.router, search.router):
    app.include_router(r)


@app.get("/api/health")
def health():
    return {"status": "ok", "llm": get_llm().name, "graph": get_graph_store().backend}
