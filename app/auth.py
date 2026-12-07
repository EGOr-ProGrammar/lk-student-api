import hashlib
import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import jwt
import sqlalchemy as sa
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pwdlib import PasswordHash
from sqlalchemy.orm import Session

from app.config import settings
from app.db import courses, get_db, sessions, users
from app.dto import Session as SessionDTO
from app.errors import APIError

passwords = PasswordHash.recommended()
dummy_hash = passwords.hash("dummy-password-for-constant-work")
bearer = HTTPBearer(auto_error=False)


def now():
    return datetime.now(UTC)


def digest(token: str):
    return hashlib.sha256(token.encode()).hexdigest()


def unauthenticated():
    return APIError(401, "UNAUTHENTICATED", "Неверные учётные данные или недействительная сессия")


def check_active(user):
    if user["blocked"]:
        raise APIError(403, "FORBIDDEN", "Учётная запись заблокирована")


def issue(db: Session, user_id: UUID, session_id: UUID | None = None):
    cfg = settings()
    refresh = secrets.token_urlsafe(48)
    current = now()
    expires = current + timedelta(minutes=cfg.access_minutes)
    sid = session_id or uuid4()
    if session_id:
        db.execute(sa.update(sessions).where(sessions.c.id == sid).values(refresh_hash=digest(refresh)))
    else:
        db.execute(
            sa.insert(sessions).values(
                id=sid,
                user_id=user_id,
                refresh_hash=digest(refresh),
                expires_at=current + timedelta(days=cfg.refresh_days),
            )
        )
    access = jwt.encode(
        {
            "sub": str(user_id),
            "sid": str(sid),
            "iat": current,
            "exp": expires,
            "iss": "lk-student-api",
            "aud": "lk-student-app",
            "type": "access",
        },
        cfg.jwt_secret.get_secret_value(),
        algorithm="HS256",
    )
    db.commit()
    return SessionDTO(access_token=access, refresh_token=refresh, expires_at=expires)


def login(db, identifier: str, password: str):
    # Lock user first everywhere: block/update and refresh cannot race this login.
    user = (
        db.execute(sa.select(users).where(users.c.login == identifier).with_for_update()).mappings().first()
    )
    valid = passwords.verify(password, user["password_hash"] if user else dummy_hash)
    if not valid or not user:
        raise unauthenticated()
    check_active(user)
    return issue(db, user["id"])


def refresh_session(db, token: str):
    token_hash = digest(token)
    uid = db.scalar(sa.select(sessions.c.user_id).where(sessions.c.refresh_hash == token_hash))
    if uid is None:
        raise unauthenticated()
    user = db.execute(sa.select(users).where(users.c.id == uid).with_for_update()).mappings().one()
    check_active(user)
    session = (
        db.execute(sa.select(sessions).where(sessions.c.refresh_hash == token_hash).with_for_update())
        .mappings()
        .first()
    )
    if not session or session["revoked_at"] or session["expires_at"] <= now():
        raise unauthenticated()
    # Rotation consumes the previous refresh token atomically; lifetime is absolute.
    return issue(db, uid, session["id"])


@dataclass
class Principal:
    user: dict = field(repr=False)
    session_id: UUID


def current_principal(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)
):
    if credentials is None:
        raise unauthenticated()
    try:
        payload = jwt.decode(
            credentials.credentials,
            settings().jwt_secret.get_secret_value(),
            algorithms=["HS256"],
            audience="lk-student-app",
            issuer="lk-student-api",
            options={"require": ["sub", "sid", "iat", "exp", "type"]},
        )
        if payload["type"] != "access":
            raise ValueError()
        uid, sid = UUID(payload["sub"]), UUID(payload["sid"])
    except (jwt.PyJWTError, ValueError, TypeError, KeyError):
        raise unauthenticated() from None
    user = db.execute(sa.select(users).where(users.c.id == uid)).mappings().first()
    if not user:
        raise unauthenticated()
    check_active(user)
    session = (
        db.execute(sa.select(sessions).where(sessions.c.id == sid, sessions.c.user_id == uid))
        .mappings()
        .first()
    )
    if not session or session["revoked_at"] or session["expires_at"] <= now():
        raise unauthenticated()
    return Principal(dict(user), sid)


def require_roles(*roles):
    def dependency(principal: Principal = Depends(current_principal)):
        if principal.user["role"] not in roles:
            raise APIError(403, "FORBIDDEN", "Недостаточно прав")
        return principal

    return dependency


def course_scope(user):
    """Apply to every personal course/lesson query, including future object reads."""
    if user["role"] == "student":
        return courses.c.group_id == user["group_id"]
    if user["role"] == "staff":
        return courses.c.teacher_id == user["id"]
    raise APIError(403, "FORBIDDEN", "Учебные данные доступны студентам и преподавателям")


def require_course(db, user, course_id):
    course = db.execute(sa.select(courses).where(courses.c.id == course_id)).mappings().first()
    if not course:
        raise APIError(404, "NOT_FOUND", "Назначение не найдено")
    if not db.scalar(sa.select(courses.c.id).where(courses.c.id == course_id, course_scope(user))):
        raise APIError(403, "FORBIDDEN", "Нет доступа к назначению")
    return course
