from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AuditLog, User
from app.schemas import RoleUpdate, UserOut
from app.security import ROLE_PERMISSIONS, ROLES, require_permission

router = APIRouter(prefix="/api/users", tags=["users"])


@router.get("", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db), _: User = Depends(require_permission("users:read"))):
    return db.scalars(select(User).order_by(User.id)).all()


@router.get("/roles")
def roles(_: User = Depends(require_permission("users:read"))):
    return {r: sorted(p) for r, p in ROLE_PERMISSIONS.items()}


@router.patch("/{user_id}", response_model=UserOut)
def update_user(user_id: int, body: RoleUpdate, db: Session = Depends(get_db),
                admin: User = Depends(require_permission("users:manage"))):
    if body.role not in ROLES:
        raise HTTPException(400, f"Role must be one of {ROLES}")
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(404, "User not found")
    if user.id == admin.id and body.role != "admin":
        raise HTTPException(400, "You cannot demote yourself")
    user.role = body.role
    if body.is_active is not None:
        user.is_active = body.is_active
    db.add(AuditLog(user_id=admin.id, action="update_user", resource=f"user:{user.id}:{body.role}"))
    db.commit()
    return user


@router.get("/audit")
def audit(db: Session = Depends(get_db), _: User = Depends(require_permission("audit:read"))):
    rows = db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(200)).all()
    return [{"id": r.id, "user_id": r.user_id, "action": r.action, "resource": r.resource,
             "created_at": r.created_at} for r in rows]
