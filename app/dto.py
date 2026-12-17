from datetime import date, datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class DTO(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class Role(StrEnum):
    student = "student"
    staff = "staff"
    admin = "admin"


class Ref(DTO):
    id: UUID
    name: str


class LoginInput(DTO):
    identifier: str = Field(min_length=1, max_length=256)
    password: str = Field(min_length=1, max_length=1024, repr=False)


class RefreshInput(DTO):
    refresh_token: str = Field(min_length=1, max_length=512, repr=False)


class Session(DTO):
    access_token: str = Field(repr=False)
    refresh_token: str = Field(repr=False)
    expires_at: datetime


class Profile(DTO):
    id: UUID
    full_name: str
    role: Role
    group: Ref | None
    year: int | None


class Error(DTO):
    code: str
    message: str
    field_errors: dict[str, str]


class Term(DTO):
    id: UUID
    name: str
    start: date
    end: date


class Course(DTO):
    id: UUID
    subject: Ref
    group: Ref
    teacher: Ref
    term_id: UUID


class AttendanceStatus(StrEnum):
    unmarked = "unmarked"
    present = "present"
    absent = "absent"


class Attendance(DTO):
    person: Ref
    status: AttendanceStatus
    updated_at: datetime | None


class AttendanceInput(DTO):
    status: Literal["present", "absent"]


class GradeInput(DTO):
    student_id: UUID
    title: str = Field(min_length=1, max_length=200)
    value: str = Field(
        min_length=1,
        max_length=100,
        description="Строка. При настроенном GRADE_VALUES значение проверяется по этой шкале; согласованной шкалы по умолчанию пока нет.",
    )
    date: date


class Grade(DTO):
    id: UUID
    course_id: UUID
    data: GradeInput


class Diary(DTO):
    term: Term
    courses: list[Course]
    current: list[Grade]


class Lesson(DTO):
    id: UUID
    course: Course
    starts_at: datetime
    ends_at: datetime
    place: str
    can_check_in: bool
    my_attendance: Attendance | None


class LessonInput(DTO):
    course_id: UUID
    starts_at: datetime
    ends_at: datetime
    place: str = Field(min_length=1, max_length=500)


class AdminLesson(DTO):
    id: UUID
    published: LessonInput | None
    draft: LessonInput | None


class NameInput(DTO):
    name: str = Field(min_length=1, max_length=200)


class TermInput(DTO):
    name: str = Field(min_length=1, max_length=200)
    start: date
    end: date


class CourseInput(DTO):
    subject_id: UUID
    group_id: UUID
    teacher_id: UUID
    term_id: UUID


class UserInput(DTO):
    login: str = Field(min_length=1, max_length=256)
    full_name: str = Field(min_length=1, max_length=300)
    role: Role
    group_id: UUID | None = None
    year: int | None = Field(default=None, ge=1, le=32767)
    blocked: bool


class UserCreate(UserInput):
    initial_password: str = Field(min_length=1, max_length=1024, repr=False)


class User(DTO):
    id: UUID
    data: UserInput
