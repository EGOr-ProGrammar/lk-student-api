import sqlalchemy as sa
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app import auth, dto
from app.db import get_db, groups

router = APIRouter(tags=["profile"])


@router.get("/me", response_model=dto.Profile)
def profile(principal: auth.Principal = Depends(auth.current_principal), db: Session = Depends(get_db)):
    user = principal.user
    group = None
    if user["role"] == "student":
        group = db.execute(sa.select(groups).where(groups.c.id == user["group_id"])).mappings().one()
    return dto.Profile(
        id=user["id"], full_name=user["full_name"], role=user["role"], group=group, year=user["year"]
    )
