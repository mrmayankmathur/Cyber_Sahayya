"""Run every destructive check in a database created specifically for this test run."""

import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, make_url
from sqlalchemy.pool import NullPool


BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def run_backend():
    def run(database_url, *args):
        result = subprocess.run(
            [sys.executable, "-m", *args],
            cwd=BACKEND,
            env={**os.environ, "DATABASE_URL": database_url},
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stdout + result.stderr

    return run


@pytest.fixture(scope="session")
def disposable_database():
    source = os.environ.get("TEST_DATABASE_URL")
    if not source:
        pytest.fail("Set TEST_DATABASE_URL to a PostgreSQL 16 database with CREATEDB access.")
    url = make_url(source)
    if url.get_backend_name() != "postgresql":
        pytest.fail("The integration suite requires PostgreSQL.")
    url = url.set(drivername="postgresql+psycopg")
    admin = create_engine(url, isolation_level="AUTOCOMMIT", poolclass=NullPool)

    @contextmanager
    def create():
        # Only this generated identifier can reach CREATE/DROP; the supplied DB is never dropped.
        name = f"nagrik_test_{uuid4().hex}"
        with admin.connect() as connection:
            assert connection.dialect.server_version_info[0] == 16
            connection.exec_driver_sql(f'CREATE DATABASE "{name}" TEMPLATE template0')
        try:
            yield url.set(database=name).render_as_string(hide_password=False)
        finally:
            with admin.connect() as connection:
                connection.exec_driver_sql(f'DROP DATABASE "{name}" WITH (FORCE)')

    try:
        yield create
    finally:
        admin.dispose()


@pytest.fixture(scope="session")
def postgres_url(disposable_database, run_backend):
    with disposable_database() as url, pytest.MonkeyPatch.context() as patch:
        patch.setenv("DATABASE_URL", url)
        run_backend(url, "alembic", "upgrade", "head")
        yield url


@pytest.fixture(scope="session")
def pg_engine(postgres_url):
    engine = create_engine(postgres_url)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def db(pg_engine):
    with pg_engine.connect() as connection:
        transaction = connection.begin()
        try:
            yield connection
        finally:
            transaction.rollback()


@pytest.fixture
def blank_pdf():
    # A one-page synthetic PDF with byte offsets relative to its header.
    return (
        b"%PDF-1.4\n"
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n"
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 72 72] "
        b"/Resources <<>> >>\nendobj\n"
        b"xref\n0 4\n0000000000 65535 f \n0000000009 00000 n \n"
        b"0000000058 00000 n \n0000000115 00000 n \n"
        b"trailer\n<< /Size 4 /Root 1 0 R >>\nstartxref\n200\n%%EOF\n"
    )
