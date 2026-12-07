from alembic import context

from app.db import engine, metadata

if context.is_offline_mode():
    raise RuntimeError("Run migrations against PostgreSQL")
else:
    with engine().connect() as connection:
        context.configure(connection=connection, target_metadata=metadata)
        with context.begin_transaction():
            context.run_migrations()
