"""Seeds demo users and sample contracts, running the full agent pipeline on each."""
from __future__ import annotations

import logging
from pathlib import Path

from sqlalchemy import func, select

from app.database import Base, SessionLocal, engine
from app.models import Contract, User
from app.security import hash_password
from app.services.analysis import execute_run, start_run

log = logging.getLogger("cip.seed")
SEED_DIR = Path(__file__).resolve().parent.parent / "seed_data"

DEMO_USERS = [
    ("admin@cip.local", "Admin@12345", "Alex Admin", "admin"),
    ("analyst@cip.local", "Analyst@12345", "Ana Analyst", "analyst"),
    ("viewer@cip.local", "Viewer@12345", "Victor Viewer", "viewer"),
]

TITLES = {
    "01_acme_msa.txt": ("Acme - Brightwave Master Services Agreement", "msa", "Brightwave Consulting LLC"),
    "02_cloudnine_saas.txt": ("CloudNine SaaS Subscription", "saas", "CloudNine Software Ltd."),
    "03_mutual_nda.txt": ("Acme - Northstar Mutual NDA", "nda", "Northstar Robotics Corp."),
    "04_employment.txt": ("Employment Agreement - J. Rivera", "employment", "Jordan Rivera"),
    "05_supply.txt": ("Delta Components Supply Agreement", "supply", "Delta Components Pvt. Ltd."),
}


def seed() -> None:
    Base.metadata.create_all(engine)
    db = SessionLocal()
    try:
        if db.scalar(select(func.count(User.id))) == 0:
            for email, pw, name, role in DEMO_USERS:
                db.add(User(email=email, full_name=name, hashed_password=hash_password(pw), role=role))
            db.commit()
            log.info("Seeded demo users")
        if db.scalar(select(func.count(Contract.id))):
            return
        admin = db.scalar(select(User).where(User.role == "admin"))
        for path in sorted(SEED_DIR.glob("*.txt")):
            title, ctype, cp = TITLES.get(path.name, (path.stem, "unknown", ""))
            c = Contract(title=title, contract_type=ctype, counterparty=cp, text=path.read_text(), owner_id=admin.id)
            db.add(c)
            db.commit()
            run = start_run(db, c, admin.id)
            execute_run(run.id)
            log.info("Seeded and analysed %s", title)
    finally:
        db.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    seed()
