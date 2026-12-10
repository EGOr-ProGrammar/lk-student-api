from uuid import UUID, uuid4

import sqlalchemy as sa
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app import dto
from app.admin.common import abandon, cleaned, persist
from app.db import get_db, groups, subjects, terms
from app.errors import APIError


class CatalogService:
    def list_named(self, db, table):
        rows = db.execute(sa.select(table).order_by(table.c.name, table.c.id)).mappings()
        return [dto.Ref(id=row["id"], name=row["name"]) for row in rows]

    def save_named(self, db, table, item_id, name, missing, duplicate):
        name = cleaned(name, "name")
        clash = sa.select(table.c.id).where(table.c.name == name)
        if item_id is None:
            if db.scalar(clash):
                abandon(db, 409, "CONFLICT", duplicate)
            item_id = uuid4()
            db.execute(sa.insert(table).values(id=item_id, name=name))
        else:
            current = (
                db.execute(sa.select(table).where(table.c.id == item_id).with_for_update()).mappings().first()
            )
            if not current:
                abandon(db, 404, "NOT_FOUND", missing)
            if db.scalar(clash.where(table.c.id != item_id)):
                abandon(db, 409, "CONFLICT", duplicate)
            db.execute(sa.update(table).where(table.c.id == item_id).values(name=name))
        persist(db)
        return dto.Ref(id=item_id, name=name)

    def create_term(self, db, body):
        name = cleaned(body.name, "name")
        if body.start > body.end:
            raise APIError(
                422, "VALIDATION_ERROR", "Проверьте параметры запроса", {"end": "Дата окончания не раньше начала"}
            )
        term_id = uuid4()
        db.execute(sa.insert(terms).values(id=term_id, name=name, start_date=body.start, end_date=body.end))
        persist(db)
        return dto.Term(id=term_id, name=name, start=body.start, end=body.end)


def catalog_routes(service: CatalogService):
    router = APIRouter()

    @router.get("/groups", response_model=list[dto.Ref])
    def list_groups(db: Session = Depends(get_db)):
        return service.list_named(db, groups)

    @router.post("/groups", status_code=201, response_model=dto.Ref)
    def create_group(body: dto.NameInput, db: Session = Depends(get_db)):
        return service.save_named(db, groups, None, body.name, "Группа не найдена", "Группа с таким названием уже есть")

    @router.put("/groups/{group_id}", response_model=dto.Ref)
    def update_group(group_id: UUID, body: dto.NameInput, db: Session = Depends(get_db)):
        return service.save_named(
            db, groups, group_id, body.name, "Группа не найдена", "Группа с таким названием уже есть"
        )

    @router.get("/subjects", response_model=list[dto.Ref])
    def list_subjects(db: Session = Depends(get_db)):
        return service.list_named(db, subjects)

    @router.post("/subjects", status_code=201, response_model=dto.Ref)
    def create_subject(body: dto.NameInput, db: Session = Depends(get_db)):
        return service.save_named(
            db, subjects, None, body.name, "Дисциплина не найдена", "Дисциплина с таким названием уже есть"
        )

    @router.put("/subjects/{subject_id}", response_model=dto.Ref)
    def update_subject(subject_id: UUID, body: dto.NameInput, db: Session = Depends(get_db)):
        return service.save_named(
            db, subjects, subject_id, body.name, "Дисциплина не найдена", "Дисциплина с таким названием уже есть"
        )

    @router.post("/terms", status_code=201, response_model=dto.Term)
    def create_term(body: dto.TermInput, db: Session = Depends(get_db)):
        return service.create_term(db, body)

    return router
