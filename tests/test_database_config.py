import os
from uuid import uuid4

import psycopg
from psycopg import sql
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.core.config import Settings


@pytest.mark.parametrize("special", ["@", ":", "/", "%", "#", "?", " "])
def test_postgres_password_round_trips_verbatim(monkeypatch, special):
    password = "test" + special + "value"
    monkeypatch.setenv("POSTGRES_PASSWORD", password)
    settings = Settings(
        _env_file=None, database_url=None, postgres_user="review",
        postgres_host="pg", postgres_port=5544,
        postgres_db="review_db",
    )
    url = settings.database_connection_url
    assert (url.username, url.host, url.port, url.database) == ("review", "pg", 5544, "review_db")
    assert make_url(url.render_as_string(hide_password=False)).password == password
    assert password not in repr(settings)
    assert password not in str(url)


def test_explicit_database_url_takes_precedence(monkeypatch):
    monkeypatch.setenv("POSTGRES_PASSWORD", "unused")
    settings = Settings(
        _env_file=None, database_url="sqlite+pysqlite:///:memory:",
    )
    assert settings.database_connection_url.drivername == "sqlite+pysqlite"



@pytest.mark.parametrize("special", ["@", ":", "/", "%", "#", "?", " "])
def test_postgres_auth_accepts_special_characters(monkeypatch, special):
    dsn = os.getenv("TUTORFLOW_TEST_POSTGRES_URL")
    if not dsn:
        pytest.skip("Set TUTORFLOW_TEST_POSTGRES_URL to a disposable PostgreSQL database")
    db = make_url(dsn)
    role = f"tf_credential_{uuid4().hex}"
    password = uuid4().hex + special + uuid4().hex
    admin_dsn = db.set(drivername="postgresql").render_as_string(hide_password=False)
    with psycopg.connect(admin_dsn, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(role), sql.Literal(password)))
        try:
            monkeypatch.delenv("DATABASE_URL", raising=False)
            monkeypatch.setenv("POSTGRES_PASSWORD", password)
            settings = Settings(
                _env_file=None, postgres_user=role, postgres_host=db.host,
                postgres_port=db.port or 5432, postgres_db=db.database,
            )
            engine = create_engine(settings.database_connection_url)
            try:
                with engine.connect() as conn:
                    assert conn.scalar(text("select current_user")) == role
            finally:
                engine.dispose()
        finally:
            admin.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))
