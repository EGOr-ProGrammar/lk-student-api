"""Shared pilot schema, PDF v1 p.7. No attendance or grades yet."""

from alembic import op

revision = "0001_step1"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    # Frozen SQL: do not import mutable application metadata into migrations.
    op.execute("""
    CREATE TABLE groups (id uuid PRIMARY KEY, name text NOT NULL UNIQUE);
    CREATE TABLE subjects (id uuid PRIMARY KEY, name text NOT NULL UNIQUE);
    CREATE TABLE users (
      id uuid PRIMARY KEY, login text NOT NULL UNIQUE, full_name text NOT NULL,
      password_hash text NOT NULL, role text NOT NULL,
      group_id uuid REFERENCES groups(id) ON DELETE RESTRICT, year smallint,
      blocked boolean NOT NULL,
      CONSTRAINT users_role CHECK (role IN ('student','staff','admin')),
      CONSTRAINT users_student CHECK (
        (role = 'student' AND group_id IS NOT NULL AND year IS NOT NULL AND year > 0)
        OR (role <> 'student' AND group_id IS NULL AND year IS NULL))
    );
    CREATE TABLE sessions (
      id uuid PRIMARY KEY, user_id uuid NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
      refresh_hash text NOT NULL UNIQUE, expires_at timestamptz NOT NULL, revoked_at timestamptz
    );
    CREATE TABLE terms (
      id uuid PRIMARY KEY, name text NOT NULL, start_date date NOT NULL, end_date date NOT NULL,
      CONSTRAINT terms_dates CHECK (start_date <= end_date)
    );
    CREATE TABLE courses (
      id uuid PRIMARY KEY, subject_id uuid NOT NULL REFERENCES subjects(id) ON DELETE RESTRICT,
      group_id uuid NOT NULL REFERENCES groups(id) ON DELETE RESTRICT,
      teacher_id uuid NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
      term_id uuid NOT NULL REFERENCES terms(id) ON DELETE RESTRICT,
      CONSTRAINT courses_assignment UNIQUE (subject_id, group_id, term_id)
    );
    CREATE TABLE lessons (id uuid PRIMARY KEY, published_revision_id uuid, draft_revision_id uuid);
    CREATE TABLE lesson_revisions (
      id uuid PRIMARY KEY, lesson_id uuid NOT NULL REFERENCES lessons(id) ON DELETE RESTRICT,
      course_id uuid NOT NULL REFERENCES courses(id) ON DELETE RESTRICT,
      starts_at timestamptz NOT NULL, ends_at timestamptz NOT NULL, place text NOT NULL,
      CONSTRAINT lesson_revisions_times CHECK (starts_at < ends_at),
      CONSTRAINT lesson_revisions_owner UNIQUE (lesson_id, id)
    );
    CREATE INDEX ix_lesson_revisions_starts_at ON lesson_revisions(starts_at);
    ALTER TABLE lessons ADD CONSTRAINT lessons_published
      FOREIGN KEY (id, published_revision_id) REFERENCES lesson_revisions(lesson_id, id) ON DELETE RESTRICT;
    ALTER TABLE lessons ADD CONSTRAINT lessons_draft
      FOREIGN KEY (id, draft_revision_id) REFERENCES lesson_revisions(lesson_id, id) ON DELETE RESTRICT;

    CREATE FUNCTION check_course_teacher() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      -- Serialize role changes and assignments on the user row.
      PERFORM id FROM users WHERE id = NEW.teacher_id AND role = 'staff' FOR SHARE;
      IF NOT FOUND THEN
        RAISE EXCEPTION 'Course teacher must have role staff' USING ERRCODE = '23514';
      END IF;
      RETURN NEW;
    END $$;
    CREATE TRIGGER course_teacher BEFORE INSERT OR UPDATE ON courses
      FOR EACH ROW EXECUTE FUNCTION check_course_teacher();

    CREATE FUNCTION guard_user_update() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF NEW.role <> 'staff' AND EXISTS (SELECT 1 FROM courses WHERE teacher_id = NEW.id) THEN
        RAISE EXCEPTION 'Assigned teacher must retain role staff' USING ERRCODE = '23514';
      END IF;
      IF NEW.blocked THEN
        UPDATE sessions SET revoked_at = COALESCE(revoked_at, CURRENT_TIMESTAMP)
          WHERE user_id = NEW.id AND revoked_at IS NULL;
      END IF;
      RETURN NEW;
    END $$;
    CREATE TRIGGER user_update BEFORE UPDATE ON users
      FOR EACH ROW EXECUTE FUNCTION guard_user_update();
    """)


def downgrade():
    op.execute("""
    DROP TRIGGER user_update ON users;
    DROP FUNCTION guard_user_update();
    DROP TRIGGER course_teacher ON courses;
    DROP FUNCTION check_course_teacher();
    ALTER TABLE lessons DROP CONSTRAINT lessons_published, DROP CONSTRAINT lessons_draft;
    DROP TABLE lesson_revisions, lessons, courses, terms, sessions, users, subjects, groups;
    """)
