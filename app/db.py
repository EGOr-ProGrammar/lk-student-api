from functools import lru_cache

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Session

from app.config import settings

# Runtime mapping. Schema changes must always be made through Alembic migrations.
metadata = sa.MetaData()


def ident():
    return sa.Column("id", UUID(as_uuid=True), primary_key=True)


def fk(name, target, nullable=False):
    return sa.Column(name, UUID(as_uuid=True), sa.ForeignKey(target, ondelete="RESTRICT"), nullable=nullable)


groups = sa.Table("groups", metadata, ident(), sa.Column("name", sa.Text, nullable=False, unique=True))
subjects = sa.Table("subjects", metadata, ident(), sa.Column("name", sa.Text, nullable=False, unique=True))
users = sa.Table(
    "users",
    metadata,
    ident(),
    sa.Column("login", sa.Text, nullable=False, unique=True),
    sa.Column("full_name", sa.Text, nullable=False),
    sa.Column("password_hash", sa.Text, nullable=False),
    sa.Column("role", sa.Text, nullable=False),
    fk("group_id", "groups.id", True),
    sa.Column("year", sa.SmallInteger),
    sa.Column("blocked", sa.Boolean, nullable=False),
    sa.CheckConstraint("role IN ('student','staff','admin')", name="users_role"),
    sa.CheckConstraint(
        "(role = 'student' AND group_id IS NOT NULL AND year IS NOT NULL AND year > 0) OR (role <> 'student' AND group_id IS NULL AND year IS NULL)",
        name="users_student",
    ),
)
sessions = sa.Table(
    "sessions",
    metadata,
    ident(),
    fk("user_id", "users.id"),
    sa.Column("refresh_hash", sa.Text, nullable=False, unique=True),
    sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("revoked_at", sa.DateTime(timezone=True)),
)
terms = sa.Table(
    "terms",
    metadata,
    ident(),
    sa.Column("name", sa.Text, nullable=False),
    sa.Column("start_date", sa.Date, nullable=False),
    sa.Column("end_date", sa.Date, nullable=False),
    sa.CheckConstraint("start_date <= end_date", name="terms_dates"),
)
courses = sa.Table(
    "courses",
    metadata,
    ident(),
    fk("subject_id", "subjects.id"),
    fk("group_id", "groups.id"),
    fk("teacher_id", "users.id"),
    fk("term_id", "terms.id"),
    sa.UniqueConstraint("subject_id", "group_id", "term_id", name="courses_assignment"),
)
lessons = sa.Table(
    "lessons",
    metadata,
    ident(),
    sa.Column("published_revision_id", UUID(as_uuid=True)),
    sa.Column("draft_revision_id", UUID(as_uuid=True)),
    sa.ForeignKeyConstraint(
        ["id", "published_revision_id"],
        ["lesson_revisions.lesson_id", "lesson_revisions.id"],
        name="lessons_published",
        ondelete="RESTRICT",
        use_alter=True,
    ),
    sa.ForeignKeyConstraint(
        ["id", "draft_revision_id"],
        ["lesson_revisions.lesson_id", "lesson_revisions.id"],
        name="lessons_draft",
        ondelete="RESTRICT",
        use_alter=True,
    ),
)
lesson_revisions = sa.Table(
    "lesson_revisions",
    metadata,
    ident(),
    fk("lesson_id", "lessons.id"),
    fk("course_id", "courses.id"),
    sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("place", sa.Text, nullable=False),
    sa.CheckConstraint("starts_at < ends_at", name="lesson_revisions_times"),
    sa.UniqueConstraint("lesson_id", "id", name="lesson_revisions_owner"),
)
sa.Index("ix_lesson_revisions_starts_at", lesson_revisions.c.starts_at)
attendance = sa.Table(
    "attendance",
    metadata,
    sa.Column("lesson_id", UUID(as_uuid=True), sa.ForeignKey("lessons.id", ondelete="RESTRICT"), primary_key=True),
    sa.Column("student_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), primary_key=True),
    sa.Column("status", sa.Text, nullable=False),
    sa.Column("updated_by", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
    sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint("status IN ('present','absent')", name="attendance_status"),
)
grades = sa.Table(
    "grades",
    metadata,
    ident(),
    fk("course_id", "courses.id"),
    fk("student_id", "users.id"),
    sa.Column("title", sa.Text, nullable=False),
    sa.Column("value", sa.Text, nullable=False),
    sa.Column("grade_date", sa.Date, nullable=False),
    fk("updated_by", "users.id"),
    sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
)
sa.Index("ix_grades_student_course", grades.c.student_id, grades.c.course_id)


@lru_cache
def engine():
    return sa.create_engine(
        settings().database_url.get_secret_value(), pool_pre_ping=True, hide_parameters=True
    )


def get_db():
    with Session(engine()) as db:
        yield db
