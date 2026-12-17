from alembic import context

from app.db import engine, metadata


def run(connection):
    context.configure(connection=connection, target_metadata=metadata)
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    raise RuntimeError("Run migrations against PostgreSQL")
elif context.config.attributes.get("connection") is not None:
    run(context.config.attributes["connection"])
else:
    with engine().connect() as connection:
        run(connection)
