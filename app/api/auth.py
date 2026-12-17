import sqlalchemy as sa
from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app import auth, dto
from app.db import get_db, sessions
from app.errors import APIError

router = APIRouter(tags=["auth"])


@router.post("/auth/login", response_model=dto.Session)
def login(body: dto.LoginInput, db: Session = Depends(get_db)):
    return auth.login(db, body.identifier, body.password)


@router.post("/auth/refresh", response_model=dto.Session)
def refresh(body: dto.RefreshInput, db: Session = Depends(get_db)):
    return auth.refresh_session(db, body.refresh_token)


@router.post("/auth/logout", status_code=204)
def logout(
    body: dto.RefreshInput,
    principal: auth.Principal = Depends(auth.current_principal),
    db: Session = Depends(get_db),
):
    target = (
        db.execute(sa.select(sessions).where(sessions.c.refresh_hash == auth.digest(body.refresh_token)))
        .mappings()
        .first()
    )
    if not target:
        raise auth.unauthenticated()
    if target["user_id"] != principal.user["id"]:
        raise APIError(403, "FORBIDDEN", "Нет доступа к сессии")
    db.execute(sa.update(sessions).where(sessions.c.id == target["id"]).values(revoked_at=auth.now()))
    db.commit()
    return Response(status_code=204)
