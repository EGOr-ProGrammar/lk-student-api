from uuid import UUID

import sqlalchemy as sa
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app import clock, dto
from app.auth import require_roles
from app.db import attendance, get_db, users
from app.journal.common import abandon, attendance_out, lock_published, lock_users, open_for_check_in


def saved_mark(db, lesson_id, student_id):
    return (
        db.execute(
            sa.select(attendance)
            .where(attendance.c.lesson_id == lesson_id, attendance.c.student_id == student_id)
            .with_for_update()
        )
        .mappings()
        .first()
    )


def check_in(db, student_id, lesson_id):
    moment = clock.now()
    student = lock_users(db, student_id)[student_id]
    if not student or student["role"] != "student":
        abandon(db, 403, "FORBIDDEN", "Отметиться может только студент")
    if student["blocked"]:
        abandon(db, 403, "FORBIDDEN", "Учётная запись заблокирована")
    lesson = lock_published(db, lesson_id)
    if student["group_id"] != lesson["group_id"]:
        abandon(db, 403, "FORBIDDEN", "Нет доступа к занятию")
    current = saved_mark(db, lesson_id, student_id)
    if current:
        result = attendance_out(student_id, student["full_name"], current["status"], current["updated_at"])
        db.commit()
        return result
    if not open_for_check_in(lesson["starts_at"], lesson["ends_at"], moment):
        abandon(db, 409, "CHECK_IN_CLOSED", "Самостоятельная отметка доступна только во время занятия")
    db.execute(
        sa.insert(attendance).values(
            lesson_id=lesson_id,
            student_id=student_id,
            status="present",
            updated_by=student_id,
            updated_at=moment,
        )
    )
    db.commit()
    return attendance_out(student_id, student["full_name"], "present", moment)


def journal(db, teacher_id, lesson_id):
    teacher = lock_users(db, teacher_id)[teacher_id]
    if not teacher or teacher["role"] != "staff":
        abandon(db, 403, "FORBIDDEN", "Журнал доступен преподавателю занятия")
    if teacher["blocked"]:
        abandon(db, 403, "FORBIDDEN", "Учётная запись заблокирована")
    lesson = lock_published(db, lesson_id)
    if lesson["teacher_id"] != teacher_id:
        abandon(db, 403, "FORBIDDEN", "Нет доступа к занятию")
    students = db.execute(
        sa.select(users.c.id, users.c.full_name)
        .where(users.c.role == "student", users.c.group_id == lesson["group_id"])
        .order_by(users.c.full_name, users.c.id)
    ).mappings()
    marks = {
        row["student_id"]: row
        for row in db.execute(sa.select(attendance).where(attendance.c.lesson_id == lesson_id)).mappings()
    }
    people = list(students)
    known = {row["id"] for row in people}
    # A student who already has a mark must stay in the journal after a group change.
    left = [user_id for user_id in marks if user_id not in known]
    if left:
        people.extend(
            db.execute(sa.select(users.c.id, users.c.full_name).where(users.c.id.in_(left))).mappings()
        )
    people.sort(key=lambda row: (row["full_name"], row["id"].int))
    rows = []
    for student in people:
        mark = marks.get(student["id"])
        if mark:
            rows.append(attendance_out(student["id"], student["full_name"], mark["status"], mark["updated_at"]))
        else:
            rows.append(attendance_out(student["id"], student["full_name"], "unmarked", None))
    db.commit()
    return rows


def correct(db, teacher_id, lesson_id, student_id, status):
    moment = clock.now()
    locked = lock_users(db, teacher_id, student_id)
    teacher, student = locked[teacher_id], locked[student_id]
    if not teacher or teacher["role"] != "staff":
        abandon(db, 403, "FORBIDDEN", "Исправлять отметки может преподаватель занятия")
    if teacher["blocked"]:
        abandon(db, 403, "FORBIDDEN", "Учётная запись заблокирована")
    lesson = lock_published(db, lesson_id)
    if lesson["teacher_id"] != teacher_id:
        abandon(db, 403, "FORBIDDEN", "Нет доступа к занятию")
    if not student:
        abandon(db, 404, "NOT_FOUND", "Студент не найден")
    current = saved_mark(db, lesson_id, student_id)
    in_group = student["role"] == "student" and student["group_id"] == lesson["group_id"]
    if not current and not in_group:
        abandon(db, 404, "NOT_FOUND", "Студент не найден")
    values = {"status": status, "updated_by": teacher_id, "updated_at": moment}
    if current:
        db.execute(
            sa.update(attendance)
            .where(attendance.c.lesson_id == lesson_id, attendance.c.student_id == student_id)
            .values(**values)
        )
    else:
        db.execute(sa.insert(attendance).values(lesson_id=lesson_id, student_id=student_id, **values))
    db.commit()
    return attendance_out(student_id, student["full_name"], status, moment)


def attendance_routes():
    router = APIRouter()

    @router.put("/lessons/{lesson_id}/attendance/me", response_model=dto.Attendance)
    def check_in_me(
        lesson_id: UUID,
        principal=Depends(require_roles("student")),
        db: Session = Depends(get_db),
    ):
        return check_in(db, principal.user["id"], lesson_id)

    @router.get("/lessons/{lesson_id}/attendance", response_model=list[dto.Attendance])
    def lesson_journal(
        lesson_id: UUID,
        principal=Depends(require_roles("staff")),
        db: Session = Depends(get_db),
    ):
        return journal(db, principal.user["id"], lesson_id)

    @router.put("/lessons/{lesson_id}/attendance/{student_id}", response_model=dto.Attendance)
    def correct_mark(
        lesson_id: UUID,
        student_id: UUID,
        body: dto.AttendanceInput,
        principal=Depends(require_roles("staff")),
        db: Session = Depends(get_db),
    ):
        return correct(db, principal.user["id"], lesson_id, student_id, body.status)

    return router
