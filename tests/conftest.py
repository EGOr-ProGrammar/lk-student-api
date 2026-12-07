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
