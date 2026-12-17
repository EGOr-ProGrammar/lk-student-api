import os
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

# Tests require real PostgreSQL and create a disposable database; never clear dev data.
os.environ.setdefault("APP_ENV", "local")
os.environ.setdefault("AUTO_SEED", "false")
os.environ.setdefault("JWT_SECRET", "local-integration-tests-only-secret-2026")


@pytest.fixture(scope="session")
def pg_engine():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.fail("Set TEST_DATABASE_URL to PostgreSQL with CREATEDB permission")
    admin = sa.create_engine(url, isolation_level="AUTOCOMMIT", hide_parameters=True)
    database = "lk_test_" + uuid4().hex
    with admin.connect() as conn:
        conn.execute(sa.text(f'CREATE DATABASE "{database}"'))
    test_url = sa.make_url(url).set(database=database)
    os.environ["DATABASE_URL"] = test_url.render_as_string(hide_password=False)
    from app.config import settings
    from app.db import engine

    settings.cache_clear()
    engine.cache_clear()
    try:
        command.upgrade(Config("alembic.ini"), "head")
        # A second upgrade must be a no-op on a real database.
        command.upgrade(Config("alembic.ini"), "head")
        command.check(Config("alembic.ini"))
        command.downgrade(Config("alembic.ini"), "base")
        command.upgrade(Config("alembic.ini"), "head")
        yield engine()
    finally:
        engine().dispose()
        with admin.connect() as conn:
            conn.execute(sa.text(f'DROP DATABASE "{database}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture
def db(pg_engine):
    from app.seed import seed

    with pg_engine.connect() as conn:
        outer = conn.begin()
        with Session(bind=conn, join_transaction_mode="create_savepoint") as session:
            seed(session)
            session.commit()
            yield session
        outer.rollback()


@pytest.fixture
def client(db):
    from app.db import get_db
    from app.main import app

    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


@pytest.fixture
def isolated_pg(pg_engine, request):
    """Independent committed database for HTTP concurrency and migration scenarios."""
    name = "lk_test_" + uuid4().hex
    admin = sa.create_engine(pg_engine.url, isolation_level="AUTOCOMMIT", hide_parameters=True)
    test_engine = sa.create_engine(pg_engine.url.set(database=name), hide_parameters=True)
    with admin.connect() as conn:
        conn.execute(sa.text(f'CREATE DATABASE "{name}"'))
    try:
        with test_engine.begin() as conn:
            config = Config("alembic.ini")
            config.attributes["connection"] = conn
            command.upgrade(config, getattr(request, "param", "head"))
        yield test_engine
    finally:
        test_engine.dispose()
        with admin.connect() as conn:
            conn.execute(sa.text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture
def live(isolated_pg):
    from app.db import get_db
    from app.main import app
    from app.seed import seed

    with Session(isolated_pg) as db:
        seed(db)
        db.commit()

    def independent_session():
        with Session(isolated_pg) as db:
            db.execute(sa.text("SET LOCAL statement_timeout = '10s'"))
            yield db

    app.dependency_overrides[get_db] = independent_session
    try:
        with TestClient(app) as client:
            yield client, isolated_pg
    finally:
        app.dependency_overrides.clear()
