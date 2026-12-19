"""Shared pytest fixtures.

`pg_rls`: a disposable, real Postgres instance for SD-04's row-level-security
test suite. Deliberately separate from `app.config.settings.database_url`
(this project's real, live, dedicated Postgres instance) -- per the SD-04
issue's own acceptance criteria ("the test runs before any real data is
connected"), that real database is out of scope for this story's test, and
substituting it for this fixture is not permitted.

Brought up/down via `docker compose -f docker-compose.test.yml`, the
simplest viable disposable-Postgres approach for this repo: no new Python
dependency beyond the psycopg2-binary already in requirements.txt, and no
testcontainers-python dependency to add just for one test module. Session
-scoped so the whole suite pays the container-startup cost once.
"""
import subprocess
import time
from pathlib import Path

import psycopg2
import pytest

_COMPOSE_FILE = Path(__file__).resolve().parents[1] / "docker-compose.test.yml"
_TEST_DSN = (
    "postgresql://salesdoctor_test:salesdoctor_test@localhost:55432/salesdoctor_test"
)


def _docker_compose_available() -> bool:
    try:
        subprocess.run(
            ["docker", "compose", "version"],
            capture_output=True,
            timeout=10,
            check=True,
        )
        return True
    except (FileNotFoundError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return False


def _wait_for_postgres(dsn: str, timeout_seconds: float = 30.0) -> None:
    deadline = time.monotonic() + timeout_seconds
    last_error = None
    while time.monotonic() < deadline:
        try:
            conn = psycopg2.connect(dsn)
            conn.close()
            return
        except psycopg2.OperationalError as exc:
            last_error = exc
            time.sleep(0.5)
    raise RuntimeError(
        f"Disposable test Postgres never became ready at {dsn!r}: {last_error}"
    )


@pytest.fixture(scope="session")
def pg_rls():
    """Yields a DSN for a disposable Postgres container, torn down after
    the session. Skips (not fails) the dependent tests with a clear reason
    if Docker is unavailable -- per SD-04, that is a blocker to report, not
    a reason to silently fall back to the real DATABASE_URL."""
    if not _docker_compose_available():
        pytest.skip(
            "Docker is unavailable in this environment -- SD-04's RLS tests "
            "require a disposable Postgres container and must not fall back "
            "to the real DATABASE_URL."
        )

    subprocess.run(
        ["docker", "compose", "-f", str(_COMPOSE_FILE), "up", "-d", "--wait"],
        check=True,
        capture_output=True,
        timeout=120,
    )
    try:
        _wait_for_postgres(_TEST_DSN)
        yield _TEST_DSN
    finally:
        subprocess.run(
            ["docker", "compose", "-f", str(_COMPOSE_FILE), "down", "-v"],
            check=False,
            capture_output=True,
            timeout=60,
        )


@pytest.fixture()
def test_client(pg_rls, monkeypatch):
    """A FastAPI TestClient wired to the disposable Postgres fixture, for
    SD-03's endpoints (which read through app/db/companies_repo.py). Points
    app.config.settings.database_url at the test container only for the
    duration of the test -- never the real DATABASE_URL in .env."""
    from fastapi.testclient import TestClient

    from app.config import settings
    from app.main import app

    monkeypatch.setattr(settings, "database_url", pg_rls)

    conn = psycopg2.connect(pg_rls)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute("DROP TABLE IF EXISTS companies CASCADE;")
    conn.close()

    yield TestClient(app)

    conn = psycopg2.connect(pg_rls)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute("DROP TABLE IF EXISTS companies CASCADE;")
    conn.close()


@pytest.fixture()
def pg_conn(pg_rls):
    """A fresh connection per test, with every table dropped first so each
    test starts from a clean schema regardless of execution order."""
    conn = psycopg2.connect(pg_rls)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute("DROP TABLE IF EXISTS companies CASCADE;")
    yield conn
    with conn.cursor() as cur:
        cur.execute("DROP TABLE IF EXISTS companies CASCADE;")
    conn.close()
