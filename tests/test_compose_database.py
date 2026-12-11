"""Check the environment that Docker Compose resolves for the app services."""
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

from app.core.config import Settings


COMPOSE_FILE = Path(__file__).resolve().parents[1] / "docker-compose.yml"
SERVICES = ("web", "programming-dispatcher", "programming-worker")


@pytest.mark.parametrize("source", ["missing", "environment", "dotenv", "empty"])
def test_compose_database_url_precedence(tmp_path, monkeypatch, source):
    docker = shutil.which("docker")
    if not docker or subprocess.run(
        [docker, "compose", "version"], capture_output=True, timeout=15,
    ).returncode:
        pytest.skip("Docker Compose CLI is unavailable")

    password = "compose@:/%#? test"
    explicit = "postgresql+psycopg://explicit@override:5544/other"
    env = {
        key: value for key, value in os.environ.items()
        if not key.upper().startswith(("POSTGRES_", "COMPOSE_")) and key.upper() != "DATABASE_URL"
    }
    env.update(POSTGRES_USER="compose_user", POSTGRES_DB="compose_db")
    env["POSTGRES_PASSWORD"] = password
    if source == "environment":
        env["DATABASE_URL"] = explicit
    elif source in {"dotenv", "empty"}:
        (tmp_path / ".env").write_text(f"DATABASE_URL={explicit}\n", encoding="utf-8")
        if source == "empty":
            env["DATABASE_URL"] = ""

    resolved = subprocess.run(
        [docker, "compose", "--project-directory", str(tmp_path), "-f", str(COMPOSE_FILE),
         "--profile", "programming", "config", "--format", "json"],
        cwd=tmp_path, env=env, capture_output=True, check=True, timeout=20,
    )
    services = json.loads(resolved.stdout)["services"]
    expected = {"environment": explicit, "dotenv": explicit, "empty": "", "missing": None}[source]
    for name in SERVICES:
        service_env = services[name]["environment"]
        assert service_env.get("DATABASE_URL") == expected
        with monkeypatch.context() as settings_env:
            for field in ("DATABASE_URL", "POSTGRES_HOST", "POSTGRES_PORT",
                          "POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB"):
                settings_env.delenv(field, raising=False)
                if service_env.get(field) is not None:
                    settings_env.setenv(field, service_env[field])
            url = Settings(_env_file=None).database_connection_url
        if expected:
            assert (url.username, url.host, url.port, url.database) == ("explicit", "override", 5544, "other")
        else:
            assert (url.username, url.host, url.database) == ("compose_user", "db", "compose_db")
            assert url.password == password
