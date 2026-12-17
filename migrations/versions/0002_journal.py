"""Attendance and grades, PDF v1 p.7."""

from alembic import op

revision = "0002_journal"
down_revision = "0001_step1"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
    CREATE TABLE attendance (
      lesson_id uuid NOT NULL REFERENCES lessons(id) ON DELETE RESTRICT,
      student_id uuid NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
      status text NOT NULL,
      updated_by uuid NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
      updated_at timestamptz NOT NULL,
      PRIMARY KEY (lesson_id, student_id),
      CONSTRAINT attendance_status CHECK (status IN ('present','absent'))
    );
    CREATE TABLE grades (
      id uuid PRIMARY KEY,
      course_id uuid NOT NULL REFERENCES courses(id) ON DELETE RESTRICT,
      student_id uuid NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
      title text NOT NULL,
      value text NOT NULL,
      grade_date date NOT NULL,
      updated_by uuid NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
      updated_at timestamptz NOT NULL
    );
    CREATE INDEX ix_grades_student_course ON grades (student_id, course_id);
    """)


def downgrade():
    op.execute("DROP TABLE grades, attendance;")
