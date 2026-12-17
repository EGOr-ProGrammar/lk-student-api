import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app import clock
from app.db import attendance, courses, lessons, users
from app.seed import CONTROL_STAFF, COURSE, LESSON, STAFF, STUDENT
from tests.test_admin import BASE, auth, login
from tests.test_journal import AT_END, INSIDE


def wait_for_lock(engine):
    """Observe an actual PostgreSQL lock wait instead of guessing with a long sleep."""
    deadline = time.monotonic() + 5
    # Each poll must see fresh activity statistics, not a transaction-cached snapshot.
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        while time.monotonic() < deadline:
            if conn.scalar(
                sa.text(
                    "SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND wait_event_type='Lock'"
                )
            ):
                return
            time.sleep(0.02)
    raise AssertionError("HTTP request did not reach the expected PostgreSQL lock")


def test_student_cannot_read_classmates(client):
    student = login(client, "student.demo", "Student-demo-2026!")
    response = client.get(f"{BASE}/courses/{COURSE}/students", headers=auth(student))
    assert response.status_code == 403
    assert response.json()["code"] == "FORBIDDEN"


def test_check_in_rechecks_time_after_waiting_for_lesson(live, monkeypatch):
    client, engine = live
    token = login(client, "student.demo", "Student-demo-2026!")
    moment = [INSIDE]
    monkeypatch.setattr(clock, "now", lambda: moment[0])
    with Session(engine) as blocker, ThreadPoolExecutor(max_workers=1) as pool:
        blocker.execute(sa.select(lessons).where(lessons.c.id == LESSON).with_for_update())
        future = pool.submit(client.put, f"{BASE}/lessons/{LESSON}/attendance/me", headers=auth(token))
        try:
            wait_for_lock(engine)
            moment[0] = AT_END
        finally:
            blocker.rollback()
        response = future.result(timeout=12)
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "CHECK_IN_CLOSED"
    with engine.connect() as conn:
        assert conn.scalar(sa.select(sa.func.count()).select_from(attendance)) == 0


def test_parallel_self_check_in_creates_one_row(live, monkeypatch):
    client, engine = live
    token = login(client, "student.demo", "Student-demo-2026!")
    monkeypatch.setattr(clock, "now", lambda: INSIDE)
    barrier = Barrier(5)

    def check_in():
        barrier.wait(timeout=5)
        return client.put(f"{BASE}/lessons/{LESSON}/attendance/me", headers=auth(token))

    with ThreadPoolExecutor(max_workers=5) as pool:
        responses = list(pool.map(lambda _: check_in(), range(5)))
    assert [r.status_code for r in responses] == [200] * 5
    assert all(r.json() == responses[0].json() for r in responses)
    with engine.connect() as conn:
        assert conn.scalar(sa.select(sa.func.count()).select_from(attendance)) == 1
        assert conn.scalar(sa.select(attendance.c.updated_by)) == STUDENT


def test_teacher_correction_and_self_check_in_are_serialized(live, monkeypatch):
    client, engine = live
    student = login(client, "student.demo", "Student-demo-2026!")
    staff = login(client, "staff.demo", "Staff-demo-2026!")
    monkeypatch.setattr(clock, "now", lambda: INSIDE)
    barrier = Barrier(2)

    def check_in():
        barrier.wait(timeout=5)
        return client.put(f"{BASE}/lessons/{LESSON}/attendance/me", headers=auth(student))

    def correct():
        barrier.wait(timeout=5)
        return client.put(
            f"{BASE}/lessons/{LESSON}/attendance/{STUDENT}", json={"status": "absent"}, headers=auth(staff)
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.submit(check_in), pool.submit(correct)
        assert a.result(timeout=12).status_code == b.result(timeout=12).status_code == 200
    monkeypatch.setattr(clock, "now", lambda: AT_END)
    repeated = client.put(f"{BASE}/lessons/{LESSON}/attendance/me", headers=auth(student))
    assert repeated.json()["status"] == "absent"
    with engine.connect() as conn:
        row = conn.execute(sa.select(attendance)).mappings().one()
        assert row["status"] == "absent" and row["updated_by"] == STAFF


def test_old_teacher_waits_for_course_reassignment(live, monkeypatch):
    client, engine = live
    staff = login(client, "staff.demo", "Staff-demo-2026!")
    monkeypatch.setattr(clock, "now", lambda: AT_END)
    entered = Event()
    from app.journal import attendance as service

    original = service.lock_published

    def reached_lesson(db, lesson_id):
        entered.set()
        return original(db, lesson_id)

    monkeypatch.setattr(service, "lock_published", reached_lesson)
    with Session(engine) as blocker, ThreadPoolExecutor(max_workers=1) as pool:
        blocker.execute(sa.update(courses).where(courses.c.id == COURSE).values(teacher_id=CONTROL_STAFF))
        future = pool.submit(
            client.put,
            f"{BASE}/lessons/{LESSON}/attendance/{STUDENT}",
            json={"status": "absent"},
            headers=auth(staff),
        )
        try:
            assert entered.wait(timeout=5)
            # The assignment change is uncommitted. A correct request must wait for it.
            wait_for_lock(engine)
        finally:
            blocker.commit()
        response = future.result(timeout=12)
    assert response.status_code == 403, response.text
    with engine.connect() as conn:
        assert conn.scalar(sa.select(sa.func.count()).select_from(attendance)) == 0


def test_blocked_student_waiting_for_account_cannot_check_in(live, monkeypatch):
    client, engine = live
    student = login(client, "student.demo", "Student-demo-2026!")
    monkeypatch.setattr(clock, "now", lambda: INSIDE)
    with Session(engine) as blocker, ThreadPoolExecutor(max_workers=1) as pool:
        blocker.execute(sa.update(users).where(users.c.id == STUDENT).values(blocked=True))
        future = pool.submit(client.put, f"{BASE}/lessons/{LESSON}/attendance/me", headers=auth(student))
        try:
            wait_for_lock(engine)
        finally:
            blocker.commit()
        response = future.result(timeout=12)
    assert response.status_code == 403
    with engine.connect() as conn:
        assert conn.scalar(sa.select(sa.func.count()).select_from(attendance)) == 0
