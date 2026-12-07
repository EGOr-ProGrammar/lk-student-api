import os

from alembic import command
from alembic.config import Config

from app.config import settings


def main():
    cfg = settings()  # Validate environment before touching the database.
    command.upgrade(Config("alembic.ini"), "head")
    if cfg.auto_seed:
        from app.seed import main as seed

        seed()
    # Exceptions above terminate startup with a non-zero exit status.
    os.execvp(
        "uvicorn",
        [
            "uvicorn",
            "app.main:app",
            "--host",
            "0.0.0.0",
            "--port",
            "8000",
            "--no-access-log",
            "--log-level",
            "critical",
        ],
    )


if __name__ == "__main__":
    main()
