FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN useradd --create-home api
COPY alembic.ini .
COPY migrations migrations
COPY app app
USER api
EXPOSE 8000
CMD ["python", "-m", "app.bootstrap"]

FROM runtime AS tests
USER root
COPY requirements-dev.txt .
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY tests tests
COPY pyproject.toml .
USER api
CMD ["pytest", "-q", "-p", "no:cacheprovider"]
