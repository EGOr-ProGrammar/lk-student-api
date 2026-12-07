"""Live HTTP and restart check; run from repo root after docker compose up --build -d.

Uses only stdlib. Leaves the local stack running and keeps the existing volume.
Does not read or export database contents; snapshots table counts only.
"""

import json
import os
import subprocess
import time
from urllib.error import URLError
from urllib.request import Request, urlopen


def compose(*args):
    result = subprocess.run(["docker", "compose", *args], check=True, capture_output=True, text=True)
    return result.stdout.strip()


def request(base, path, body=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = Request(base + path, data=json.dumps(body).encode() if body is not None else None, headers=headers)
    with urlopen(req, timeout=5) as response:
        return json.load(response) if response.status != 204 else None


def counts():
    output = compose(
        "exec",
        "-T",
        "api",
        "python",
        "-c",
        "import json, sqlalchemy as sa; from app.db import engine, metadata; c=engine().connect(); print(json.dumps({t.name:c.scalar(sa.select(sa.func.count()).select_from(t)) for t in metadata.tables.values()})); c.close()",
    )
    return json.loads(output)


def main():
    # Read only API_PORT; never print .env or its secrets.
    port = os.environ.get("API_PORT", "8000")
    with open(".env", encoding="utf-8-sig") as env:
        for line in env:
            if line.startswith("API_PORT="):
                port = line.strip().split("=", 1)[1]
    base = "http://127.0.0.1:" + port + "/api/v1"
    tokens = []
    for role, name in (("student", "Student"), ("staff", "Staff"), ("admin", "Admin")):
        token = request(base, "/auth/login", {"identifier": role + ".demo", "password": name + "-demo-2026!"})
        profile = request(base, "/me", token=token["accessToken"])
        assert profile["role"] == role
        tokens.append(token)
    result = request(base, "/me/lessons?from=2026-12-07&to=2026-12-07", token=tokens[0]["accessToken"])
    assert len(result) == 1 and result[0]["id"].endswith("000000000008")
    before = counts()
    for _ in range(2):
        compose("exec", "-T", "api", "alembic", "upgrade", "head")
        compose("exec", "-T", "api", "python", "-m", "app.seed")
    assert counts() == before
    compose("down")
    compose("up", "--build", "-d")
    for _ in range(60):
        try:
            request(base, "/me", token=tokens[0]["accessToken"])
            break
        except (URLError, TimeoutError, ConnectionError):
            time.sleep(1)
    else:
        raise RuntimeError("API did not become ready after restart")
    assert counts() == before
    for token in tokens:
        request(base, "/me", token=token["accessToken"])
        renewed = request(base, "/auth/refresh", {"refreshToken": token["refreshToken"]})
        request(base, "/auth/logout", {"refreshToken": renewed["refreshToken"]}, renewed["accessToken"])
    print(
        "PASS: live HTTP, three roles, published seed lesson, repeated migrations/seed, Compose down/up persistence"
    )


if __name__ == "__main__":
    main()
